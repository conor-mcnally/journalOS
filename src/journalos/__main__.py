"""Command line entry point: `uv run journalos check`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from journalos.config import ConfigError, check_paths, load_config


def cmd_check(env_file: Path) -> int:
    try:
        config = load_config(env_file)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 1

    problems = check_paths(config)
    if problems:
        print(ConfigError(problems), file=sys.stderr)
        return 1

    retention = "forever" if config.audio_retention_days == 0 else f"{config.audio_retention_days} days"
    print("Config OK")
    print(f"  transcriber:     {config.transcriber}")
    print(f"  audio retention: {retention}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="journalos")
    parser.add_argument("--env-file", type=Path, default=Path(".env"), help="path to .env (default: ./.env)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="validate configuration and folders")
    args = parser.parse_args(argv)

    if args.command == "check":
        return cmd_check(args.env_file)
    return 2


if __name__ == "__main__":
    sys.exit(main())
