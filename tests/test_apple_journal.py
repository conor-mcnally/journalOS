"""Apple Journal import, against a tiny synthetic export shaped like the real one."""

import json
import shutil
from datetime import UTC, date, datetime

import pytest

from journalos import apple_journal
from journalos.apple_journal import import_export, parse_entry, read_export
from journalos.note import Entry, render_note

CSS = """<style type="text/css">
p.p2 {margin: 10.0px 0.0px 8.0px 0.0px; font: 14.0px '.AppleSystemUIFont'}
span.s1 {font-family: 'Helvetica'; font-weight: normal; font-style: normal; font-size: 12.00px}
span.s2 {font-family: 'Helvetica'; font-weight: bold; font-style: normal; font-size: 13.09px}
span.s3 {font-family: 'UICTFontTextStyleShortBody'; font-weight: normal; font-style: normal; font-size: 14.00px}
span.s4 {font-family: 'UICTFontTextStyleShortItalicBody'; font-weight: normal; font-style: italic; font-size: 14.00px}
span.s5 {font-family: 'UICTFontTextStyleShortEmphasizedBody'; font-weight: bold; font-style: normal; font-size: 14.00px}
</style>"""


def page(title: str, grid: str, body: str) -> str:
    return f"""<html dir="auto"><head><meta charset="UTF-8"><title></title>{CSS}</head><body>
<p class="p1"><span class="s1"><div class="pageContainer"><div class="pageHeader">Friday, 2 January 2026</div>
<div class="assetGrid">{grid}</div>
<div class="title">{title}</div>
<div class="bodyText"></div>
{body}
<p class="p4"><span class="s1"><br></span></p>
<p class="p1"><span class="s1"></div></span></p></body></html>"""


PHOTO = '<div id="{id}" class="gridItem assetType_{kind} "><img src="../Resources/{id}.{ext}" class="asset_image"></div>'
MAP = (
    '<div id="MAP1" class="gridItem assetType_multiPinMap"><img src="../Resources/MAP1.png" class="asset_image">'
    '<div class="gridItemOverlayFooter">Test Town</div></div>'
)
MOOD = '<div id="MOOD1" class="gridItem assetType_stateOfMind  fallback_asset"><div class="gridItemOverlayHeader">Calm</div></div>'
SONG = '<div id="SONG1" class="gridItem assetType_thirdPartyMedia"><div class="mediaTitle">Synthetic Song</div></div>'

BODY = """<p class="p2"><span class="s3">First line with <span class="s5">bold </span>and <span class="s4">italic</span> words.</span><span class="s3"><span class="Apple-converted-space">\xa0</span></span></p>
<p class="p3"><span class="s3"><br></span></p>
<p class="p3"><span class="s3"><br></span></p>
<p class="p2"><span class="s3">Second paragraph.</span></p>
<ul class="ul1"><li class="li2"><span class="s3">one</span></li><li class="li2"><span class="s3">two</span></li></ul>"""

PHOTO_TAKEN = 789_000_000.0  # seconds since 2001-01-01 UTC
PHOTO_TAKEN_AT = datetime(2026, 1, 1, 22, 40, tzinfo=UTC)


def make_export(root, entries: dict[str, str], resources: dict[str, object]):
    (root / "Entries").mkdir(parents=True)
    (root / "Resources").mkdir()
    (root / "index.html").write_text("<html></html>")
    for name, html in entries.items():
        (root / "Entries" / name).write_text(html, encoding="utf-8")
    for name, content in resources.items():
        path = root / "Resources" / name
        if isinstance(content, dict):
            path.write_text(json.dumps(content))
        else:
            path.write_bytes(content)
    return root


