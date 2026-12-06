import subprocess
from datetime import datetime, timedelta, timezone

from journalos import alerts
from journalos.alerts import Alerter, notify_macos
from journalos.inbox import Item
from journalos.pipeline import Result, Status


class Clock:
    def __init__(self):
        self.now = datetime(2026, 1, 3, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now


def setup():
    sent, clock = [], Clock()
    return Alerter(notify=lambda t, m: sent.append((t, m)), clock=clock), sent, clock


def test_stuck_alert_after_24h_since_first_seen():
    alerter, sent, clock = setup()
    items = [Item("a", syncing=True)]
    alerter.check(items, [])
    clock.now += timedelta(hours=23, minutes=59)
    alerter.check(items, [])
    assert sent == []
    clock.now += timedelta(minutes=1)
    alerter.check(items, [])
    assert sent == [("journalOS: recording stuck", "1 recording(s) in the inbox for over 24 hours: a")]


def test_stuck_alert_repeats_daily_not_every_scan():
    alerter, sent, clock = setup()
    items = [Item("a")]
    alerter.check(items, [])
    clock.now += timedelta(hours=24)
    alerter.check(items, [])
    clock.now += timedelta(hours=1)
    alerter.check(items, [])
    assert len(sent) == 1
    clock.now += timedelta(hours=23)
    alerter.check(items, [])
    assert len(sent) == 2


def test_stuck_items_are_batched_and_summarised():
    alerter, sent, clock = setup()
    items = [Item(s) for s in "abcde"]
    alerter.check(items, [])
    clock.now += timedelta(hours=24)
    alerter.check(items, [])
    assert sent == [("journalOS: recording stuck", "5 recording(s) in the inbox for over 24 hours: a, b, c and 2 more")]


def test_item_that_leaves_and_returns_starts_over():
    alerter, sent, clock = setup()
    alerter.check([Item("a")], [])
    clock.now += timedelta(hours=20)
    alerter.check([], [])
    alerter.check([Item("a")], [])
    clock.now += timedelta(hours=20)
    alerter.check([Item("a")], [])
    assert sent == []


def test_single_failure_alert_includes_reason():
    alerter, sent, _ = setup()
    alerter.check([], [Result("a", Status.FAILED, reason="no speech detected"), Result("b", Status.DONE)])
    assert sent == [("journalOS: recording failed", "a: no speech detected")]


def test_multiple_failures_are_batched():
    alerter, sent, _ = setup()
    alerter.check([], [Result(s, Status.FAILED, reason="x") for s in "abcd"])
    assert sent == [("journalOS: 4 recordings failed", "a, b, c and 1 more. See the failed folder and the log.")]


def test_retries_do_not_alert():
    alerter, sent, _ = setup()
    alerter.check([], [Result("a", Status.RETRY, reason="blip"), Result("a", Status.WAITING)])
    assert sent == []


def test_notify_passes_text_as_arguments(monkeypatch):
    calls = []
    monkeypatch.setattr(alerts.subprocess, "run", lambda args, **kw: calls.append(args))
    notify_macos('Title "quoted"', "it's fine")
    [args] = calls
    assert args[0] == "osascript"
    assert args[-2:] == ['Title "quoted"', "it's fine"]


def test_notify_failure_is_logged_not_raised(monkeypatch, caplog):
    def boom(*a, **kw):
        raise subprocess.TimeoutExpired("osascript", 10)

    monkeypatch.setattr(alerts.subprocess, "run", boom)
    notify_macos("t", "m")
    assert "Could not show notification" in caplog.text


def test_key_alert_says_what_to_do_and_repeats_daily():
    alerter, sent, clock = setup()
    expired = [Result("a", Status.KEY_INVALID, reason="x"), Result("b", Status.KEY_INVALID, reason="x")]
    alerter.check([Item("a"), Item("b")], expired)
    assert sent == [(
        "journalOS: Groq API key expired",
        "Replace GROQ_API_KEY in .env, then restart journalOS. Recordings are waiting in the inbox.",
    )]
    clock.now += timedelta(hours=1)
    alerter.check([Item("a"), Item("b")], expired)
    assert len(sent) == 1
    clock.now += timedelta(hours=23)
    alerter.check([Item("a"), Item("b")], expired)
    key_alerts = [t for t, _ in sent if t == "journalOS: Groq API key expired"]
    assert len(key_alerts) == 2  # (a daily "stuck" alert also fires by now, which is fine)
