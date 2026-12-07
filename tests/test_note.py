from datetime import datetime, timedelta, timezone

import pytest

from journalos.note import (
    Entry,
    NoteExistsError,
    NotePhoto,
    find_note_for_recording,
    note_filename,
    photo_link,
    render_note,
    write_note,
)

FIVE_HOURS_BEHIND = timezone(timedelta(hours=-5))


def entry(**overrides) -> Entry:
    values = dict(
        recorded_at=datetime(2026, 1, 2, 18, 8, 30, tzinfo=timezone.utc),
        title="Test Title",
        transcript="Synthetic transcript text.",
        audio_name="2026-01-02T18-08-30.m4a",
        source="groq-whisper-test",
        lat=10.5,
        lon=-20.25,
        place="Test Town",
        weather="Rain, 9°C",
        mood="calm",
    )
    return Entry(**{**values, **overrides})


def test_filename_matches_shortcut_format():
    assert note_filename(entry()) == "2026-01-02 18-08 Test Title.md"


def test_filename_uses_the_recordings_own_timezone():
    e = entry(recorded_at=datetime(2026, 1, 2, 23, 18, tzinfo=FIVE_HOURS_BEHIND))
    assert note_filename(e).startswith("2026-01-02 23-18 ")


def test_render_full_note():
    assert render_note(entry()) == (
        "---\n"
        "date: 2026-01-02\n"
        'time: "18:08"\n'
        "schema_version: 1\n"
        'title: "Test Title"\n'
        "tags: []\n"
        'mood: "calm"\n'
        'location: "Test Town"\n'
        "coordinates: [10.5, -20.25]\n"
        "people: []\n"
        'weather: "Rain, 9°C"\n'
        'source: "groq-whisper-test"\n'
        "raw_preserved: true\n"
        'audio: "2026-01-02T18-08-30.m4a"\n'
        "---\n"
        "Synthetic transcript text.\n"
    )


def test_render_without_location_or_weather():
    note = render_note(entry(lat=None, lon=None, place=None, weather=None, mood=None))
    assert "\nmood:\n" in note
    assert "\nlocation:\n" in note
    assert "\ncoordinates: []\n" in note
    assert "\nweather:\n" in note


def test_text_values_are_quoted_and_escaped():
    note = render_note(entry(title="No", place='The "Crown" Bar'))
    assert 'title: "No"\n' in note
    assert 'location: "The \\"Crown\\" Bar"\n' in note


def test_write_creates_note_in_journal_folder(tmp_path):
    path = write_note(tmp_path, entry())
    assert path == tmp_path / "Journal" / "2026-01-02 18-08 Test Title.md"
    assert path.read_text(encoding="utf-8") == render_note(entry())


def test_never_overwrites_a_different_note(tmp_path):
    journal = tmp_path / "Journal"
    journal.mkdir()
    existing = journal / "2026-01-02 18-08 Test Title.md"
    existing.write_text("my own note", encoding="utf-8")
    with pytest.raises(NoteExistsError):
        write_note(tmp_path, entry())
    assert existing.read_text(encoding="utf-8") == "my own note"


def test_same_recording_is_not_written_twice_even_with_a_new_title(tmp_path):
    first = write_note(tmp_path, entry(title="First Title"))
    second = write_note(tmp_path, entry(title="Different Title"))
    assert second == first
    assert len(list((tmp_path / "Journal").iterdir())) == 1


def test_find_ignores_other_recordings_in_the_same_minute(tmp_path):
    write_note(tmp_path, entry(audio_name="other.m4a", title="Other"))
    e = entry()
    assert find_note_for_recording(tmp_path, e.recorded_at, e.audio_name) is None


def test_find_ignores_audio_mentioned_only_in_the_body(tmp_path):
    journal = tmp_path / "Journal"
    journal.mkdir()
    (journal / "2026-01-02 18-08 Hand Written.md").write_text(
        '---\ntitle: "x"\n---\naudio: "2026-01-02T18-08-30.m4a"\n', encoding="utf-8"
    )
    e = entry()
    assert find_note_for_recording(tmp_path, e.recorded_at, e.audio_name) is None


# --- photos -----------------------------------------------------------------


def test_photos_go_above_the_transcript():
    taken = datetime(2026, 1, 1, 15, 45, 47, tzinfo=timezone.utc)
    note = render_note(entry(photos=(
        NotePhoto("2026-01-02 18-08-1.jpg", taken),
        NotePhoto("2026-01-02 18-08-2.jpg", taken + timedelta(minutes=1)),
    )))
    body = note.split("---\n", 2)[2]
    assert body == (
        "[![photo|110](<attachments/2026-01-02 18-08-1.jpg>)]"
        "(shortcuts://run-shortcut?name=Journal%20Photo&input=text&text=2026-01-01%2015%3A45%3A47%20%2B00%3A00) "
        "[![photo|110](<attachments/2026-01-02 18-08-2.jpg>)]"
        "(shortcuts://run-shortcut?name=Journal%20Photo&input=text&text=2026-01-01%2015%3A46%3A47%20%2B00%3A00)\n"
        "\n"
        "Synthetic transcript text.\n"
    )


def test_photo_link_keeps_the_photos_own_offset_and_drops_fractions():
    taken = datetime(2026, 1, 1, 10, 45, 47, 999_999, tzinfo=FIVE_HOURS_BEHIND)
    link = photo_link(NotePhoto("x-1.jpg", taken))
    assert link.endswith("&text=2026-01-01%2010%3A45%3A47%20-05%3A00)")


def test_no_photos_means_no_photo_line():
    assert "shortcuts://" not in render_note(entry())
