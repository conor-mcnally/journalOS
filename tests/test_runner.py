import json
import threading
from datetime import date, timedelta

import pytest

from journalos import __main__ as cli
from journalos.config import parse_config
from journalos.pipeline import Pipeline, Status
from journalos.runner import Runner

STEM = "2026-01-02T18-08-30"


class FakeTranscriber:
    def transcribe(self, audio):
        return "Synthetic words."


class FakeTitler:
    def title(self, transcript):
        return "Test Title"


class RecordingAlerter:
    def __init__(self):
        self.checks = []

    def check(self, items, results):
        self.checks.append(([i.stem for i in items], [r.status for r in results]))


@pytest.fixture
def config(tmp_path):
    for name in ("inbox", "vault", "archive"):
        (tmp_path / name).mkdir()
    return parse_config({
        "INBOX_PATH": str(tmp_path / "inbox"),
        "VAULT_PATH": str(tmp_path / "vault"),
        "ARCHIVE_PATH": str(tmp_path / "archive"),
        "AUDIO_RETENTION_DAYS": "15",
        "GROQ_API_KEY": "test-key",
    })


def drop(config, stem=STEM):
    (config.inbox_path / f"{stem}.m4a").write_bytes(b"fake audio")
    (config.inbox_path / f"{stem}.json").write_text(json.dumps({"timestamp": "2026-01-02T18:08:30+00:00"}))


def make_runner(config, today=date(2026, 1, 3)):
    pipeline = Pipeline(config, FakeTranscriber(), FakeTitler(), source="groq-test")
    alerter = RecordingAlerter()
    day = {"value": today}
    return Runner(config, pipeline, alerter, today=lambda: day["value"]), alerter, day


def test_scans_process_and_alert(config):
    drop(config)
    runner, alerter, _ = make_runner(config)
    runner.scan_once()
    runner.scan_once()
    assert alerter.checks == [([STEM], []), ([STEM], [Status.DONE])]
    assert (config.vault_path / "Journal" / "2026-01-02 18-08 Test Title.md").exists()


def test_prunes_at_startup_and_once_per_day(config):
    old = config.archive_path / "2025-12-01"
    old.mkdir()
    (old / "a.m4a").write_bytes(b"x")
    runner, _, day = make_runner(config)
    runner.scan_once()
    assert not old.exists()

    old.mkdir()
    (old / "a.m4a").write_bytes(b"x")
    runner.scan_once()  # same day: no prune
    assert old.exists()
    day["value"] += timedelta(days=1)
    runner.scan_once()
    assert not old.exists()


def test_unreadable_inbox_logs_once_and_recovers(config, caplog):
    caplog.set_level("INFO")
    runner, alerter, _ = make_runner(config)
    config.inbox_path.rmdir()
    assert runner.scan_once() is None
    assert runner.scan_once() is None
    assert caplog.text.count("Cannot read the inbox") == 1
    config.inbox_path.mkdir()
    assert runner.scan_once() is not None
    assert "Inbox readable again" in caplog.text


def test_run_forever_stops_when_asked(config):
    runner, alerter, _ = make_runner(config)
    stop = threading.Event()
    thread = threading.Thread(target=runner.run_forever, args=(stop, 0.01))
    thread.start()
    stop.set()
    thread.join(timeout=2)
    assert not thread.is_alive()


def test_run_forever_survives_unexpected_errors(config, caplog):
    runner, _, _ = make_runner(config)
    stop = threading.Event()
    calls = []

    def boom():
        calls.append(1)
        if len(calls) >= 2:
            stop.set()
        raise RuntimeError("unexpected")

    runner.scan_once = boom
    runner.run_forever(stop, interval=0)
    assert len(calls) == 2
    assert "Unexpected error during scan" in caplog.text


def test_once_command_processes_inbox(config, tmp_path, monkeypatch, capsys):
    drop(config)
    env = tmp_path / ".env"
    env.write_text(
        f"INBOX_PATH={config.inbox_path}\nVAULT_PATH={config.vault_path}\n"
        f"ARCHIVE_PATH={config.archive_path}\nGROQ_API_KEY=test-key\n"
    )
    monkeypatch.setattr(cli, "build_pipeline", lambda c: Pipeline(c, FakeTranscriber(), FakeTitler(), "groq-test"))
    monkeypatch.setattr(cli, "Alerter", RecordingAlerter)
    monkeypatch.setattr(cli, "setup_logging", lambda console: tmp_path / "test.log")
    monkeypatch.setattr(cli, "ONCE_SETTLE_SECONDS", 0)

    assert cli.main(["--env-file", str(env), "once"]) == 0
    out = capsys.readouterr().out
    assert f"{STEM}: done  2026-01-02 18-08 Test Title.md" in out

    assert cli.main(["--env-file", str(env), "once"]) == 0
    assert "Nothing ready in the inbox." in capsys.readouterr().out
