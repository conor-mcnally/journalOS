"""One-off import of an Apple Journal export into the vault.

    uv run journalos import-apple-journal ~/Downloads/AppleJournalEntries --dry-run

The export (Journal on Mac: File > Export) is a folder of:
    index.html
    Entries/<yyyy-MM-dd>[_<Title>].html    one page per entry
    Resources/<UUID>.<ext>                 photos, video, map/music images
    Resources/<UUID>.json                  metadata for each attachment

Design notes:
- Nothing in the export is thrown away. The whole folder is copied into
  the archive, and each note gets a sidecar JSON there with every
  attachment's metadata (map visits with coordinates, music, workouts,
  State of Mind, photo dates and places). Features that are frozen today
  (photo map, mood tracker) can be built from these later without a
  re-export. Archive layout:
      <archive>/apple-journal/export-<yyyy-MM-dd>/   the raw export
      <archive>/apple-journal/notes/<note name>.json one per note
  Neither is a date folder, so audio retention never touches them.
- What can be used now goes in the note: the text (bold, italic and lists
  kept), title, State of Mind words as `mood`, a place and coordinates for
  the Obsidian map, and photo previews.
- Apple's export has a date per entry but no time, so notes are named
  "<yyyy-MM-dd> <Title>.md" and `time:` is left empty rather than made up.
- Untitled entries get the first few words of the text as a title, as the
  pipeline does when Groq is down. Nothing is sent to Groq: old entries
  never leave the Mac.
- Photos and live photos become small JPEG previews (made with macOS's
  built-in `sips`, so no image library), linked to the original through the
  "Journal Photo" shortcut like pipeline notes. Videos show their preview
  frame the same way; the .mov stays in the archived export.
- Journal sometimes exports a generic icon instead of a photo. The photo's
  date taken is still there, so the importer looks it up in the Mac's
  Photos library (nearest within MATCH_SECONDS) and makes the preview from
  the thumbnail Photos keeps on disk, which exists even when the original
  is only in iCloud. It reads a copy of the Photos database, never the live
  one. Videos are left as links for now.
- Safe to re-run: each note records its source as `apple_journal:`, and an
  entry that already has a note is skipped. Notes are created with
  exclusive-create mode, so existing notes are never modified.
- macOS only (sips). Parsing is plain stdlib html.parser.
"""

from __future__ import annotations

import bisect
import json
import re
import shutil
import sqlite3
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

from journalos.note import (
    ATTACHMENTS_FOLDER,
    JOURNAL_FOLDER,
    PHOTO_WIDTH,
    SCHEMA_VERSION,
    NotePhoto,
    _q,
    photo_link,
    photo_url,
)
from journalos.photos import save_unique
from journalos.title import clean_title, fallback_title

SOURCE = "apple-journal"
ARCHIVE_FOLDER = "apple-journal"  # inside the archive
APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=UTC)  # Apple's dates count seconds from here
PREVIEW_MAX_PIXELS = 1024  # longest side; change freely
PREVIEW_QUALITY = 70  # JPEG quality, 0-100
PHOTO_KINDS = {"photo", "livePhoto", "video"}  # attachments shown as previews in the note
UNTITLED = "Untitled"
MATCH_SECONDS = 1.0  # Journal stores whole seconds; Photos keeps fractions


@dataclass
class Asset:
    id: str
    kind: str  # e.g. "photo", "livePhoto", "video", "multiPinMap", "stateOfMind"
    image: Path | None = None  # what the export shows (for a video, its preview frame)
    placeholder: bool = False  # the export has only a generic icon, not the photo itself
    video: Path | None = None
    meta: dict = field(default_factory=dict)  # Resources/<id>.json, as exported

    @property
    def preview_source(self) -> Path | None:
        """The file to make a preview from, or None if the export only has a placeholder."""
        if self.placeholder or self.kind not in PHOTO_KINDS:
            return None
        return self.image or self.video

    @property
    def taken(self) -> datetime | None:
        seconds = self.meta.get("date")
        return APPLE_EPOCH + timedelta(seconds=seconds) if isinstance(seconds, (int, float)) else None