@pytest.fixture
def export(tmp_path):
    grid = PHOTO.format(id="P1", kind="photo", ext="heic") + PHOTO.format(id="V1", kind="video", ext="jpeg")
    return make_export(
        tmp_path / "AppleJournalEntries",
        {
            "2026-01-02_Synthetic_Day.html": page("Synthetic Day", grid + MAP + MOOD + SONG, BODY),
            "2026-01-03.html": page("", "", '<p class="p2"><span class="s3">So um the untitled entry text here</span></p>'),
        },
        {
            "P1.heic": b"fake heic bytes",
            "P1.json": {"date": PHOTO_TAKEN, "placeName": "Photo Place"},
            "V1.jpeg": b"fake video frame",
            "V1.json": {"date": PHOTO_TAKEN + 60},
            "MAP1.png": b"fake map",
            "MAP1.json": {"visits": [{"city": "Test Town", "latitude": 10.5, "longitude": -20.25, "placeName": "Test Cafe"}]},
            "MOOD1.json": {"labels": "Calm, Content", "associations": "Travel"},
            "SONG1.json": {"song": "Synthetic Song", "albumName": "Synthetic Album"},
        },
    )


@pytest.fixture(autouse=True)
def fake_previews(monkeypatch):
    """Tests don't run sips; a 'preview' is the original bytes with a marker."""
    monkeypatch.setattr(apple_journal, "make_preview", lambda src, dst: dst.write_bytes(b"preview:" + src.read_bytes()))


@pytest.fixture
def vault(tmp_path):
    (tmp_path / "vault").mkdir()
    return tmp_path / "vault"


def run(export, vault, tmp_path, **kw):
    return import_export(export, vault, tmp_path / "archive", today=date(2026, 12, 14), **kw)


# ---------- parsing ----------


def test_parses_title_date_and_formatted_body(export):
    e = parse_entry(export / "Entries" / "2026-01-02_Synthetic_Day.html")
    assert e.day == date(2026, 1, 2)
    assert e.title == "Synthetic Day"
    assert e.body == "First line with **bold** and *italic* words.\n\nSecond paragraph.\n- one\n- two"


def test_parses_attachments_with_their_metadata(export):
    e = parse_entry(export / "Entries" / "2026-01-02_Synthetic_Day.html")
    assert [a.kind for a in e.assets] == ["photo", "video", "multiPinMap", "stateOfMind", "thirdPartyMedia"]
    assert e.assets[0].image.name == "P1.heic"
    assert e.assets[0].taken == PHOTO_TAKEN_AT
    assert e.assets[4].meta == {"song": "Synthetic Song", "albumName": "Synthetic Album"}
    assert e.mood == "calm, content"
    assert e.location == ("Test Town", 10.5, -20.25)  # map visit beats the photo's place name


def test_location_falls_back_to_a_photo_place_name(tmp_path):
    root = make_export(
        tmp_path / "x",
        {"2026-01-02_A.html": page("A", PHOTO.format(id="P1", kind="photo", ext="jpg"), "")},
        {"P1.jpg": b"x", "P1.json": {"date": 1.0, "placeName": "Photo Place"}},
    )
    assert read_export(root)[0].location == ("Photo Place", None, None)


def test_untitled_entry_takes_its_first_words(export):
    e = parse_entry(export / "Entries" / "2026-01-03.html")
    assert e.title == ""
    assert e.display_title == "The Untitled Entry Text Here"


def test_empty_untitled_entry_is_called_untitled(tmp_path):
    root = make_export(tmp_path / "x", {"2026-01-02.html": page("", "", "")}, {})
    assert read_export(root)[0].display_title == "Untitled"


def test_not_an_export(tmp_path):
    with pytest.raises(FileNotFoundError, match="Apple Journal export"):
        read_export(tmp_path)


# ---------- importing ----------


