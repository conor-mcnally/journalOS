import subprocess
from pathlib import Path

from journalos import icloud
from journalos.icloud import request_download


def test_request_download_runs_brctl(monkeypatch):
    calls = []
    monkeypatch.setattr(icloud.subprocess, "run", lambda args, **kw: calls.append(args))
    request_download(Path("/inbox/2026-01-02T03-04-05.m4a"))
    assert calls == [["brctl", "download", "/inbox/2026-01-02T03-04-05.m4a"]]


def test_request_download_failure_is_logged_not_raised(monkeypatch, caplog):
    def boom(*a, **kw):
        raise subprocess.CalledProcessError(1, "brctl")

    monkeypatch.setattr(icloud.subprocess, "run", boom)
    request_download(Path("/inbox/a.m4a"))
    assert "Could not ask iCloud to download a.m4a" in caplog.text
