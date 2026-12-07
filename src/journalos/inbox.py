"""Find recordings in the inbox and decide when each one is ready to process.

The iPhone Shortcut drops two files per recording into the inbox:
    <stem>.m4a   the audio
    <stem>.json  the sidecar (timestamp, optional lat/lon)
plus, optionally, small photo previews:
    <stem>-1.jpg, <stem>-2.jpg, ...

Design notes:
- iCloud may show a file as a placeholder until it has downloaded. Older
  macOS uses a separate ".<name>.icloud" file; current macOS uses the real
  file name with a "dataless" flag (real size, but no contents yet). Both
  mark the item as still syncing, so we never read them. Dataless files are
  listed on the Item so the runner can ask iCloud to download them
  (icloud.py).
- "Ready" means: both files present, nothing is a placeholder (photos
  included), audio is not empty, and every file's size + modification time
  is unchanged since the previous scan. Comparing two scans (rather than sleeping and re-checking)
  keeps this logic free of timers, so tests run instantly.
- A photo the sidecar lists but that hasn't appeared in the inbox at all
  can't be spotted here (scanning doesn't read the sidecar). pipeline.py
  checks for that once the sidecar is loaded.
- A bad entry in the sidecar's "photos" list is skipped with a warning, not
  an error: a broken photo never blocks the journal entry.
- Scanning is read-only. Nothing in this module moves or deletes files.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

AUDIO_SUFFIX = ".m4a"
SIDECAR_SUFFIX = ".json"
PHOTO_SUFFIXES = (".jpg", ".jpeg")
_PHOTO_NAME = re.compile(r"^(?P<stem>.+)-\d+$")  # "<stem>-1" -> "<stem>"
ICLOUD_SUFFIX = ".icloud"
SF_DATALESS = 0x40000000  # macOS file flag: contents not downloaded yet (stat.SF_DATALESS from Python 3.13)


@dataclass(frozen=True)
class Item:
    """One recording, possibly with a file still missing or syncing."""

    stem: str
    audio: Path | None = None
    sidecar: Path | None = None
    photos: tuple[Path, ...] = ()  # "<stem>-N.jpg" previews, sorted by name
    syncing: bool = False  # an iCloud placeholder exists for one of its files
    dataless: tuple[Path, ...] = ()  # its files that are placeholders waiting to download

    @property
    def complete(self) -> bool:
        return self.audio is not None and self.sidecar is not None and not self.syncing


def _is_dataless(path: Path) -> bool:
    # st_flags only exists on macOS/BSD; elsewhere nothing is ever a placeholder.
    return bool(getattr(path.stat(), "st_flags", 0) & SF_DATALESS)


def _recording_stem(file_name: Path) -> str | None:
    """Which recording a file belongs to, or None if it isn't one of ours."""
    suffix = file_name.suffix.lower()
    if suffix in (AUDIO_SUFFIX, SIDECAR_SUFFIX):
        return file_name.stem
    if suffix in PHOTO_SUFFIXES:
        match = _PHOTO_NAME.match(file_name.stem)
        return match["stem"] if match else None
    return None


def scan(inbox: Path) -> list[Item]:
    """List every recording in the inbox, complete or not, sorted by stem."""
    found: dict[str, dict] = {}

    for entry in inbox.iterdir():
        name = entry.name
        if name.startswith(".") and name.endswith(ICLOUD_SUFFIX):
            # ".2026-12-05T21-14-03.m4a.icloud" -> "2026-12-05T21-14-03.m4a"
            stem = _recording_stem(Path(name[1 : -len(ICLOUD_SUFFIX)]))
            if stem is not None:
                found.setdefault(stem, {})["syncing"] = True
            continue
        if name.startswith(".") or not entry.is_file():
            continue
        stem = _recording_stem(entry)
        if stem is None:
            continue
        try:
            dataless = _is_dataless(entry)
        except FileNotFoundError:
            continue  # vanished mid-scan
        parts = found.setdefault(stem, {})
        suffix = entry.suffix.lower()
        if suffix == AUDIO_SUFFIX:
            parts["audio"] = entry
        elif suffix == SIDECAR_SUFFIX:
            parts["sidecar"] = entry
        else:
            parts["photos"] = tuple(sorted(parts.get("photos", ()) + (entry,)))
        if dataless:
            parts["syncing"] = True
            parts["dataless"] = parts.get("dataless", ()) + (entry,)

    return [Item(stem=stem, **parts) for stem, parts in sorted(found.items())]


Signature = tuple[int, ...]  # size and mtime of the audio, the sidecar, then each photo


def _signature(item: Item) -> Signature | None:
    sig: list[int] = []
    try:
        for path in (item.audio, item.sidecar, *item.photos):
            st = path.stat()  # type: ignore[union-attr]
            sig += (st.st_size, st.st_mtime_ns)
    except FileNotFoundError:
        return None  # vanished between scan and stat
    return tuple(sig)


