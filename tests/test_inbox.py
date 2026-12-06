import json
import os
from datetime import timedelta, timezone

import pytest

from journalos import inbox as inbox_module
from journalos.inbox import Item, ReadinessTracker, SidecarError, load_sidecar, scan

STEM = "2026-01-02T03-04-05"


def make_pair(inbox, stem=STEM, audio=b"fake audio", sidecar=None):
    (inbox / f"{stem}.m4a").write_bytes(audio)
    sidecar = sidecar if sidecar is not None else {"timestamp": "2026-01-02T03:04:05+00:00"}
    (inbox / f"{stem}.json").write_text(json.dumps(sidecar))


# --- scan -------------------------------------------------------------------


def test_scan_pairs_audio_and_sidecar(tmp_path):
    make_pair(tmp_path)
    [item] = scan(tmp_path)
    assert item.stem == STEM
    assert item.audio == tmp_path / f"{STEM}.m4a"
    assert item.sidecar == tmp_path / f"{STEM}.json"
    assert item.complete


def test_scan_reports_half_pairs_as_incomplete(tmp_path):
    (tmp_path / "a.m4a").write_bytes(b"x")
    (tmp_path / "b.json").write_text("{}")
    a, b = scan(tmp_path)
    assert (a.stem, a.sidecar, a.complete) == ("a", None, False)
    assert (b.stem, b.audio, b.complete) == ("b", None, False)


def test_scan_marks_icloud_placeholders_as_syncing(tmp_path):
    (tmp_path / f".{STEM}.m4a.icloud").write_bytes(b"")
    (tmp_path / f"{STEM}.json").write_text("{}")
    [item] = scan(tmp_path)
    assert item.syncing and item.audio is None and not item.complete


def test_scan_marks_dataless_files_as_syncing(tmp_path, monkeypatch):
    # Real dataless files can't be made in a test (only iCloud sets the flag), so fake the check.
    make_pair(tmp_path)
    audio = tmp_path / f"{STEM}.m4a"
    monkeypatch.setattr(inbox_module, "_is_dataless", lambda path: path == audio)
    [item] = scan(tmp_path)
    assert item.syncing and not item.complete
    assert item.audio == audio and item.dataless == (audio,)


def test_dataless_files_never_become_ready(tmp_path, monkeypatch):
    make_pair(tmp_path)
    monkeypatch.setattr(inbox_module, "_is_dataless", lambda path: True)
    tracker = ReadinessTracker()
    assert tracker.ready(scan(tmp_path)) == []
    assert tracker.ready(scan(tmp_path)) == []


def test_ordinary_files_are_not_dataless(tmp_path):
    make_pair(tmp_path)
    [item] = scan(tmp_path)
    assert item.dataless == () and not item.syncing


def test_scan_ignores_hidden_unrelated_files_and_folders(tmp_path):
    (tmp_path / ".DS_Store").write_bytes(b"")
    (tmp_path / "notes.txt").write_text("hi")
    (tmp_path / "failed").mkdir()
    (tmp_path / ".other.pdf.icloud").write_bytes(b"")
    assert scan(tmp_path) == []


def test_scan_suffix_is_case_insensitive(tmp_path):
    (tmp_path / "a.M4A").write_bytes(b"x")
    (tmp_path / "a.JSON").write_text("{}")
    assert scan(tmp_path)[0].complete


# --- ReadinessTracker ---------------------------------------------------------


def test_ready_only_after_two_identical_scans(tmp_path):
    make_pair(tmp_path)
    tracker = ReadinessTracker()
    assert tracker.ready(scan(tmp_path)) == []
    assert [i.stem for i in tracker.ready(scan(tmp_path))] == [STEM]


def test_growing_audio_is_not_ready(tmp_path):
    make_pair(tmp_path)
    tracker = ReadinessTracker()
    tracker.ready(scan(tmp_path))
    with open(tmp_path / f"{STEM}.m4a", "ab") as f:
        f.write(b" more")
    assert tracker.ready(scan(tmp_path)) == []
    assert len(tracker.ready(scan(tmp_path))) == 1


