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

DEFAULT_AUDIO_RETENTION_DAYS = 15
DEFAULT_TRANSCRIBE_MODEL = "whisper-large-v3-turbo"
# Groq retires chat models every few months; override with GROQ_TITLE_MODEL in .env.
DEFAULT_TITLE_MODEL = "openai/gpt-oss-20b"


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
    groq_api_key: str
    groq_transcribe_model: str = DEFAULT_TRANSCRIBE_MODEL
    groq_title_model: str = DEFAULT_TITLE_MODEL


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

    groq_key = get("GROQ_API_KEY") or ""
    if not groq_key:
        problems.append("GROQ_API_KEY is not set (get one at console.groq.com)")

    if problems:
        raise ConfigError(problems)

    return Config(
        inbox_path=inbox,
        vault_path=vault,
        archive_path=archive,
        audio_retention_days=retention,
        groq_api_key=groq_key,
        groq_transcribe_model=get("GROQ_TRANSCRIBE_MODEL") or DEFAULT_TRANSCRIBE_MODEL,
        groq_title_model=get("GROQ_TITLE_MODEL") or DEFAULT_TITLE_MODEL,
    )


def check_paths(config: Config) -> list[str]:
    """Return problems with folders on disk (separate from parsing so tests stay pure).

    A folder iCloud is struggling with can make stat() itself fail (e.g. errno 11,
    "Resource deadlock avoided"); that is reported as a one-line problem like a
    missing folder, not a traceback.
    """
    problems = []
    for name, path in (
        ("INBOX_PATH", config.inbox_path),
        ("VAULT_PATH", config.vault_path),
        ("ARCHIVE_PATH's parent folder", config.archive_path.parent),
    ):
        try:
            if not path.is_dir():
                problems.append(f"{name} does not exist: {path}")
        except OSError as e:
            problems.append(f"{name} can't be read ({e.strerror or type(e).__name__}): {path}")
    return problems
