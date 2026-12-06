"""Render a journal entry as Markdown and write it into the Obsidian vault.

The format copies Conor's existing iPhone Shortcut exactly:
    Journal/<yyyy-MM-dd> <HH-mm> <Title>.md
with the same properties block, then the transcript as the body.

Design notes:
- Times come from the recording's own timezone (as the phone's clock showed),
  not the Mac's, so a note recorded abroad keeps its local time.
- `mood` is copied from the phone (the Mood Grid word) or left empty if
  skipped. The mood tracker itself is frozen; this just records the value.
- Text values are written in double quotes, so a title like "No" or "1984"
  isn't read as true/false or a number. JSON string syntax is valid YAML, so
  json.dumps does the escaping.
- `audio:` names the recording a note came from. Before writing, we look for
  an existing note with the same `audio:`; if found, the recording was already
  handled (e.g. the app crashed before archiving) and we don't write a second
  note with a different Groq title.
- Notes are created with exclusive-create mode: an existing file is never
  opened for writing, so existing notes can never be modified.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

JOURNAL_FOLDER = "Journal"
SCHEMA_VERSION = 1


class NoteExistsError(Exception):
    """A different note already has this filename (see issue #3)."""


@dataclass(frozen=True)
class Entry:
    recorded_at: datetime
    title: str  # already cleaned by title.clean_title / fallback_title
    transcript: str
    audio_name: str  # e.g. "2026-12-05T21-14-03.m4a"
    source: str  # e.g. "groq-whisper-large-v3-turbo"
    lat: float | None = None
    lon: float | None = None
    place: str | None = None
    weather: str | None = None
    mood: str | None = None


def note_filename(entry: Entry) -> str:
    return f"{entry.recorded_at:%Y-%m-%d} {entry.recorded_at:%H-%M} {entry.title}.md"


def _q(value: str | None) -> str:
    """Quoted YAML text, or nothing (an empty property) when unknown."""
    return "" if value is None else " " + json.dumps(value, ensure_ascii=False)


def render_note(entry: Entry) -> str:
    coordinates = f"[{entry.lat}, {entry.lon}]" if entry.lat is not None and entry.lon is not None else "[]"
    lines = [
        "---",
        f"date: {entry.recorded_at:%Y-%m-%d}",
        f'time: "{entry.recorded_at:%H:%M}"',
        f"schema_version: {SCHEMA_VERSION}",
        f"title:{_q(entry.title)}",
        "tags: []",
        f"mood:{_q(entry.mood)}",
        f"location:{_q(entry.place)}",
        f"coordinates: {coordinates}",
        "people: []",
        f"weather:{_q(entry.weather)}",
        f"source:{_q(entry.source)}",
        "raw_preserved: true",
        f"audio:{_q(entry.audio_name)}",
        "---",
        entry.transcript.strip(),
        "",
    ]
    return "\n".join(lines)


def find_note_for_recording(vault: Path, recorded_at: datetime, audio_name: str) -> Path | None:
    """Return an existing note made from this recording, if any.

    Only notes with the same date and minute in their filename are checked,
    so this stays fast however big the journal gets.
    """
    folder = vault / JOURNAL_FOLDER
    if not folder.is_dir():
        return None
    prefix = f"{recorded_at:%Y-%m-%d} {recorded_at:%H-%M} "
    marker = f"audio:{_q(audio_name)}"
    for candidate in sorted(folder.glob(f"{prefix}*.md")):
        try:
            frontmatter = candidate.read_text(encoding="utf-8").split("\n---", 1)[0]
        except (OSError, UnicodeDecodeError):
            continue
        if marker in frontmatter.splitlines():
            return candidate
    return None


def write_note(vault: Path, entry: Entry) -> Path:
    """Create the note and return its path. Never overwrites anything.

    If this recording already has a note, returns that note's path instead.
    """
    existing = find_note_for_recording(vault, entry.recorded_at, entry.audio_name)
    if existing is not None:
        return existing

    folder = vault / JOURNAL_FOLDER
    folder.mkdir(exist_ok=True)
    path = folder / note_filename(entry)
    content = render_note(entry)
    try:
        with path.open("x", encoding="utf-8") as f:  # "x" fails if the file exists
            f.write(content)
    except FileExistsError as e:
        raise NoteExistsError(f"A different note already exists: {path.name}") from e

    if path.read_text(encoding="utf-8") != content:
        raise OSError(f"Note did not save correctly: {path.name}")
    return path
