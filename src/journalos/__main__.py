"""Command line entry point.

    uv run journalos check   validate .env and folders
    uv run journalos once    process whatever is in the inbox now, then exit
    uv run journalos run     keep running, scanning every 30 seconds (what launchd runs)
    uv run journalos streak  show your daily and weekly journalling streaks
    uv run journalos import-apple-journal <export folder> [--dry-run]
                             one-off import of an Apple Journal export (see apple_journal.py)
"""

from __future__ import annotations

import argparse
import signal
import sys
import threading
import time
from datetime import date
from pathlib import Path

from journalos.alerts import Alerter
from journalos.config import Config, ConfigError, check_paths, load_config
from journalos.logs import setup_logging
from journalos.pipeline import Status, build_pipeline
from journalos.runner import Runner
from journalos.streak import Streak, daily_streak, entry_days, weekly_streak

ONCE_SETTLE_SECONDS = 5


def _load(env_file: Path) -> Config | None:
    try:
        config = load_config(env_file)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return None
    problems = check_paths(config)
    if problems:
        print(ConfigError(problems), file=sys.stderr)
        return None
    return config


def cmd_check(env_file: Path) -> int:
    config = _load(env_file)
    if config is None:
        return 1
    retention = "forever" if config.audio_retention_days == 0 else f"{config.audio_retention_days} days"
    print("Config OK")
    print(f"  audio retention:  {retention}")
    print(f"  transcribe model: {config.groq_transcribe_model}")
    print(f"  title model:      {config.groq_title_model}")
    return 0


def _runner(config: Config) -> Runner:
    return Runner(config, build_pipeline(config), Alerter())


def cmd_once(env_file: Path) -> int:
    config = _load(env_file)
    if config is None:
        return 1
    log_file = setup_logging(console=True)
    runner = _runner(config)

    # Readiness needs two identical scans (files must have stopped changing).
    first = runner.scan_once()
    if first is None:
        return 1
    if first.items:
        time.sleep(ONCE_SETTLE_SECONDS)
    result = runner.scan_once()
    if result is None:
        return 1

    if not result.results:
        waiting = len(result.items)
        print("Nothing ready in the inbox." + (f" {waiting} recording(s) still syncing or incomplete." if waiting else ""))
        return 0
    for r in result.results:
        detail = r.note.name if r.note else r.reason or ""
        print(f"{r.stem}: {r.status.value}  {detail}")
    print(f"Log: {log_file}")
    return 1 if any(r.status == Status.FAILED for r in result.results) else 0


def cmd_run(env_file: Path) -> int:
    config = _load(env_file)
    if config is None:
        return 1
    setup_logging(console=sys.stderr.isatty())
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    _runner(config).run_forever(stop)
    return 0


def _streak_line(streak: Streak, unit: str, now: str) -> str:
    line = f"{streak.current} {unit}{'' if streak.current == 1 else 's'} (best {streak.best})"
    if streak.current and not streak.includes_now:
        line += f", no entry yet {now}"
    return line


def cmd_streak(env_file: Path) -> int:
    config = _load(env_file)
    if config is None:
        return 1
    days, today = entry_days(config.vault_path), date.today()
    print("Daily:  " + _streak_line(daily_streak(days, today), "day", "today"))
    print("Weekly: " + _streak_line(weekly_streak(days, today), "week", "this week"))
    return 0


def cmd_import_apple_journal(env_file: Path, export: Path, dry_run: bool, photos_library: Path | None) -> int:
    from journalos.apple_journal import import_export  # only this command needs it

    config = _load(env_file)
    if config is None:
        return 1
    try:
        library = photos_library.expanduser() if photos_library else None
        if library and not (library / "database" / "Photos.sqlite").exists():
            print(f"No Photos library at {library}; placeholder photos will stay as links.", file=sys.stderr)
            library = None
        results = import_export(
            export.expanduser(), config.vault_path, config.archive_path, dry_run=dry_run, photos_library=library
        )
    except (OSError, ValueError) as e:  # OSError covers missing folders and failed sips runs
        print(f"Import stopped: {e}", file=sys.stderr)
        print("Nothing already written is changed by running it again.", file=sys.stderr)
        return 1
    for r in results:
        print(f"{r.status:<17} {r.note}" + (f"  ({r.photos} photo{'s' if r.photos != 1 else ''})" if r.photos else ""))
    counts = {s: sum(r.status == s for r in results) for s in ("imported", "would import", "already imported")}
    print(", ".join(f"{n} {s}" for s, n in counts.items() if n) or "No entries found.")
    if dry_run:
        print("Dry run: nothing was written. Run again without --dry-run to import.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="journalos")
    parser.add_argument("--env-file", type=Path, default=Path(".env"), help="path to .env (default: ./.env)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="validate configuration and folders")
    sub.add_parser("once", help="process the inbox once, then exit")
    sub.add_parser("run", help="keep running, scanning the inbox every 30 seconds")
    sub.add_parser("streak", help="show your daily and weekly journalling streaks")
    imp = sub.add_parser("import-apple-journal", help="one-off import of an Apple Journal export")
    imp.add_argument("export", type=Path, help="the exported folder (contains Entries/ and Resources/)")
    imp.add_argument("--dry-run", action="store_true", help="list what would be imported; write nothing")
    imp.add_argument(
        "--photos-library",
        type=Path,
        default=Path("~/Pictures/Photos Library.photoslibrary"),
        help="where to find photos the export left out (default: the standard Photos library)",
    )
    imp.add_argument("--no-photos-library", dest="photos_library", action="store_const", const=None)
    args = parser.parse_args(argv)

    if args.command == "import-apple-journal":
        return cmd_import_apple_journal(args.env_file, args.export, args.dry_run, args.photos_library)
    commands = {"check": cmd_check, "once": cmd_once, "run": cmd_run, "streak": cmd_streak}
    return commands[args.command](args.env_file)


if __name__ == "__main__":
    sys.exit(main())
