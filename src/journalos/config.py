"""Load and validate settings from .env.

Design notes:
- Settings come from .env only. Shell/launchd environment variables are ignored,
  so what's in .env is always what runs.
- AUDIO_RETENTION_DAYS defaults to DEFAULT_AUDIO_RETENTION_DAYS below, so the app
  works without it in .env. Set it in .env to override (0 = keep forever).
- All problems are collected and reported together, so a broken .env is fixed
  in one go rather than one error at a time.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

TRANSCRIBERS = ("local", "groq")
DEFAULT_AUDIO_RETENTION_DAYS = 15


class ConfigError(Exception):
    """Raised when .env is missing settings or has invalid values."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("Invalid configuration:\n" + "\n".join(f"  - {p}" for p in problems))


@dataclass(frozen=True)
class Config:
    inbox_path: Path
    vault_path: Path
    archive_path: Path
    audio_retention_days: int  # 0 = keep forever
    transcriber: str
    groq_api_key: str | None


def load_config(env_file: Path = Path(".env")) -> Config:
    """Read and validate env_file. The process environment is not consulted."""
    if not env_file.exists():
        raise ConfigError([f"{env_file} not found. Copy .env.example to .env and fill it in"])
    values = {k: v for k, v in dotenv_values(env_file).items() if v is not None}
    return parse_config(values)


def parse_config(values: Mapping[str, str]) -> Config:
    problems: list[str] = []

    def get(key: str) -> str | None:
        v = values.get(key, "").strip()
        return v or None

    def path(key: str) -> Path:
        raw = get(key)
        if raw is None:
            problems.append(f"{key} is not set (see .env.example)")
            return Path()
        return Path(raw).expanduser()

    inbox = path("INBOX_PATH")
    vault = path("VAULT_PATH")
    archive = path("ARCHIVE_PATH")

    retention = DEFAULT_AUDIO_RETENTION_DAYS
    raw_retention = get("AUDIO_RETENTION_DAYS")
    if raw_retention is not None:
        try:
            retention = int(raw_retention)
            if retention < 0:
                raise ValueError
        except ValueError:
            problems.append(f"AUDIO_RETENTION_DAYS must be a whole number >= 0, got {raw_retention!r}")

    transcriber = (get("TRANSCRIBER") or "local").lower()
    if transcriber not in TRANSCRIBERS:
        problems.append(f"TRANSCRIBER must be one of {', '.join(TRANSCRIBERS)}, got {transcriber!r}")

    groq_key = get("GROQ_API_KEY")
    if transcriber == "groq" and groq_key is None:
        problems.append("GROQ_API_KEY is required when TRANSCRIBER=groq")

    if problems:
        raise ConfigError(problems)

    return Config(
        inbox_path=inbox,
        vault_path=vault,
        archive_path=archive,
        audio_retention_days=retention,
        transcriber=transcriber,
        groq_api_key=groq_key,
    )


def check_paths(config: Config) -> list[str]:
    """Return problems with folders on disk (separate from parsing so tests stay pure)."""
    problems = []
    if not config.inbox_path.is_dir():
        problems.append(f"INBOX_PATH does not exist: {config.inbox_path}")
    if not config.vault_path.is_dir():
        problems.append(f"VAULT_PATH does not exist: {config.vault_path}")
    if not config.archive_path.parent.is_dir():
        problems.append(f"ARCHIVE_PATH's parent folder does not exist: {config.archive_path.parent}")
    return problems
