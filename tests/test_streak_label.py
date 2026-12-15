from datetime import date, timedelta

import pytest

from journalos.streak import Streak
from journalos.streak_label import label_text, render_snippet, update_streak_label

TODAY = date(2026, 1, 14)
NONE = Streak(0, 5, False)


@pytest.fixture
def vault(tmp_path):
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / "Journal").mkdir()
    return tmp_path


def add_note(vault, day):
    note = vault / "Journal" / f"{day} 09-00 Test.md"
    note.touch()
    return note


def snippet(vault):
    return (vault / ".obsidian" / "snippets" / "journalos-streak.css").read_text(encoding="utf-8")


def test_label_text():
    assert label_text(Streak(5, 10, True), Streak(3, 16, True)) == "🔥 5d · 3w"
    assert label_text(NONE, Streak(3, 16, True)) == "🔥 3w"  # days broken, weeks alive
    assert label_text(NONE, NONE) is None


def test_flame_is_grey_until_todays_entry():
    week = Streak(1, 1, True)
    assert "grayscale(1)" in render_snippet(Streak(2, 2, False), week)
    assert "grayscale" not in render_snippet(Streak(2, 2, True), week)


def test_no_streak_means_no_label(vault):
    assert update_streak_label(vault, TODAY)
    assert "content:" not in snippet(vault)


def test_written_only_when_it_changes(vault):
    note = add_note(vault, TODAY)
    assert update_streak_label(vault, TODAY)
    assert 'content: "🔥 1d · 1w"' in snippet(vault)
    assert not update_streak_label(vault, TODAY)

    assert update_streak_label(vault, TODAY + timedelta(days=1))  # midnight: flame goes grey
    note.unlink()
    assert update_streak_label(vault, TODAY + timedelta(days=1))  # note deleted: label goes
    assert "content:" not in snippet(vault)


def test_vault_without_obsidian_settings_is_left_alone(tmp_path):
    assert not update_streak_label(tmp_path, TODAY)
    assert list(tmp_path.iterdir()) == []
