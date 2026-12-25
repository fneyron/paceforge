"""Signing in to the phone app without a password. The app's page (a WebView) can neither use a passkey nor show
Google's sign-in: the system's sign-in sheet does it (ASWebAuthenticationSession, Custom Tabs), which shares no cookie
with the page. So:

1. the page asks for a link (`begin`): a secret stays in its session, the link carries only the secret's digest;
2. the sheet signs in and closes on paceforge://signin?code=… (`code`): two minutes, one use;
3. the app opens /auth/app/finish?code=… in its page, which must hold the secret (`finish`).

A code seen by another app, or a link sent to someone else, opens nothing: the secret never left the page."""
import hashlib
import hmac
import secrets
from urllib.parse import urlencode

from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.user import User
from app.services.auth import counter

SCHEME = "paceforge://signin"
KEY = "app_signin"
LINK_TTL_S, CODE_TTL_S = 10 * 60, 120


def _signer(what: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.SECRET_KEY, salt=f"app-signin-{what}")


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def back(result: str) -> str:
    return f"{SCHEME}?{urlencode({'resultat': result})}"


def begin(session: dict, method: str) -> str:
    session[KEY] = secrets.token_urlsafe(32)
    return f"{settings.BASE_URL.rstrip('/')}/mobile/signin/{method}#{_signer('link').dumps(_digest(session[KEY]))}"


def asked(link_token: str) -> str | None:
    """The digest a link carries, while it is valid."""
    try:
        value = _signer("link").loads(link_token, max_age=LINK_TTL_S)
    except BadData:
        return None
    return value if isinstance(value, str) else None


def code(user: User, digest: str) -> str:
    """Where the sheet closes once `user` signed in."""
    made = _signer("code").dumps({"u": user.id, "v": user.session_version or 0, "h": digest, "j": secrets.token_urlsafe(9)})
    return f"{SCHEME}?{urlencode({'code': made})}"


async def finish(db: AsyncSession, session: dict, given: str) -> User | None:
    secret = session.pop(KEY, None)
    try:
        data = _signer("code").loads(given, max_age=CODE_TTL_S)
    except BadData:
        return None
    if not secret or not hmac.compare_digest(_digest(secret), data["h"]):
        return None
    if (await counter().incr([f"app-signin:{data['j']}"], CODE_TTL_S))[0] != 1:
        return None
    user = await db.get(User, data["u"])
    return user if user is not None and (user.session_version or 0) == data["v"] else None