@dataclass
class JournalEntry:
    source: Path  # Entries/<name>.html
    day: date
    title: str  # as written in Journal; "" if untitled
    body: str  # Markdown
    assets: list[Asset]

    @property
    def display_title(self) -> str:
        if self.title:
            return self.title
        return fallback_title(self.body) if self.body.strip() else UNTITLED

    @property
    def mood(self) -> str | None:
        """State of Mind words, e.g. "calm, content" (lowercase like the Mood Grid)."""
        for a in self.assets:
            if a.kind == "stateOfMind" and a.meta.get("labels"):
                return a.meta["labels"].lower()
        return None

    @property
    def location(self) -> tuple[str | None, float | None, float | None]:
        """(place, lat, lon): the first map visit, else the first photo's place name."""
        for a in self.assets:
            for visit in a.meta.get("visits", []):
                lat, lon = visit.get("latitude"), visit.get("longitude")
                if lat is not None and lon is not None:
                    return visit.get("city") or visit.get("placeName") or None, lat, lon
        for a in self.assets:
            if a.meta.get("placeName"):
                return a.meta["placeName"], None, None
        return None, None, None

    @property
    def transcript(self) -> str | None:
        """Text of an audio recording attached in Journal (the audio itself isn't exported)."""
        for a in self.assets:
            if a.kind == "audio" and a.meta.get("transcript"):
                return a.meta["transcript"].strip()
        return None


# ---------- reading the export ----------


def read_export(export: Path) -> list[JournalEntry]:
    entries_dir = export / "Entries"
    if not entries_dir.is_dir():
        raise FileNotFoundError(f"No Entries/ folder in {export}. Is this an Apple Journal export?")
    return [parse_entry(p) for p in sorted(entries_dir.glob("*.html"))]


def parse_entry(path: Path) -> JournalEntry:
    html = path.read_text(encoding="utf-8")
    parser = _EntryParser(_span_styles(html))
    parser.feed(html)
    parser.close()
    resources = path.parent.parent / "Resources"
    for asset in parser.assets:
        meta_file = resources / f"{asset.id}.json"
        if meta_file.exists():
            asset.meta = json.loads(meta_file.read_text(encoding="utf-8"))
        asset.image = _resolve(path, asset.image)
        asset.video = _resolve(path, asset.video)
    return JournalEntry(
        source=path,
        day=date.fromisoformat(path.stem[:10]),  # export names start yyyy-MM-dd
        title=parser.title.strip(),
        body=parser.markdown(),
        assets=parser.assets,
    )


def _resolve(page: Path, src: Path | None) -> Path | None:
    if src is None:
        return None
    resolved = (page.parent / src).resolve()
    return resolved if resolved.is_file() else None


_CSS_RULE = re.compile(r"span\.([\w-]+)\s*\{([^}]*)\}")


def _span_styles(html: str) -> dict[str, tuple[bool, bool]]:
    """span class -> (bold, italic). Each page numbers its classes differently."""
    styles = {}
    for name, rule in _CSS_RULE.findall(html):
        styles[name] = ("font-weight: bold" in rule, "font-style: italic" in rule)
    return styles


