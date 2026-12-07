"""Move processed (or failed) recordings out of the inbox.

Layout:
    ARCHIVE_PATH/
    ├── 2026-12-05/          one folder per recording date
    │   ├── 2026-12-05T21-14-03.m4a
    │   └── 2026-12-05T21-14-03.json
    └── failed/              recordings that couldn't be processed
        ├── 2026-12-05T22-00-00.m4a
        └── 2026-12-05T22-00-00.json

Design notes:
- Date folders make retention simple: audio in folders older than
  AUDIO_RETENTION_DAYS is deleted, without parsing filenames.
- Sidecar JSON files are kept permanently. They hold only what the phone
  captured (time, coordinates, place, weather), never journal text, are a
  few hundred bytes each, and are the original record if a later feature
  needs a field the notes don't use yet.
- failed/ is never touched by retention, so nothing you might want to rescue
  is deleted automatically.
- Nothing is ever overwritten: if a file of the same name is already in the
  destination, the new one gets a "-1", "-2"... suffix.
- The audio moves first, then the sidecar, then any photos. If the app dies
  in between, what's left in the inbox is flagged by the 24h alert.
- Photo previews that made it into the vault are deleted from the inbox by
  the pipeline, not archived (the vault copy is the one that's kept). Any
  others (no note was written, or the sidecar didn't list them) are moved
  here with the recording, so nothing is lost. Retention never deletes them.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from pathlib import Path

from journalos.inbox import AUDIO_SUFFIX, Item

log = logging.getLogger(__name__)

FAILED_FOLDER = "failed"


def archive_item(item: Item, archive_root: Path, recorded_at: datetime, photos: Iterable[Path] = ()) -> Path:
    """Move a processed recording, plus the given photos, into its date folder. Returns that folder."""
    return _move_files((item.audio, item.sidecar, *photos), archive_root / f"{recorded_at:%Y-%m-%d}")


def fail_item(item: Item, archive_root: Path) -> Path:
    """Move a recording that couldn't be processed, photos included, into failed/. Returns that folder."""
    return _move_files((item.audio, item.sidecar, *item.photos), archive_root / FAILED_FOLDER)


def _move_files(sources: Iterable[Path | None], destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    for source in sources:
        if source is not None and source.exists():
            shutil.move(source, _free_path(destination / source.name))
    return destination


def _free_path(path: Path) -> Path:
    if not path.exists():
        return path
    n = 1
    while True:
        candidate = path.with_name(f"{path.stem}-{n}{path.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def prune_archive(archive_root: Path, retention_days: int, today: date) -> list[Path]:
    """Delete archived audio older than retention_days. Returns the folders audio was deleted from.

    A folder dated exactly retention_days ago is kept; one day older loses its audio.
    retention_days=0 means keep forever.

    Deliberately cautious: only folders named like a date (yyyy-mm-dd) are
    considered and only .m4a files inside them are deleted. Sidecar JSON and
    anything else stay. failed/ is never touched.
    """
    if retention_days == 0 or not archive_root.is_dir():
        return []
    cutoff = today - timedelta(days=retention_days)
    cleared = []
    for folder in sorted(archive_root.iterdir()):
        if not folder.is_dir():
            continue
        try:
            folder_date = date.fromisoformat(folder.name)
        except ValueError:
            continue  # failed/ and anything else that isn't a date folder
        if folder_date >= cutoff:
            continue
        audio = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() == AUDIO_SUFFIX]
        for f in audio:
            f.unlink()
        if audio:
            cleared.append(folder)
    if cleared:
        log.info("Retention: deleted audio from %d archive folder(s) older than %d days", len(cleared), retention_days)
    return cleared
