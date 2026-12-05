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
- Date folders make retention (PR 6) a matter of deleting whole folders older
  than AUDIO_RETENTION_DAYS, without parsing filenames.
- failed/ is never touched by retention, so nothing you might want to rescue
  is deleted automatically.
- Nothing is ever overwritten: if a file of the same name is already in the
  destination, the new one gets a "-1", "-2"... suffix.
- The audio moves first, then the sidecar. If the app dies in between, the
  lone sidecar stays in the inbox and is flagged by the 24h alert.
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from journalos.inbox import Item

FAILED_FOLDER = "failed"


def archive_item(item: Item, archive_root: Path, recorded_at: datetime) -> Path:
    """Move a processed recording into its date folder. Returns that folder."""
    return _move_files(item, archive_root / f"{recorded_at:%Y-%m-%d}")


def fail_item(item: Item, archive_root: Path) -> Path:
    """Move a recording that couldn't be processed into failed/. Returns that folder."""
    return _move_files(item, archive_root / FAILED_FOLDER)


def _move_files(item: Item, destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    for source in (item.audio, item.sidecar):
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
