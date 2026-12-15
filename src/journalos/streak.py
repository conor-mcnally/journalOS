"""Daily and weekly journalling streaks, worked out from the notes in the vault.

Design notes:
- Only filenames are read ("<yyyy-MM-dd> ..."), never what's in a note. That
  covers recorded and imported entries alike, and works even when iCloud has
  evicted the notes from the Mac.
- Nothing is stored: streaks are recounted each time, so they can't go stale.
- A day counts if it has at least one entry; so does a week (Monday to Sunday).
- Today and this week aren't over yet, so having no entry in them doesn't
  break a streak. It ends once a full day or week has passed without one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from journalos.note import JOURNAL_FOLDER

DAY = timedelta(days=1)
WEEK = timedelta(weeks=1)


@dataclass(frozen=True)
class Streak:
    current: int
    best: int
    includes_now: bool  # is there an entry today / this week already?


def entry_days(vault: Path) -> set[date]:
    """Every day that has at least one journal note."""
    days = set()
    for note in (vault / JOURNAL_FOLDER).glob("????-??-?? *.md"):
        try:
            days.add(date.fromisoformat(note.name[:10]))
        except ValueError:  # not a real date, so not a journal entry
            continue
    return days


def daily_streak(days: set[date], today: date) -> Streak:
    return _streak(days, today, DAY)


def weekly_streak(days: set[date], today: date) -> Streak:
    return _streak({_monday(d) for d in days}, _monday(today), WEEK)


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _streak(periods: set[date], now: date, step: timedelta) -> Streak:
    """`periods` are the days (or the Mondays of weeks) with an entry, `step` apart."""

    def run_ending(period: date) -> int:
        length = 0
        while period in periods:
            length += 1
            period -= step
        return length

    includes_now = now in periods
    return Streak(
        current=run_ending(now if includes_now else now - step),
        best=max((run_ending(p) for p in periods if p + step not in periods), default=0),
        includes_now=includes_now,
    )
