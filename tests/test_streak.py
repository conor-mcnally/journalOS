from datetime import date, timedelta

import pytest

from journalos.__main__ import main
from journalos.streak import Streak, daily_streak, entry_days, weekly_streak

TODAY = date(2026, 1, 14)  # a Wednesday


def ago(*days: int) -> set[date]:
    return {TODAY - timedelta(days=n) for n in days}


def test_entry_days_come_from_filenames(tmp_path):
    journal = tmp_path / "Journal"
    (journal / "attachments").mkdir(parents=True)
    for name in (
        "2026-01-02 18-08 Recorded.md",
        "2026-01-02 21-30 Same Day.md",
        "2026-01-03 Imported.md",
        "2026-13-45 Not A Date.md",
        "Ideas.md",
        "attachments/2026-01-04 10-00-1.jpg",
    ):
        (journal / name).touch()
    assert entry_days(tmp_path) == {date(2026, 1, 2), date(2026, 1, 3)}


def test_no_journal_folder_means_no_days(tmp_path):
    assert entry_days(tmp_path) == set()


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        (ago(), Streak(0, 0, False)),
        (ago(0), Streak(1, 1, True)),
        (ago(0, 1, 2), Streak(3, 3, True)),
        (ago(1, 2), Streak(2, 2, False)),  # nothing yet today: still alive
        (ago(2, 3), Streak(0, 2, False)),  # missed all of yesterday: over
        (ago(0, 1, 5, 6, 7, 8), Streak(2, 4, True)),  # best was earlier
    ],
)
def test_daily_streak(days, expected):
    assert daily_streak(days, TODAY) == expected


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        (ago(), Streak(0, 0, False)),
        ({date(2026, 1, 12), date(2026, 1, 13)}, Streak(1, 1, True)),  # two entries, one week
        ({date(2026, 1, 11), date(2026, 1, 12)}, Streak(2, 2, True)),  # Sunday, then Monday
        ({date(2025, 12, 29), date(2026, 1, 11)}, Streak(2, 2, False)),  # across new year; none yet this week
        ({date(2026, 1, 4), date(2026, 1, 14)}, Streak(1, 1, True)),  # skipped the week between
        ({date(2025, 12, 28)}, Streak(0, 1, False)),
    ],
)
def test_weekly_streak(days, expected):
    assert weekly_streak(days, TODAY) == expected


def test_streak_command(tmp_path, capsys):
    (tmp_path / "inbox").mkdir()
    journal = tmp_path / "vault" / "Journal"
    journal.mkdir(parents=True)
    today = date.today()
    for n in (0, 1):
        (journal / f"{today - timedelta(days=n)} 09-00 Test.md").touch()
    env = tmp_path / ".env"
    env.write_text(
        f"INBOX_PATH={tmp_path / 'inbox'}\nVAULT_PATH={tmp_path / 'vault'}\n"
        f"ARCHIVE_PATH={tmp_path / 'archive'}\nGROQ_API_KEY=test\n"
    )
    assert main(["--env-file", str(env), "streak"]) == 0
    assert "Daily:  2 days (best 2)" in capsys.readouterr().out