def test_import_writes_note_previews_and_sidecar(export, vault, tmp_path):
    results = run(export, vault, tmp_path)
    assert [(r.note, r.status) for r in results] == [
        ("2026-01-02 Synthetic Day.md", "imported"),
        ("2026-01-03 The Untitled Entry Text Here.md", "imported"),
    ]
    note = (vault / "Journal" / "2026-01-02 Synthetic Day.md").read_text()
    assert note.startswith(
        "---\ndate: 2026-01-02\ntime:\nschema_version: 1\ntitle: \"Synthetic Day\"\ntags: []\n"
        'mood: "calm, content"\nlocation: "Test Town"\ncoordinates: [10.5, -20.25]\npeople: []\nweather:\n'
        'source: "apple-journal"\nraw_preserved: true\napple_journal: "2026-01-02_Synthetic_Day.html"\n---\n'
    )
    assert "(<attachments/2026-01-02-1.jpg>)](shortcuts://run-shortcut?name=Journal%20Photo" in note
    assert "(<attachments/2026-01-02-2.jpg>)" in note  # the video's preview frame
    assert note.endswith("First line with **bold** and *italic* words.\n\nSecond paragraph.\n- one\n- two\n")
    assert (vault / "Journal" / "attachments" / "2026-01-02-1.jpg").read_bytes() == b"preview:fake heic bytes"

    sidecar = json.loads((tmp_path / "archive/apple-journal/notes/2026-01-02 Synthetic Day.json").read_text())
    assert sidecar["apple_journal_entry"] == "2026-01-02_Synthetic_Day.html"
    assert [a["kind"] for a in sidecar["assets"]] == ["photo", "video", "multiPinMap", "stateOfMind", "thirdPartyMedia"]
    assert sidecar["assets"][0]["preview"] == "attachments/2026-01-02-1.jpg"
    assert sidecar["assets"][0]["files"] == ["Resources/P1.heic"]
    assert sidecar["assets"][2]["metadata"]["visits"][0]["placeName"] == "Test Cafe"
    assert sidecar["assets"][4]["metadata"]["albumName"] == "Synthetic Album"


def test_import_keeps_a_full_copy_of_the_export(export, vault, tmp_path):
    run(export, vault, tmp_path)
    backup = tmp_path / "archive/apple-journal/export-2026-12-14"
    original = sorted(p.relative_to(export) for p in export.rglob("*"))
    assert sorted(p.relative_to(backup) for p in backup.rglob("*")) == original
    assert (backup / "Resources" / "SONG1.json").read_text() == (export / "Resources" / "SONG1.json").read_text()


def test_backup_folder_is_not_touched_by_audio_retention(export, vault, tmp_path):
    from journalos.archive import prune_archive

    run(export, vault, tmp_path)
    (tmp_path / "archive/apple-journal/export-2026-12-14/clip.m4a").write_bytes(b"x")
    assert prune_archive(tmp_path / "archive", 1, date(2030, 1, 1)) == []
    assert (tmp_path / "archive/apple-journal/export-2026-12-14/clip.m4a").exists()


def test_properties_match_pipeline_notes(export, vault, tmp_path):
    """Imported notes have the same properties in the same order (apple_journal in place of audio)."""
    run(export, vault, tmp_path)
    imported = (vault / "Journal" / "2026-01-02 Synthetic Day.md").read_text()
    pipeline = render_note(Entry(datetime(2026, 1, 2, tzinfo=UTC), "T", "x", "a.m4a", "s"))

    def keys(note):
        return [line.split(":")[0] for line in note.split("---")[1].strip().splitlines()]

    assert keys(imported) == [k if k != "audio" else "apple_journal" for k in keys(pipeline)]


def test_rerun_skips_imported_entries_and_changes_nothing(export, vault, tmp_path):
    run(export, vault, tmp_path)
    before = {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()}
    results = run(export, vault, tmp_path)
    assert {r.status for r in results} == {"already imported"}
    assert {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()} == before


def test_dry_run_writes_nothing(export, vault, tmp_path):
    results = run(export, vault, tmp_path, dry_run=True)
    assert [r.status for r in results] == ["would import", "would import"]
    assert results[0].photos == 2
    assert list(vault.iterdir()) == []
    assert not (tmp_path / "archive").exists()


def test_never_overwrites_an_existing_note(export, vault, tmp_path):
    (vault / "Journal").mkdir()
    (vault / "Journal" / "2026-01-02 Synthetic Day.md").write_text("someone else's note")
    results = run(export, vault, tmp_path)
    assert results[0].note == "2026-01-02 Synthetic Day 2.md"
    assert (vault / "Journal" / "2026-01-02 Synthetic Day.md").read_text() == "someone else's note"


