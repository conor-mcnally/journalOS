"""Find recordings in the inbox and decide when each one is ready to process.

The iPhone Shortcut drops two files per recording into the inbox:
    <stem>.m4a   the audio
    <stem>.json  the sidecar (timestamp, optional lat/lon)

Design notes:
- iCloud may show a file as a placeholder until it has downloaded. Older
  macOS uses a separate ".<name>.icloud" file; current macOS uses the real
  file name with a "dataless" flag (real size, but no contents yet). Both
  mark the item as still syncing, so we never read them. Dataless files are
  listed on the Item so the runner can ask iCloud to download them
  (icloud.py).
- "Ready" means: both files present, neither is a placeholder, audio is not
  empty, and both files' size + modification time are unchanged since the
  previous scan. Comparing two scans (rather than sleeping and re-checking)
  keeps this logic free of timers, so tests run instantly.
- Scanning is read-only. Nothing in this module moves or deletes files.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

AUDIO_SUFFIX = ".m4a"
SIDECAR_SUFFIX = ".json"
ICLOUD_SUFFIX = ".icloud"
SF_DATALESS = 0x40000000  # macOS file flag: contents not downloaded yet (stat.SF_DATALESS from Python 3.13)


@dataclass(frozen=True)
class Item:
    """One recording, possibly with a file still missing or syncing."""

    stem: str
    audio: Path | None = None
    sidecar: Path | None = None
    syncing: bool = False  # an iCloud placeholder exists for one of its files
    dataless: tuple[Path, ...] = ()  # its files that are placeholders waiting to download

    @property
    def complete(self) -> bool:
        return self.audio is not None and self.sidecar is not None and not self.syncing


def _is_dataless(path: Path) -> bool:
    # st_flags only exists on macOS/BSD; elsewhere nothing is ever a placeholder.
    return bool(getattr(path.stat(), "st_flags", 0) & SF_DATALESS)


def scan(inbox: Path) -> list[Item]:
    """List every recording in the inbox, complete or not, sorted by stem."""
    found: dict[str, dict] = {}

    for entry in inbox.iterdir():
        name = entry.name
        if name.startswith(".") and name.endswith(ICLOUD_SUFFIX):
            # ".2026-12-05T21-14-03.m4a.icloud" -> "2026-12-05T21-14-03.m4a"
            real = Path(name[1 : -len(ICLOUD_SUFFIX)])
            if real.suffix.lower() in (AUDIO_SUFFIX, SIDECAR_SUFFIX):
                found.setdefault(real.stem, {})["syncing"] = True
            continue
        if name.startswith(".") or not entry.is_file():
            continue
        suffix = entry.suffix.lower()
        if suffix not in (AUDIO_SUFFIX, SIDECAR_SUFFIX):
            continue
        try:
            dataless = _is_dataless(entry)
        except FileNotFoundError:
            continue  # vanished mid-scan
        parts = found.setdefault(entry.stem, {})
        parts["audio" if suffix == AUDIO_SUFFIX else "sidecar"] = entry
        if dataless:
            parts["syncing"] = True
            parts["dataless"] = parts.get("dataless", ()) + (entry,)

    return [Item(stem=stem, **parts) for stem, parts in sorted(found.items())]


Signature = tuple[int, int, int, int]  # audio size, audio mtime, sidecar size, sidecar mtime


def _signature(item: Item) -> Signature | None:
    try:
        a = item.audio.stat()  # type: ignore[union-attr]
        s = item.sidecar.stat()  # type: ignore[union-attr]
    except FileNotFoundError:
        return None  # vanished between scan and stat
    return (a.st_size, a.st_mtime_ns, s.st_size, s.st_mtime_ns)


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
class Sidecar:
    recorded_at: datetime  # always timezone-aware
    lat: float | None = None
    lon: float | None = None
    place: str | None = None  # e.g. "Belfast", worked out on the phone
    weather: str | None = None  # e.g. "Light rain, 9°C", from the phone
    mood: str | None = None  # e.g. "anxious", from the Mood Grid (Yale Mood Meter word)


def load_sidecar(path: Path) -> Sidecar:
    """Parse a sidecar file.

    Expected shape (see docs/inbox-format.md):
        {"timestamp": "2026-12-05T21:14:03+00:00", "lat": 54.6, "lon": -5.9,
         "place": "Belfast", "weather": "Light rain, 9°C", "mood": "calm"}
    Everything except timestamp is optional; missing, null or "" means unknown.
    A timestamp without a timezone is treated as this Mac's local time.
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
    if recorded_at.tzinfo is None:
        recorded_at = recorded_at.astimezone()

    lat = _coordinate(data.get("lat"), "lat", 90, path)
    lon = _coordinate(data.get("lon"), "lon", 180, path)
    if (lat is None) != (lon is None):
        raise SidecarError(f"{path.name}: has only one of 'lat'/'lon'")

    place = _optional_text(data.get("place"), "place", path)
    weather = _optional_text(data.get("weather"), "weather", path)
    mood = _optional_text(data.get("mood"), "mood", path)

    return Sidecar(recorded_at=recorded_at, lat=lat, lon=lon, place=place, weather=weather, mood=mood)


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