class ReadinessTracker:
    """Remembers what each item looked like on the previous scan.

    Call ready() once per scan. An item is returned only when it is complete
    and looks exactly the same as it did last time.
    """

    def __init__(self) -> None:
        self._last: dict[str, Signature] = {}

    def ready(self, items: Iterable[Item]) -> list[Item]:
        current: dict[str, Signature] = {}
        ready: list[Item] = []
        for item in items:
            if not item.complete:
                continue
            sig = _signature(item)
            if sig is None:
                continue
            current[item.stem] = sig
            audio_size = sig[0]
            if audio_size > 0 and self._last.get(item.stem) == sig:
                ready.append(item)
        self._last = current
        return ready


# --- Sidecar ---------------------------------------------------------------


class SidecarError(ValueError):
    """The sidecar JSON is unreadable or has invalid values."""


@dataclass(frozen=True)
class Photo:
    """One photo preview listed in the sidecar."""

    file: str  # e.g. "2026-12-05T21-14-03-1.jpg", in the inbox next to the audio
    taken: datetime  # when the original photo was taken; always timezone-aware


@dataclass(frozen=True)
class Sidecar:
    recorded_at: datetime  # always timezone-aware
    lat: float | None = None
    lon: float | None = None
    place: str | None = None  # e.g. "Belfast", worked out on the phone
    weather: str | None = None  # e.g. "Light rain, 9°C", from the phone
    mood: str | None = None  # e.g. "anxious", from the Mood Grid (Yale Mood Meter word)
    photos: tuple[Photo, ...] = ()


def load_sidecar(path: Path) -> Sidecar:
    """Parse a sidecar file.

    Expected shape (see docs/inbox-format.md):
        {"timestamp": "2026-12-05T21:14:03+00:00", "lat": 54.6, "lon": -5.9,
         "place": "Belfast", "weather": "Light rain, 9°C", "mood": "calm",
         "photos": [{"file": "<stem>-1.jpg", "taken": "2026-12-05T20:50:12+00:00"}]}
    Everything except timestamp is optional; missing, null or "" means unknown.
    A timestamp without a timezone is treated as this Mac's local time.
    Bad entries in "photos" are skipped with a warning rather than raising.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SidecarError(f"{path.name}: cannot read JSON ({e})") from e
    if not isinstance(data, dict):
        raise SidecarError(f"{path.name}: expected a JSON object")

    raw_ts = data.get("timestamp")
    if not isinstance(raw_ts, str) or not raw_ts.strip():
        raise SidecarError(f"{path.name}: missing 'timestamp'")
    try:
        recorded_at = datetime.fromisoformat(raw_ts.strip())
    except ValueError as e:
        raise SidecarError(f"{path.name}: 'timestamp' is not ISO 8601: {raw_ts!r}") from e
    recorded_at = _aware(recorded_at)

    lat = _coordinate(data.get("lat"), "lat", 90, path)
    lon = _coordinate(data.get("lon"), "lon", 180, path)
    if (lat is None) != (lon is None):
        raise SidecarError(f"{path.name}: has only one of 'lat'/'lon'")

    place = _optional_text(data.get("place"), "place", path)
    weather = _optional_text(data.get("weather"), "weather", path)
    mood = _optional_text(data.get("mood"), "mood", path)

    photos = _photos(data.get("photos"), path)

    return Sidecar(
        recorded_at=recorded_at, lat=lat, lon=lon, place=place, weather=weather, mood=mood, photos=photos
    )


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.astimezone()


def _photos(value: object, path: Path) -> tuple[Photo, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        log.warning("%s: 'photos' is not a list; ignoring it", path.name)
        return ()
    name = re.compile(rf"^{re.escape(path.stem)}-\d+\.jpe?g$", re.IGNORECASE)  # matches PHOTO_SUFFIXES
    photos: list[Photo] = []
    for n, entry in enumerate(value, start=1):
        try:
            if not isinstance(entry, dict):
                raise ValueError("not an object")
            file, taken = entry.get("file"), entry.get("taken")
            if not isinstance(file, str) or not name.match(file):
                raise ValueError(f"'file' must be named {path.stem}-<number>.jpg")
            if not isinstance(taken, str):
                raise ValueError("missing 'taken'")
            photos.append(Photo(file=file, taken=_aware(datetime.fromisoformat(taken.strip()))))
        except ValueError as e:
            log.warning("%s: skipping photo %d (%s)", path.name, n, e)
    return tuple(photos)


def _optional_text(value: object, key: str, path: Path) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise SidecarError(f"{path.name}: '{key}' must be text")
    text = " ".join(value.split())  # collapse newlines/extra spaces
    return text or None


def _coordinate(value: object, key: str, limit: float, path: Path) -> float | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise SidecarError(f"{path.name}: '{key}' must be a number")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as e:
        raise SidecarError(f"{path.name}: '{key}' must be a number, got {value!r}") from e
    if not math.isfinite(number) or not -limit <= number <= limit:
        raise SidecarError(f"{path.name}: '{key}' out of range: {number}")
    return number