class _EntryParser(HTMLParser):
    """Pulls the title, attachments and body out of one Journal page.

    The page is: a header (date), a grid of attachments (div.gridItem with
    an img or video), div.title, then div.bodyText followed by the body's
    <p> paragraphs. Empty paragraphs are blank lines.
    """

    def __init__(self, span_styles: dict[str, tuple[bool, bool]]):
        super().__init__(convert_charrefs=True)
        self.styles = span_styles
        self.assets: list[Asset] = []
        self.title = ""
        self._divs: list[str] = []  # class of each open div
        self._in_body = False
        self._lines: list[str] = []  # one per paragraph; "" = blank line
        self._line: list[str] | None = None
        self._spans: list[tuple[int, str]] = []  # (start index in _line, marker)

    def _inside(self, cls: str) -> bool:
        return any(cls in c.split() for c in self._divs)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "div":
            self._divs.append(cls)
            if "gridItem" in cls.split():
                kind = next((c.removeprefix("assetType_") for c in cls.split() if c.startswith("assetType_")), "")
                self.assets.append(Asset(id=a.get("id") or "", kind=kind, placeholder="fallback_asset" in cls.split()))
            if cls == "bodyText":
                self._in_body = True
            return
        if self._inside("gridItem"):
            if tag == "img" and a.get("src") and self.assets[-1].image is None:
                self.assets[-1].image = Path(a["src"])
            elif tag == "source" and a.get("src"):
                self.assets[-1].video = Path(a["src"])
            return
        if not self._in_body:
            return
        if tag in ("p", "li"):
            self._line = ["- "] if tag == "li" else []
            self._spans = []
        elif tag == "br" and self._line is not None and "".join(self._line).strip(" -"):
            self._line.append("\n")
        elif tag == "span" and self._line is not None:
            bold, italic = self.styles.get(cls, (False, False))
            self._spans.append((len(self._line), ("**" if bold else "") + ("*" if italic else "")))

    def handle_endtag(self, tag):
        if tag == "div":
            if self._divs:
                self._divs.pop()
            return
        if not self._in_body or self._line is None:
            return
        if tag == "span" and self._spans:
            start, marker = self._spans.pop()
            if marker:
                text = "".join(self._line[start:])
                core = text.strip()
                if core:
                    lead, trail = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()) :]
                    text = f"{lead}{marker}{core}{marker[::-1]}{trail}"
                self._line[start:] = [text]
        elif tag in ("p", "li"):
            text = "".join(self._line).rstrip()
            self._lines.append("" if text.strip(" -") == "" else text)
            self._line = None

    def handle_data(self, data):
        if self._inside("title"):
            self.title += data
        elif self._in_body and self._line is not None and not self._inside("gridItem"):
            self._line.append(data.replace("\xa0", " ").replace("\t", " "))

    def markdown(self) -> str:
        text = "\n".join(self._lines)
        text = re.sub(r"\n{3,}", "\n\n", text)  # runs of blank paragraphs -> one blank line
        return text.strip()


# ---------- writing ----------


@dataclass
class Result:
    entry: JournalEntry
    note: str  # note file name
    status: str  # "imported", "would import", "already imported"
    photos: int = 0


def import_export(
    export: Path,
    vault: Path,
    archive: Path,
    *,
    dry_run: bool = False,
    today: date | None = None,
    photos_library: Path | None = None,
) -> list[Result]:
    entries = read_export(export)
    library = PhotosLibrary(photos_library) if photos_library else None
    journal = vault / JOURNAL_FOLDER
    archive_root = archive / ARCHIVE_FOLDER
    backup = archive_root / f"export-{(today or date.today()).isoformat()}"
    if not dry_run:
        backup_export(export, backup)
    results = []
    taken: set[str] = set()  # note names claimed in this run (matters for dry runs)
    for entry in entries:
        existing = find_imported_note(journal, entry)
        if existing is not None:
            results.append(Result(entry, existing.name, "already imported"))
            continue
        name = free_note_name(journal, entry, taken)
        taken.add(name)
        photos = [a for a in entry.assets if a.kind in PHOTO_KINDS]
        if dry_run:
            found = sum(a.preview_source is not None or bool(library and _library_match(library, a)) for a in photos)
            results.append(Result(entry, name, "would import", found))
            continue
        shown = save_previews(journal / ATTACHMENTS_FOLDER, entry.day, photos, library)
        write_sidecar(archive_root / "notes" / f"{Path(name).stem}.json", entry, name, shown, export, backup)
        write_import_note(journal / name, render_import_note(entry, shown))
        results.append(Result(entry, name, "imported", sum(s.preview is not None for s in shown)))
    return results


