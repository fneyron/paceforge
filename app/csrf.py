"""The form token of the pages a signed-in browser posts to (the phone link, the lactate tests): one per session,
compared in constant time. It is made from the session's own id (dependencies.sign_in), not written in the session:
the session is a cookie, so two pages asked at the same time each wrote a token of their own, the last answer won and
the other page's form was refused (403; the pages asked ahead, static/js/tab-navigation.js). A session without an id
keeps a token in its cookie. That key keeps its first name, so the sessions open today still hold a valid token."""
import hashlib
import hmac
import secrets

from fastapi import HTTPException, Request

from app.config import settings

KEY = "mobile_csrf"


def _made(request: Request) -> str:
    sid = request.session.get("sid")
    return hmac.new(settings.SECRET_KEY.encode(), f"csrf|{sid}".encode(), hashlib.sha256).hexdigest() if sid else ""


def csrf(request: Request) -> str:
    if request.session.get(KEY):
        return request.session[KEY]
    made = _made(request)
    if made:
        return made
    request.session[KEY] = secrets.token_urlsafe(32)
    return request.session[KEY]


def check_csrf(request: Request, token: str) -> None:
    given = token.encode()
    ok = False
    for expected in (request.session.get(KEY, ""), _made(request)):
        ok |= bool(expected) and hmac.compare_digest(expected.encode(), given)
    if not ok:
        raise HTTPException(403, "Recharge la page puis réessaie.")