def test_two_entries_same_day_and_title_get_separate_notes(tmp_path, vault):
    one = page("Same", "", '<p class="p2"><span class="s3">first</span></p>')
    two = page("Same", "", '<p class="p2"><span class="s3">second</span></p>')
    root = make_export(tmp_path / "x", {"2026-01-02_Same.html": one, "2026-01-02_Same_1.html": two}, {})
    names = [r.note for r in run(root, vault, tmp_path)]
    assert names == ["2026-01-02 Same.md", "2026-01-02 Same 2.md"]
    assert [r.status for r in run(root, vault, tmp_path)] == ["already imported", "already imported"]


def test_audio_transcript_is_kept_in_the_note(tmp_path, vault):
    grid = '<div id="A1" class="gridItem assetType_audio  fallback_asset"><img src="../Resources/A1.png"></div>'
    root = make_export(
        tmp_path / "x",
        {"2026-01-02_Talk.html": page("Talk", grid, "")},
        {"A1.png": b"waveform", "A1.json": {"recordingDate": 1.0, "transcript": "Synthetic spoken words."}},
    )
    run(root, vault, tmp_path)
    assert (vault / "Journal" / "2026-01-02 Talk.md").read_text().endswith("**Audio transcript**\n\nSynthetic spoken words.\n")


@pytest.mark.skipif(shutil.which("sips") is None, reason="macOS only")
def test_real_preview_is_a_small_jpeg(tmp_path, monkeypatch):
    monkeypatch.undo()  # use the real sips
    big = tmp_path / "big.png"
    # A 2000x10 PNG: uncompressed rows, built by hand so no image library is needed.
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = b"".join(b"\x00" + b"\x80\x80\x80" * 2000 for _ in range(10))
    big.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 2000, 10, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )
    out = tmp_path / "out.jpg"
    apple_journal.make_preview(big, out)
    assert out.read_bytes()[:3] == b"\xff\xd8\xff"  # JPEG
    import subprocess

    width = subprocess.run(["sips", "-g", "pixelWidth", str(out)], capture_output=True, text=True, check=True).stdout
    assert f"pixelWidth: {apple_journal.PREVIEW_MAX_PIXELS}" in width


def test_export_placeholders_become_links_to_the_original(tmp_path, vault):
    """Journal sometimes exports a generic icon instead of the photo; link to the original instead."""
    grid = (
        '<div id="P9" class="gridItem assetType_livePhoto  fallback_asset"><img src="../Resources/livephoto.heic"></div>'
        '<div id="V9" class="gridItem assetType_video  fallback_asset"><img src="../Resources/video.heic"></div>'
    )
    root = make_export(
        tmp_path / "x",
        {"2026-01-02_Lost.html": page("Lost", grid, "")},
        {"livephoto.heic": b"icon", "video.heic": b"icon", "P9.json": {"date": PHOTO_TAKEN}, "V9.json": {"date": PHOTO_TAKEN}},
    )
    [result] = run(root, vault, tmp_path)
    assert result.photos == 0
    assert not list((vault / "Journal" / "attachments").iterdir())
    note = (vault / "Journal" / "2026-01-02 Lost.md").read_text()
    assert "[📷](shortcuts://run-shortcut?name=Journal%20Photo&input=text&text=2026-01-01%2022%3A40%3A00%20%2B00%3A00)" in note
    assert "[🎬](shortcuts://" in note
    sidecar = json.loads((tmp_path / "archive/apple-journal/notes/2026-01-02 Lost.json").read_text())
    assert [(a["placeholder_only"], a["preview"]) for a in sidecar["assets"]] == [(True, None), (True, None)]


def test_video_without_a_frame_gets_a_preview_from_the_movie(tmp_path, vault):
    grid = '<div id="M1" class="gridItem assetType_video "><video class="asset_video"><source src="../Resources/M1.mov"></video></div>'
    root = make_export(tmp_path / "x", {"2026-01-02_Clip.html": page("Clip", grid, "")}, {"M1.mov": b"movie", "M1.json": {"date": 1.0}})
    [result] = run(root, vault, tmp_path)
    assert result.photos == 1
    assert (vault / "Journal" / "attachments" / "2026-01-02-1.jpg").read_bytes() == b"preview:movie"


