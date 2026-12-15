"""The long-running loop: scan the inbox every 30 seconds.

Each scan:
1. once per day (and at startup), delete archived audio past retention
2. process every recording that's ready
3. ask iCloud to download any recording that's still a placeholder (icloud.py)
4. send alerts for failures and recordings stuck over 24h
5. update the streak label in Obsidian if it changed (streak_label.py)

Design notes:
- Polling rather than file-system events: iCloud events are unreliable, and
  readiness needs repeated checks anyway (see inbox.py). 30 seconds of delay
  doesn't matter for a journal.
- The loop never dies from one bad scan. If the inbox can't be read (iCloud
  hiccup, drive not mounted yet at login), it logs once and keeps trying,
  rather than logging the same error every 30 seconds.
- Placeholders get a download request on every scan until they arrive,
  not just once: requests are cheap, and a lost one would otherwise leave
  the recording stuck. Each file is logged only the first time.
- A streak label that can't be updated is logged once and tried again on the
  next scan. It never gets in the way of journal entries.
- Stopping (Ctrl+C or launchd) sets an Event, so the loop exits cleanly
  between scans instead of mid-way through writing a note.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import date
from pathlib import Path

from journalos.alerts import Alerter
from journalos.archive import prune_archive
from journalos.config import Config
from journalos.icloud import request_download
from journalos.inbox import Item, ReadinessTracker
from journalos.pipeline import Pipeline, ScanResult, process_inbox
from journalos.streak_label import update_streak_label

log = logging.getLogger(__name__)

SCAN_INTERVAL_SECONDS = 30


class Runner:
    def __init__(
        self,
        config: Config,
        pipeline: Pipeline,
        alerter: Alerter,
        today: Callable[[], date] = date.today,
        download: Callable[[Path], None] = request_download,
    ):
        self._config = config
        self._pipeline = pipeline
        self._alerter = alerter
        self._today = today
        self._download = download
        self._download_logged: set[Path] = set()
        self._tracker = ReadinessTracker()
        self._last_prune: date | None = None
        self._inbox_unreadable = False
        self._streak_label_failed = False

    def scan_once(self) -> ScanResult | None:
        self._prune_if_due()
        try:
            result = process_inbox(self._config.inbox_path, self._tracker, self._pipeline)
        except OSError as e:
            if not self._inbox_unreadable:
                log.error("Cannot read the inbox (%s); will keep trying", type(e).__name__)
                self._inbox_unreadable = True
            return None
        if self._inbox_unreadable:
            log.info("Inbox readable again")
            self._inbox_unreadable = False
        self._request_downloads(result.items)
        self._alerter.check(result.items, result.results)
        self._update_streak_label()
        return result

    def _update_streak_label(self) -> None:
        try:
            if update_streak_label(self._config.vault_path, self._today()):
                log.info("Updated the streak label in Obsidian")
            self._streak_label_failed = False
        except (OSError, UnicodeDecodeError) as e:
            if not self._streak_label_failed:
                log.warning("Could not update the streak label (%s); will keep trying", type(e).__name__)
                self._streak_label_failed = True

    def _request_downloads(self, items: list[Item]) -> None:
        waiting = {path for item in items for path in item.dataless}
        for path in sorted(waiting):
            if path not in self._download_logged:
                log.info("%s: not downloaded from iCloud yet; asking iCloud to download it", path.name)
            self._download(path)
        self._download_logged = waiting  # forget files that have arrived or gone

    def run_forever(self, stop: threading.Event, interval: float = SCAN_INTERVAL_SECONDS) -> None:
        log.info("journalOS started; scanning every %ss", interval)
        while not stop.is_set():
            try:
                self.scan_once()
            except Exception:
                log.exception("Unexpected error during scan; continuing")
            stop.wait(interval)
        log.info("journalOS stopped")

    def _prune_if_due(self) -> None:
        today = self._today()
        if today == self._last_prune:
            return
        self._last_prune = today
        try:
            prune_archive(self._config.archive_path, self._config.audio_retention_days, today)
        except OSError:
            log.exception("Retention clean-up failed; will try again tomorrow")
