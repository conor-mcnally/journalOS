"""Copy a recording's photo previews into the vault, next to the journal.

Layout (matches Conor's existing attachments):
    <vault>/Journal/attachments/<yyyy-MM-dd> <HH-mm>-1.jpg
    <vault>/Journal/attachments/<yyyy-MM-dd> <HH-mm>-2.jpg

Design notes:
- The previews are small (the phone resizes them before saving); the
  original stays in Photos, and the note links to it through the
  "Journal Photo" shortcut (see note.py). Nothing here resizes images, so
  no image library is needed.
- Never overwrites. Each copy is created with exclusive-create mode; if the
  name is taken by a different file, the number goes up until one is free.
- Safe to repeat: if the exact same bytes are already there (the app
  crashed after copying, before the note was written), that file is reused
  instead of making a second copy.
- Every copy is read back and compared before the note links to it.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from journalos.note import ATTACHMENTS_FOLDER, JOURNAL_FOLDER, NotePhoto


def copy_photos(vault: Path, recorded_at: datetime, photos: Iterable[tuple[Path, datetime]]) -> list[NotePhoto]:
    """Copy each (inbox file, time taken) into the vault, in order. Returns what was copied."""
    folder = vault / JOURNAL_FOLDER / ATTACHMENTS_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    prefix = f"{recorded_at:%Y-%m-%d %H-%M}"
    used: set[str] = set()
    copied = []
    for source, taken in photos:
        data = source.read_bytes()
        name = save_unique(folder, prefix, source.suffix.lower(), data, used)
        used.add(name)
        copied.append(NotePhoto(name=name, taken=taken))
    return copied


def save_unique(folder: Path, prefix: str, suffix: str, data: bytes, used: set[str]) -> str:
    """Write data under the first free "<prefix>-N<suffix>" (or reuse an identical file). Returns the name."""
    for n in itertools.count(1):
        name = f"{prefix}-{n}{suffix}"
        if name in used:
            continue
        path = folder / name
        try:
            f = path.open("xb")  # "x" fails if the file exists
        except FileExistsError:
            if path.read_bytes() == data:
                return name  # already copied on an earlier attempt
            continue  # a different photo; try the next number
        try:
            with f:
                f.write(data)
            if path.read_bytes() != data:
                raise OSError(f"Photo did not save correctly: {name}")
        except BaseException:
            path.unlink(missing_ok=True)  # our own half-written copy; don't leave it in the vault
            raise
        return name
    raise AssertionError("unreachable")