def fake_photos_library(root, photos: list[tuple[float, str, int, int]]):
    """A Photos library with just what the importer reads: (date, uuid, kind, trashed) rows + thumbnails."""
    import sqlite3

    (root / "database").mkdir(parents=True)
    con = sqlite3.connect(root / "database" / "Photos.sqlite")
    con.execute("CREATE TABLE ZASSET (ZDATECREATED REAL, ZUUID TEXT, ZKIND INTEGER, ZTRASHEDSTATE INTEGER)")
    con.executemany("INSERT INTO ZASSET VALUES (?, ?, ?, ?)", photos)
    con.commit()
    con.close()
    for _, uuid, _, _ in photos:
        folder = root / "resources" / "derivatives" / "masters" / uuid[0]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{uuid}_4_5005_c.jpeg").write_bytes(f"small {uuid}".encode())
    return root


PLACEHOLDER_GRID = (
    '<div id="P9" class="gridItem assetType_photo  fallback_asset"><img src="../Resources/photo.heic"></div>'
    '<div id="V9" class="gridItem assetType_video  fallback_asset"><img src="../Resources/video.heic"></div>'
)


@pytest.fixture
def placeholder_export(tmp_path):
    return make_export(
        tmp_path / "x",
        {"2026-01-02_Lost.html": page("Lost", PLACEHOLDER_GRID, "")},
        {"photo.heic": b"icon", "video.heic": b"icon", "P9.json": {"date": PHOTO_TAKEN}, "V9.json": {"date": PHOTO_TAKEN}},
    )


def test_placeholder_photo_gets_its_preview_from_the_photos_library(placeholder_export, vault, tmp_path):
    library = fake_photos_library(
        tmp_path / "lib",
        [
            (PHOTO_TAKEN + 0.4, "AAAA-near", 0, 0),
            (PHOTO_TAKEN - 0.8, "BBBB-further", 0, 0),
            (PHOTO_TAKEN + 0.1, "CCCC-trashed", 0, 1),
            (PHOTO_TAKEN, "DDDD-video", 1, 0),
        ],
    )
    big = library / "resources" / "derivatives" / "A" / "AAAA-near_1_105_c.jpeg"
    big.parent.mkdir(parents=True)
    big.write_bytes(b"larger thumbnail of AAAA")
    [result] = import_export(placeholder_export, vault, tmp_path / "archive", photos_library=library)
    assert result.photos == 1  # the photo; the video stays a link
    assert (vault / "Journal/attachments/2026-01-02-1.jpg").read_bytes() == b"preview:larger thumbnail of AAAA"
    note = (vault / "Journal" / "2026-01-02 Lost.md").read_text()
    assert "[![photo|110](<attachments/2026-01-02-1.jpg>)](shortcuts://" in note
    assert "[🎬](shortcuts://" in note
    sidecar = json.loads((tmp_path / "archive/apple-journal/notes/2026-01-02 Lost.json").read_text())
    assert [a["preview_from_photos_uuid"] for a in sidecar["assets"]] == ["AAAA-near", None]


def test_placeholder_not_in_the_library_stays_a_link(placeholder_export, vault, tmp_path):
    library = fake_photos_library(tmp_path / "lib", [(PHOTO_TAKEN + 5, "EEEE-too-far", 0, 0)])
    [result] = import_export(placeholder_export, vault, tmp_path / "archive", photos_library=library)
    assert result.photos == 0
    assert "[📷](shortcuts://" in (vault / "Journal" / "2026-01-02 Lost.md").read_text()


def test_dry_run_counts_photos_found_in_the_library(placeholder_export, vault, tmp_path):
    library = fake_photos_library(tmp_path / "lib", [(PHOTO_TAKEN, "AAAA", 0, 0)])
    [result] = import_export(placeholder_export, vault, tmp_path / "archive", dry_run=True, photos_library=library)
    assert result.photos == 1
    assert list(vault.iterdir()) == []
