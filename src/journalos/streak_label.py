"""Show the streak beside the Journal folder in Obsidian's file list, e.g. "🔥 5d · 3w".

Design notes:
- It's a CSS snippet (.obsidian/snippets/journalos-streak.css), so it needs no
  plugin and no note is touched. It does nothing until it's switched on in
  Obsidian under Settings > Appearance > CSS snippets.
- The flame is grey until there's an entry today. With no streak at all there
  is no label, so it never nags.
- Checked on every scan but only written when the label changes, so deleted
  notes, imports and midnight are all picked up without extra iCloud syncing.
- The file is edited in place, never deleted and recreated: doing that in
  iCloud can bring old versions back as conflict copies.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from journalos.note import JOURNAL_FOLDER
from journalos.streak import Streak, daily_streak, entry_days, weekly_streak

OBSIDIAN_FOLDER = ".obsidian"
SNIPPET_NAME = "journalos-streak.css"
HEADER = "/* Written by journalOS; changes here are overwritten. Switch it off in Settings > Appearance. */\n"


def label_text(daily: Streak, weekly: Streak) -> str | None:
    """e.g. "🔥 5d · 3w", or None when there's no streak to show."""
    counts = [f"{streak.current}{unit}" for streak, unit in ((daily, "d"), (weekly, "w")) if streak.current]
    return "🔥 " + " · ".join(counts) if counts else None


def render_snippet(daily: Streak, weekly: Streak) -> str:
    text = label_text(daily, weekly)
    if text is None:
        return HEADER + "/* No streak at the moment, so there is no label. */\n"
    flame = "none" if daily.includes_now else "grayscale(1)"
    return HEADER + (
        f'.nav-folder-title[data-path="{JOURNAL_FOLDER}"]::after {{\n'
        f'  content: "{text}";\n'
        f"  filter: {flame};\n"
        "  margin-left: auto;\n"
        "  padding-left: 8px;\n"
        "  flex-shrink: 0;\n"
        "  white-space: nowrap;\n"
        "  font-size: var(--font-ui-smaller);\n"
        "  color: var(--text-faint);\n"
        "}\n"
    )


def update_streak_label(vault: Path, today: date) -> bool:
    """Bring the snippet up to date. Returns True if it had to be written."""
    settings = vault / OBSIDIAN_FOLDER
    if not settings.is_dir():  # not opened in Obsidian yet
        return False
    days = entry_days(vault)
    content = render_snippet(daily_streak(days, today), weekly_streak(days, today))
    path = settings / "snippets" / SNIPPET_NAME
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    path.parent.mkdir(exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True