def backup_export(export: Path, destination: Path) -> None:
    """Copy the whole export into the archive (once per day), then check every file arrived."""
    if destination.exists():
        return
    partial = destination.with_name(destination.name + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    shutil.copytree(export, partial)
    for src in export.rglob("*"):
        if src.is_file():
            copy = partial / src.relative_to(export)
            if not copy.is_file() or copy.stat().st_size != src.stat().st_size:
                raise OSError(f"Backup of the export is incomplete: {copy}")
    partial.rename(destination)


def find_imported_note(journal: Path, entry: JournalEntry) -> Path | None:
    marker = f"apple_journal:{_q(entry.source.name)}"
    if not journal.is_dir():
        return None
    for candidate in sorted(journal.glob(f"{entry.day.isoformat()} *.md")):
        try:
            frontmatter = candidate.read_text(encoding="utf-8").split("\n---", 1)[0]
        except (OSError, UnicodeDecodeError):
            continue
        if marker in frontmatter.splitlines():
            return candidate
    return None


def free_note_name(journal: Path, entry: JournalEntry, taken: set[str]) -> str:
    """ "<date> <Title>.md", or "<date> <Title> 2.md" etc. if two entries share a day and title."""
    base = f"{entry.day.isoformat()} {clean_title(entry.display_title) or UNTITLED}"
    for n in range(1, 1000):
        name = f"{base}.md" if n == 1 else f"{base} {n}.md"
        if name not in taken and not (journal / name).exists():
            return name
    raise OSError(f"No free note name for {base}")


@dataclass(frozen=True)
class Shown:
    """A photo or video as it appears in the note."""

    asset: Asset
    preview: str | None  # file name in attachments/; None if no image was found
    photos_uuid: str | None = None  # set when the preview came from the Photos library


def save_previews(folder: Path, day: date, photos: list[Asset], library: PhotosLibrary | None = None) -> list[Shown]:
    """Make a JPEG preview of each photo or video in attachments/. For export placeholders,
    use the Photos library's thumbnail if the photo can be found there."""
    folder.mkdir(parents=True, exist_ok=True)
    shown = []
    used: set[str] = set()
    with tempfile.TemporaryDirectory() as tmp:
        for i, asset in enumerate(photos):
            source, uuid = asset.preview_source, None
            if source is None and library is not None:
                source, uuid = _library_match(library, asset) or (None, None)
            if source is None:
                shown.append(Shown(asset, None))
                continue
            preview = Path(tmp) / f"{i}.jpg"
            make_preview(source, preview)
            name = save_unique(folder, day.isoformat(), ".jpg", preview.read_bytes(), used)
            used.add(name)
            shown.append(Shown(asset, name, uuid))
    return shown


def _library_match(library: PhotosLibrary, asset: Asset) -> tuple[Path, str] | None:
    seconds = asset.meta.get("date")
    if not asset.placeholder or asset.kind == "video" or not isinstance(seconds, (int, float)):
        return None
    return library.thumbnail(seconds)


class PhotosLibrary:
    """Read-only lookup of photos by date taken in a macOS Photos library.

    Uses Photos' own database (ZASSET: ZDATECREATED is seconds since 2001,
    like Journal's dates) and the thumbnails in resources/derivatives/.
    The database is copied first so the live library is never opened.
    """

    def __init__(self, library: Path):
        self.library = library
        db = library / "database" / "Photos.sqlite"
        with tempfile.TemporaryDirectory() as tmp:
            for suffix in ("", "-wal", "-shm"):  # recent changes live in the -wal file
                if (db.parent / (db.name + suffix)).exists():
                    shutil.copy2(db.parent / (db.name + suffix), Path(tmp) / (db.name + suffix))
            con = sqlite3.connect(Path(tmp) / db.name)
            try:
                rows = con.execute(
                    "SELECT ZDATECREATED, ZUUID FROM ZASSET "
                    "WHERE ZDATECREATED IS NOT NULL AND ZTRASHEDSTATE = 0 AND ZKIND = 0"  # 0 = photo
                ).fetchall()
            finally:
                con.close()
        rows.sort()
        self._dates = [d for d, _ in rows]
        self._uuids = [u for _, u in rows]

    def thumbnail(self, seconds: float) -> tuple[Path, str] | None:
        """(thumbnail file, Photos UUID) of the photo taken nearest `seconds`, within MATCH_SECONDS."""
        lo = bisect.bisect_left(self._dates, seconds - MATCH_SECONDS)
        hi = bisect.bisect_right(self._dates, seconds + MATCH_SECONDS)
        for i in sorted(range(lo, hi), key=lambda i: abs(self._dates[i] - seconds)):
            uuid = self._uuids[i]
            derivatives = self.library / "resources" / "derivatives"
            files = [*derivatives.glob(f"{uuid[0]}/{uuid}_*.jpeg"), *derivatives.glob(f"masters/{uuid[0]}/{uuid}_*.jpeg")]
            if files:
                return max(files, key=lambda f: f.stat().st_size), uuid  # the largest is the sharpest
        return None


VIDEO_SUFFIXES = {".mov", ".mp4", ".m4v"}


def make_preview(source: Path, destination: Path) -> None:
    """JPEG copy, longest side at most PREVIEW_MAX_PIXELS (never enlarged). Uses macOS sips;
    for a video, a frame from Quick Look (qlmanage) first."""
    if source.suffix.lower() in VIDEO_SUFFIXES:
        frame_dir = destination.parent / f"{destination.stem}-frame"
        frame_dir.mkdir(exist_ok=True)
        size = str(PREVIEW_MAX_PIXELS)
        subprocess.run(["qlmanage", "-t", "-s", size, "-o", str(frame_dir), str(source)], check=True, capture_output=True)
        frames = list(frame_dir.glob("*.png"))
        if not frames:
            raise OSError(f"Quick Look made no preview frame for {source.name}")
        source = frames[0]
    sizes = subprocess.run(
        ["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(source)], check=True, capture_output=True, text=True
    ).stdout
    longest = max(int(n) for n in re.findall(r"pixel(?:Width|Height): (\d+)", sizes))
    cmd = ["sips", "-s", "format", "jpeg", "-s", "formatOptions", str(PREVIEW_QUALITY)]
    if longest > PREVIEW_MAX_PIXELS:
        cmd += ["-Z", str(PREVIEW_MAX_PIXELS)]
    subprocess.run([*cmd, str(source), "--out", str(destination)], check=True, capture_output=True)


def write_sidecar(path: Path, entry: JournalEntry, note: str, shown: list[Shown], export: Path, backup: Path) -> None:
    """Everything the note can't hold yet, keyed to the note's name. `files` are relative to `backup`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    previews = {s.asset.id: s.preview for s in shown}
    from_library = {s.asset.id: s.photos_uuid for s in shown if s.photos_uuid}
    data = {
        "note": note,
        "apple_journal_entry": entry.source.name,
        "export_backup": str(backup),
        "date": entry.day.isoformat(),
        "title": entry.title,
        "assets": [
            {
                "id": a.id,
                "kind": a.kind,
                "files": [p.relative_to(export.resolve()).as_posix() for p in (a.image, a.video) if p],
                "placeholder_only": a.placeholder,  # the export had a generic icon, not the original
                "preview": f"{ATTACHMENTS_FOLDER}/{previews[a.id]}" if previews.get(a.id) else None,
                "preview_from_photos_uuid": from_library.get(a.id),  # matched in Photos by date taken
                "metadata": a.meta,
            }
            for a in entry.assets
        ],
    }
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def render_import_note(entry: JournalEntry, shown: list[Shown]) -> str:
    """Same properties, in the same order, as note.render_note; `time` empty, `apple_journal` for `audio`."""
    place, lat, lon = entry.location
    coordinates = f"[{lat}, {lon}]" if lat is not None and lon is not None else "[]"
    lines = [
        "---",
        f"date: {entry.day.isoformat()}",
        "time:",
        f"schema_version: {SCHEMA_VERSION}",
        f"title:{_q(entry.display_title)}",
        "tags: []",
        f"mood:{_q(entry.mood)}",
        f"location:{_q(place)}",
        f"coordinates: {coordinates}",
        "people: []",
        "weather:",
        f"source:{_q(SOURCE)}",
        "raw_preserved: true",
        f"apple_journal:{_q(entry.source.name)}",
        "---",
    ]
    links = [link for s in shown if (link := _shown_link(s))]
    if links:
        lines += [" ".join(links), ""]
    if entry.body:
        lines += [entry.body, ""]
    if entry.transcript:
        lines += ["**Audio transcript**", "", entry.transcript, ""]
    return "\n".join(lines)


def _shown_link(s: Shown) -> str | None:
    """Preview linked to the original; or, if the export had no preview, a 📷/🎬 link to the original."""
    taken = s.asset.taken
    if s.preview and taken:
        return photo_link(NotePhoto(s.preview, taken))
    if s.preview:
        return f"![photo|{PHOTO_WIDTH}](<{ATTACHMENTS_FOLDER}/{s.preview}>)"
    if taken:
        return f"[{'🎬' if s.asset.kind == 'video' else '📷'}]({photo_url(taken)})"
    return None


def write_import_note(path: Path, content: str) -> None:
    with path.open("x", encoding="utf-8") as f:  # "x" fails if the file exists
        f.write(content)
    if path.read_text(encoding="utf-8") != content:
        raise OSError(f"Note did not save correctly: {path.name}")
