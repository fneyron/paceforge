"""Error alerts by e-mail (owner, 2026-12-20: « brancher les alertes d'erreur »: the COROS outage of 17 Dec 2026 ran
15 h before anyone saw it). Every log record at ERROR or above, from the web app and the workers, is mailed to
ALERT_EMAIL through the app's own SMTP (services/email): no third party, nothing while the address is empty.
The way of a server without an error tracker: with SENTRY_DSN set, Bugsink receives the errors and mails them.

- One mail per kind of error (its logger and its exception type, else its message's template) per ALERT_EVERY_S, and
  MAX_PER_DAY at most per process: a broken sync that fails every minute sends one mail an hour, never a flood.
  The mail says how many of that kind were held back since the last one.
- What the apps and the pages report (services/problems) names its own kind (`alert_kind` on the record) and has a
  budget of its own, MAX_APP_PER_DAY: a noisy screen never uses up the server's alerts.
- What it carries: the logger, the message and the traceback (code lines), cut at MAX_CHARS, with the secret query
  values and API keys masked (app.log_redaction) and every e-mail address masked. Never a request body, a cookie or
  a frame's variables (the logging record holds none).
- Sent from a short-lived thread: the request or the task that logged never waits on SMTP. A failure to send is
  logged at WARNING (below this handler: no loop).
"""
from __future__ import annotations

import logging
import re
import threading
import time
import traceback

from app.config import settings
from app.log_redaction import redact

ALERT_EVERY_S = 3600
MAX_PER_DAY = 24
MAX_APP_PER_DAY = 12
APP = "app:"  # the first letters of a kind reported by an app or a page
MAX_CHARS = 6000
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


def _mask(text: str) -> str:
    return EMAIL.sub("***@***", redact(text))


class AlertHandler(logging.Handler):
    def __init__(self, send=None, clock=time.monotonic):
        super().__init__(level=logging.ERROR)
        self._send = send
        self._clock = clock
        self._last: dict[str, float] = {}
        self._held: dict[str, int] = {}
        self._day: dict[bool, tuple[int, int]] = {}  # reported by an app or not: (day number, mails sent that day)
        self._lock = threading.Lock()

    @staticmethod
    def kind(record: logging.LogRecord) -> str:
        if own := getattr(record, "alert_kind", None):
            return f"{APP}{own}"
        if record.exc_info and record.exc_info[0] is not None:
            return f"{record.name}|{record.exc_info[0].__name__}"
        return f"{record.name}|{record.msg if isinstance(record.msg, str) else type(record.msg).__name__}"

    def due(self, kind: str) -> int | None:
        """The count of that kind held back since its last mail when a mail is due now, else None (and one more
        held back)."""
        now = self._clock()
        today = int(time.time() // 86400)
        with self._lock:
            app = kind.startswith(APP)
            day, sent = self._day.get(app, (today, 0))
            if day != today:
                day, sent = today, 0
            last = self._last.get(kind)
            if (last is not None and now - last < ALERT_EVERY_S) or sent >= (MAX_APP_PER_DAY if app else MAX_PER_DAY):
                self._held[kind] = self._held.get(kind, 0) + 1
                self._day[app] = (day, sent)
                return None
            self._last[kind] = now
            self._day[app] = (day, sent + 1)
            return self._held.pop(kind, 0)

    @staticmethod
    def body(record: logging.LogRecord, held: int) -> tuple[str, str]:
        try:
            message = record.getMessage()
        except Exception:
            message = str(record.msg)
        trace = "".join(traceback.format_exception(*record.exc_info)) if record.exc_info else ""
        text = _mask(f"{message}\n\n{trace}".strip())[:MAX_CHARS]
        first = _mask(message.splitlines()[0] if message else record.name)[:90]
        subject = f"[PaceForge] Erreur : {first}"
        extra = f"<p>{held} autre(s) erreur(s) du même type depuis la dernière alerte.</p>" if held else ""
        when = time.strftime("%d/%m/%Y %H:%M:%S UTC", time.gmtime(record.created))
        from html import escape
        html = (f"<div style=\"font-family: system-ui, sans-serif\"><p><b>{escape(record.name)}</b> · {when}</p>{extra}"
                f"<pre style=\"white-space: pre-wrap; font-size: 12px\">{escape(text)}</pre>"
                "<p style=\"color:#6b7280;font-size:12px\">Une alerte par type d'erreur et par heure au plus.</p></div>")
        return subject, html

    def emit(self, record: logging.LogRecord) -> None:
        to = settings.ALERT_EMAIL.strip()
        if not to or record.name.startswith("app.services.email"):
            return
        try:
            held = self.due(self.kind(record))
            if held is None:
                return
            subject, html = self.body(record, held)
            send = self._send
            if send is None:
                from app.services.email import send_email as send
            threading.Thread(target=send, args=(to, subject, html), daemon=True, name="error-alert").start()
        except Exception:
            self.handleError(record)


def install() -> bool:
    """The handler on the root logger, once per process; whether alerts are on. Off while the tracker is on
    (app.sentry): it receives the same errors and mails the new ones, one channel instead of two."""
    if not settings.ALERT_EMAIL.strip() or settings.SENTRY_DSN.strip():
        return False
    root = logging.getLogger()
    if not any(isinstance(h, AlertHandler) for h in root.handlers):  # again after Celery set its own logging up
        root.addHandler(AlertHandler())
    return True