def test_modified_sidecar_resets_readiness(tmp_path):
    make_pair(tmp_path)
    tracker = ReadinessTracker()
    tracker.ready(scan(tmp_path))
    sidecar = tmp_path / f"{STEM}.json"
    st = sidecar.stat()
    os.utime(sidecar, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    assert tracker.ready(scan(tmp_path)) == []


def test_empty_audio_never_ready(tmp_path):
    make_pair(tmp_path, audio=b"")
    tracker = ReadinessTracker()
    tracker.ready(scan(tmp_path))
    assert tracker.ready(scan(tmp_path)) == []


def test_incomplete_items_never_ready(tmp_path):
    (tmp_path / f"{STEM}.m4a").write_bytes(b"x")
    tracker = ReadinessTracker()
    tracker.ready(scan(tmp_path))
    assert tracker.ready(scan(tmp_path)) == []


def test_vanished_files_are_skipped(tmp_path):
    item = Item(stem="gone", audio=tmp_path / "gone.m4a", sidecar=tmp_path / "gone.json")
    assert ReadinessTracker().ready([item]) == []


def test_item_must_be_seen_on_the_previous_scan(tmp_path):
    make_pair(tmp_path)
    tracker = ReadinessTracker()
    tracker.ready(scan(tmp_path))
    tracker.ready([])  # item absent from one scan (e.g. iCloud hiccup)
    assert tracker.ready(scan(tmp_path)) == []


# --- load_sidecar ----------------------------------------------------------------


def write(tmp_path, data):
    p = tmp_path / "s.json"
    p.write_text(data if isinstance(data, str) else json.dumps(data))
    return p


def test_sidecar_with_location(tmp_path):
    s = load_sidecar(write(tmp_path, {"timestamp": "2026-01-02T03:04:05+01:00", "lat": 10.5, "lon": "-20.25"}))
    assert s.recorded_at.utcoffset() == timedelta(hours=1)
    assert (s.lat, s.lon) == (10.5, -20.25)


@pytest.mark.parametrize("loc", [{}, {"lat": None, "lon": None}, {"lat": "", "lon": ""}])
def test_sidecar_without_location(tmp_path, loc):
    s = load_sidecar(write(tmp_path, {"timestamp": "2026-01-02T03:04:05Z", **loc}))
    assert s.recorded_at.tzinfo == timezone.utc
    assert s.lat is None and s.lon is None


def test_naive_timestamp_gets_local_timezone(tmp_path):
    s = load_sidecar(write(tmp_path, {"timestamp": "2026-01-02T03:04:05"}))
    assert s.recorded_at.tzinfo is not None
    assert (s.recorded_at.hour, s.recorded_at.minute) == (3, 4)


@pytest.mark.parametrize(
    "content, message",
    [
        ("not json", "cannot read JSON"),
        ("[]", "JSON object"),
        ({}, "missing 'timestamp'"),
        ({"timestamp": "yesterday"}, "not ISO 8601"),
        ({"timestamp": "2026-01-02T03:04:05Z", "lat": 1.0}, "only one of"),
        ({"timestamp": "2026-01-02T03:04:05Z", "lat": 91, "lon": 0}, "out of range"),
        ({"timestamp": "2026-01-02T03:04:05Z", "lat": 0, "lon": "west"}, "must be a number"),
        ({"timestamp": "2026-01-02T03:04:05Z", "lat": True, "lon": 0}, "must be a number"),
    ],
)
def test_bad_sidecars_raise(tmp_path, content, message):
    with pytest.raises(SidecarError, match=message):
        load_sidecar(write(tmp_path, content))


def test_sidecar_place_weather_and_mood(tmp_path):
    s = load_sidecar(write(tmp_path, {"timestamp": "2026-01-02T03:04:05Z", "place": " Test\nTown ", "weather": "Rain, 9°C", "mood": "calm"}))
    assert (s.place, s.weather, s.mood) == ("Test Town", "Rain, 9°C", "calm")


@pytest.mark.parametrize("value", [None, "", "   "])
def test_sidecar_place_and_weather_optional(tmp_path, value):
    s = load_sidecar(write(tmp_path, {"timestamp": "2026-01-02T03:04:05Z", "place": value, "weather": value, "mood": value}))
    assert s.place is None and s.weather is None and s.mood is None


def test_sidecar_place_must_be_text(tmp_path):
    with pytest.raises(SidecarError, match="'place' must be text"):
        load_sidecar(write(tmp_path, {"timestamp": "2026-01-02T03:04:05Z", "place": 5}))
