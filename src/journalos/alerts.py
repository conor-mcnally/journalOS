"""macOS notifications when something needs Conor's attention.

Three alerts:
- the Groq API key has expired or is invalid (at most once a day)
- a recording failed and was moved to ARCHIVE_PATH/failed/
- a recording has been sitting in the inbox for over 24 hours
  (e.g. its audio never finished syncing, or its sidecar is missing)

Design notes:
- "In the inbox for 24h" is measured from when this app first saw it, not
  from file dates. A recording made while the Mac was off for two days would
  otherwise alert the moment it synced. After a restart the clock starts again.
- Each stuck recording alerts once, then again every 24h while it's still stuck.
- Alerts are batched: one notification per scan, however many recordings.
- Messages contain recording names and error types, never transcript text.
- Text is passed to osascript as arguments, not pasted into the script, so
  quotes in a message can't break it.
- A notification that fails to show is logged, never raised: alerts must not
  stop the pipeline.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta, timezone

from journalos.inbox import Item
from journalos.pipeline import Result, Status

log = logging.getLogger(__name__)

STALE_AFTER = timedelta(hours=24)
KEY_ALERT_EVERY = timedelta(hours=24)
APP_NAME = "journalOS"

Notify = Callable[[str, str], None]


def notify_macos(title: str, message: str) -> None:
    script = ["on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run"]
    args = ["osascript"] + [part for line in script for part in ("-e", line)] + [title, message]
    try:
        subprocess.run(args, check=True, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        log.error("Could not show notification (%s): %s: %s", type(e).__name__, title, message)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _summary(stems: list[str], limit: int = 3) -> str:
    shown = ", ".join(stems[:limit])
    return shown if len(stems) <= limit else f"{shown} and {len(stems) - limit} more"


class Alerter:
    def __init__(self, notify: Notify = notify_macos, clock: Callable[[], datetime] = _utc_now):
        self._notify = notify
        self._clock = clock
        self._first_seen: dict[str, datetime] = {}
        self._last_alerted: dict[str, datetime] = {}
        self._last_key_alert: datetime | None = None

    def check(self, items: Iterable[Item], results: Iterable[Result]) -> None:
        """Call once per scan with everything in the inbox and what processing did."""
        now = self._clock()
        results = list(results)

        if any(r.status == Status.KEY_INVALID for r in results) and (
            self._last_key_alert is None or now - self._last_key_alert >= KEY_ALERT_EVERY
        ):
            self._last_key_alert = now
            self._notify(
                f"{APP_NAME}: Groq API key expired",
                "Replace GROQ_API_KEY in .env, then restart journalOS. Recordings are waiting in the inbox.",
            )
        present = {item.stem for item in items}

        for stem in present:
            self._first_seen.setdefault(stem, now)
        for stem in list(self._first_seen):
            if stem not in present:  # processed, failed or removed
                self._first_seen.pop(stem)
                self._last_alerted.pop(stem, None)

        stale = sorted(
            stem
            for stem in present
            if now - self._first_seen[stem] >= STALE_AFTER
            and now - self._last_alerted.get(stem, datetime.min.replace(tzinfo=timezone.utc)) >= STALE_AFTER
        )
        if stale:
            for stem in stale:
                self._last_alerted[stem] = now
            self._notify(
                f"{APP_NAME}: recording stuck",
                f"{len(stale)} recording(s) in the inbox for over 24 hours: {_summary(stale)}",
            )

        failed = [r for r in results if r.status == Status.FAILED]
        if len(failed) == 1:
            self._notify(f"{APP_NAME}: recording failed", f"{failed[0].stem}: {failed[0].reason}")
        elif failed:
            self._notify(
                f"{APP_NAME}: {len(failed)} recordings failed",
                f"{_summary([r.stem for r in failed])}. See the failed folder and the log.",
            )
