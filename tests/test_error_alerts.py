"""Error alerts by e-mail (app/error_alerts.py): one per kind and hour, secrets and addresses masked, nothing
without ALERT_EMAIL."""
import logging
import threading

import pytest

from app import error_alerts as ea
from app.config import settings


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def sent(monkeypatch):
    out = []
    done = threading.Event()

    def send(to, subject, html):
        out.append((to, subject, html))
        done.set()
    monkeypatch.setattr(settings, "ALERT_EMAIL", "alerts@example.org")
    real = threading.Thread

    class Now(real):  # run the sender inline: the test reads what was sent
        def start(self):
            self.run()
    monkeypatch.setattr(ea.threading, "Thread", Now)
    return out, send


def _record(msg, *args, exc=None, name="app.tasks.coros_sync"):
    info = None
    if exc is not None:
        try:
            raise exc
        except Exception as e:
            info = (type(e), e, e.__traceback__)
    return logging.LogRecord(name, logging.ERROR, __file__, 1, msg, args, info)


def test_one_mail_per_kind_and_hour(sent):
    out, send = sent
    clock = Clock()
    h = ea.AlertHandler(send=send, clock=clock)
    for _ in range(5):
        h.emit(_record("COROS sync round failed", exc=ValueError("-32602")))
    assert len(out) == 1 and out[0][0] == "alerts@example.org" and "COROS sync round failed" in out[0][1]
    assert "ValueError" in out[0][2]
    h.emit(_record("Strava failed", exc=KeyError("x"), name="app.tasks.poll_activities"))
    assert len(out) == 2, "another kind: its own mail"
    clock.t += ea.ALERT_EVERY_S + 1
    h.emit(_record("COROS sync round failed", exc=ValueError("-32602")))
    assert len(out) == 3 and "4 autre(s) erreur(s)" in out[2][2]


def test_masks_secrets_and_addresses(sent):
    out, send = sent
    h = ea.AlertHandler(send=send, clock=Clock())
    h.emit(_record("refused for %s at https://x.test/cb?code=SECRET123&token=abc", "someone@example.com"))
    body = out[0][1] + out[0][2]
    assert "someone@example.com" not in body and "SECRET123" not in body and "***@***" in body


def test_daily_cap(sent):
    out, send = sent
    h = ea.AlertHandler(send=send, clock=Clock())
    for i in range(ea.MAX_PER_DAY + 10):
        h.emit(_record(f"kind {i}"))
    assert len(out) == ea.MAX_PER_DAY


def test_nothing_without_an_address(monkeypatch):
    monkeypatch.setattr(settings, "ALERT_EMAIL", "")
    out = []
    ea.AlertHandler(send=lambda *a: out.append(a)).emit(_record("boom"))
    assert out == [] and ea.install() is False


def test_install_once(monkeypatch):
    monkeypatch.setattr(settings, "ALERT_EMAIL", "alerts@example.org")
    root = logging.getLogger()
    try:
        assert ea.install() and ea.install()
        assert sum(isinstance(h, ea.AlertHandler) for h in root.handlers) == 1
    finally:
        for h in [h for h in root.handlers if isinstance(h, ea.AlertHandler)]:
            root.removeHandler(h)


def test_one_channel_when_the_tracker_is_on(monkeypatch):
    monkeypatch.setattr(settings, "ALERT_EMAIL", "alerts@example.org")
    monkeypatch.setattr(settings, "SENTRY_DSN", "https://k@bugsink.example.org/1")
    assert ea.install() is False
