from pathlib import Path

import pytest

from journalos.__main__ import main
from journalos.config import DEFAULT_AUDIO_RETENTION_DAYS, ConfigError, check_paths, load_config, parse_config

VALID = {
    "INBOX_PATH": "/tmp/inbox",
    "VAULT_PATH": "/tmp/vault",
    "ARCHIVE_PATH": "/tmp/archive",
    "AUDIO_RETENTION_DAYS": "30",
}


def test_valid_config_parses():
    c = parse_config(VALID)
    assert c.inbox_path == Path("/tmp/inbox")
    assert c.audio_retention_days == 30
    assert c.transcriber == "local"
    assert c.groq_api_key is None


def test_home_is_expanded():
    c = parse_config({**VALID, "INBOX_PATH": "~/inbox"})
    assert c.inbox_path == Path.home() / "inbox"


def test_retention_zero_means_keep_forever():
    assert parse_config({**VALID, "AUDIO_RETENTION_DAYS": "0"}).audio_retention_days == 0


def test_retention_defaults_to_15_days():
    values = {k: v for k, v in VALID.items() if k != "AUDIO_RETENTION_DAYS"}
    assert DEFAULT_AUDIO_RETENTION_DAYS == 15
    assert parse_config(values).audio_retention_days == 15


@pytest.mark.parametrize("bad", ["-1", "thirty", "1.5"])
def test_retention_rejects_bad_values(bad):
    with pytest.raises(ConfigError, match="whole number"):
        parse_config({**VALID, "AUDIO_RETENTION_DAYS": bad})


def test_all_problems_reported_together():
    with pytest.raises(ConfigError) as exc:
        parse_config({})
    assert len(exc.value.problems) == 3


def test_unknown_transcriber_rejected():
    with pytest.raises(ConfigError, match="TRANSCRIBER"):
        parse_config({**VALID, "TRANSCRIBER": "openai"})


def test_groq_requires_key():
    with pytest.raises(ConfigError, match="GROQ_API_KEY"):
        parse_config({**VALID, "TRANSCRIBER": "groq"})
    assert parse_config({**VALID, "TRANSCRIBER": "groq", "GROQ_API_KEY": "k"}).groq_api_key == "k"


def test_env_file_is_the_only_source(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("\n".join(f"{k}={v}" for k, v in VALID.items()))
    monkeypatch.setenv("AUDIO_RETENTION_DAYS", "7")
    assert load_config(env).audio_retention_days == 30


def test_missing_env_file(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / ".env")


def test_check_paths(tmp_path):
    (tmp_path / "inbox").mkdir()
    c = parse_config({
        **VALID,
        "INBOX_PATH": str(tmp_path / "inbox"),
        "VAULT_PATH": str(tmp_path / "missing-vault"),
        "ARCHIVE_PATH": str(tmp_path / "archive"),
    })
    problems = check_paths(c)
    assert len(problems) == 1 and "VAULT_PATH" in problems[0]


def test_check_command(tmp_path, capsys):
    for d in ("inbox", "vault"):
        (tmp_path / d).mkdir()
    env = tmp_path / ".env"
    env.write_text(
        f"INBOX_PATH={tmp_path / 'inbox'}\nVAULT_PATH={tmp_path / 'vault'}\n"
        f"ARCHIVE_PATH={tmp_path / 'archive'}\nAUDIO_RETENTION_DAYS=0\n"
    )
    assert main(["--env-file", str(env), "check"]) == 0
    assert "forever" in capsys.readouterr().out
