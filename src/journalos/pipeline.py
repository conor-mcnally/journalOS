"""Process one ready recording: transcribe → title → write note → archive.

Design notes:
- Order matters. Audio is archived only after the note is written and
  verified, so a crash at any point can never lose a recording.
- Before calling Groq, we check whether this recording already has a note
  (e.g. the app crashed before archiving last time). If so, we just archive it.
- Two kinds of failure:
    * permanent (bad sidecar, file too big, name clash): retrying
      won't help, so the recording goes straight to ARCHIVE_PATH/failed/.
    * temporary (Groq down, network, disk hiccup): retried after 1 minute,
      then 10 minutes; after the 3rd failed attempt it goes to failed/.
- No speech (silence, or an accidental tap under 2 seconds; see
  transcribe.py) isn't a failure: the recording is archived as usual, with
  no note and no alert, just a log line.
- An expired or invalid Groq key is its own case: recordings stay in the
  inbox (not failed/), attempts aren't counted, and we check again every
  10 minutes. Once the key is replaced and the app restarted, they process.
- Attempt counts live in memory. If the app restarts, a recording gets a
  fresh 3 attempts, which is harmless.
- Log messages name the recording and the error type, never transcript text.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from pathlib import Path

from journalos.archive import archive_item, fail_item
from journalos.config import Config
from journalos.inbox import Item, ReadinessTracker, SidecarError, load_sidecar, scan
from journalos.note import Entry, NoteExistsError, find_note_for_recording, write_note
from journalos.title import Titler, make_title
from journalos.transcribe import FileTooLargeError, GroqKeyError, Transcriber

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=10))  # wait after attempt 1, 2
KEY_RECHECK_DELAY = timedelta(minutes=10)


class Status(StrEnum):
    DONE = "done"  # note written, audio archived
    ALREADY_DONE = "already_done"  # note existed already; audio archived
    SKIPPED = "skipped"  # no speech; archived without a note
    RETRY = "retry"  # temporary failure; will try again later
    WAITING = "waiting"  # waiting for the next retry time
    FAILED = "failed"  # moved to failed/
    KEY_INVALID = "key_invalid"  # Groq key expired/invalid; left in the inbox


@dataclass(frozen=True)
class Result:
    stem: str
    status: Status
    note: Path | None = None
    reason: str | None = None


class PermanentError(Exception):
    """Retrying won't fix this recording."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Pipeline:
    def __init__(
        self,
        config: Config,
        transcriber: Transcriber,
        titler: Titler | None,
        source: str,
        clock: Callable[[], datetime] = _utc_now,
    ):
        self._config = config
        self._transcriber = transcriber
        self._titler = titler
        self._source = source
        self._clock = clock
        self._attempts: dict[str, int] = {}
        self._next_try: dict[str, datetime] = {}

    def process(self, item: Item) -> Result:
        now = self._clock()
        next_try = self._next_try.get(item.stem)
        if next_try is not None and now < next_try:
            return Result(item.stem, Status.WAITING)

        try:
            status, note = self._process(item)
        except PermanentError as e:
            return self._fail(item, str(e))
        except GroqKeyError as e:
            self._next_try[item.stem] = now + KEY_RECHECK_DELAY
            log.error("%s: %s; left in the inbox", item.stem, e)
            return Result(item.stem, Status.KEY_INVALID, reason=str(e))
        except Exception as e:  # temporary: retry later
            reason = f"{type(e).__name__}: {e}"
            attempts = self._attempts.get(item.stem, 0) + 1
            if attempts >= MAX_ATTEMPTS:
                return self._fail(item, f"gave up after {attempts} attempts ({reason})")
            self._attempts[item.stem] = attempts
            self._next_try[item.stem] = now + RETRY_DELAYS[attempts - 1]
            log.warning("%s: attempt %d failed (%s); will retry", item.stem, attempts, reason)
            return Result(item.stem, Status.RETRY, reason=reason)

        self._forget(item.stem)
        if status == Status.SKIPPED:
            log.info("%s: skipped: no speech; archived without a note", item.stem)
        elif status == Status.ALREADY_DONE:
            log.info("%s: note already existed; archived audio", item.stem)
        else:
            log.info("%s: wrote %s", item.stem, note.name)  # type: ignore[union-attr]
        return Result(item.stem, status, note=note)

    def _process(self, item: Item) -> tuple[Status, Path | None]:
        assert item.audio is not None and item.sidecar is not None
        vault, archive = self._config.vault_path, self._config.archive_path

        try:
            sidecar = load_sidecar(item.sidecar)
        except SidecarError as e:
            raise PermanentError(str(e)) from e

        existing = find_note_for_recording(vault, sidecar.recorded_at, item.audio.name)
        if existing is not None:
            archive_item(item, archive, sidecar.recorded_at)
            return Status.ALREADY_DONE, existing

        try:
            transcript = self._transcriber.transcribe(item.audio)
        except FileTooLargeError as e:
            raise PermanentError(str(e)) from e
        if not transcript.strip():
            archive_item(item, archive, sidecar.recorded_at)
            return Status.SKIPPED, None

        entry = Entry(
            recorded_at=sidecar.recorded_at,
            title=make_title(transcript, self._titler),
            transcript=transcript,
            audio_name=item.audio.name,
            source=self._source,
            lat=sidecar.lat,
            lon=sidecar.lon,
            place=sidecar.place,
            weather=sidecar.weather,
            mood=sidecar.mood,
        )
        try:
            note = write_note(vault, entry)
        except NoteExistsError as e:
            raise PermanentError(str(e)) from e

        archive_item(item, archive, sidecar.recorded_at)
        return Status.DONE, note

    def _fail(self, item: Item, reason: str) -> Result:
        self._forget(item.stem)
        try:
            fail_item(item, self._config.archive_path)
        except OSError as e:
            # Couldn't move it; leave it in the inbox and don't keep hammering it.
            self._next_try[item.stem] = datetime.max.replace(tzinfo=timezone.utc)
            reason = f"{reason}; also could not move to failed/ ({type(e).__name__})"
        log.error("%s: failed: %s", item.stem, reason)
        return Result(item.stem, Status.FAILED, reason=reason)

    def _forget(self, stem: str) -> None:
        self._attempts.pop(stem, None)
        self._next_try.pop(stem, None)


@dataclass(frozen=True)
class ScanResult:
    items: list[Item]  # everything in the inbox at the start of the scan
    results: list[Result]  # what happened to the ones that were ready


def process_inbox(inbox: Path, tracker: ReadinessTracker, pipeline: Pipeline) -> ScanResult:
    """One scan: process every recording that is ready."""
    items = scan(inbox)
    return ScanResult(items, [pipeline.process(item) for item in tracker.ready(items)])


def build_pipeline(config: Config) -> Pipeline:
    """Wire up the real Groq-backed pipeline."""
    from journalos.groq_client import make_groq_client
    from journalos.title import GroqTitler
    from journalos.transcribe import GroqTranscriber

    client = make_groq_client(config)
    return Pipeline(
        config,
        transcriber=GroqTranscriber(client, config.groq_transcribe_model),
        titler=GroqTitler(client, config.groq_title_model),
        source=f"groq-{config.groq_transcribe_model}",
    )
