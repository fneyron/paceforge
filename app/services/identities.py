"""« Continuer avec Google », « Continuer avec Apple » (OpenID Connect): who the person is, nothing else read there.

The provider posts a signed identity token to the site (`response_mode=form_post`): its signature, its audience (our
public client id) and its nonce are enough, so there is no secret to keep and no access token held. The nonce is the
digest of a secret this browser keeps in a cookie of its own: a token obtained elsewhere, or posted from another
browser, opens nothing."""
import hashlib
import hmac
import logging
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
import jwt
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.passkey import Passkey
from app.models.signin_identity import SigninIdentity
from app.models.user import User

logger = logging.getLogger(__name__)

COOKIE, TTL_S = "pf_idp", 15 * 60
KEYS_TTL_S = 6 * 3600


class Refused(Exception):
    """The token is not one this browser asked for."""


@dataclass(frozen=True)
class Provider:
    name: str
    authorize: str
    keys: str
    issuers: tuple[str, ...]
    ask: dict[str, str]


PROVIDERS = {
    "apple": Provider("Apple", "https://appleid.apple.com/auth/authorize", "https://appleid.apple.com/auth/keys",
                      ("https://appleid.apple.com",), {"response_type": "code id_token", "scope": "name email"}),
    "google": Provider("Google", "https://accounts.google.com/o/oauth2/v2/auth",
                       "https://www.googleapis.com/oauth2/v3/certs",
                       ("https://accounts.google.com", "accounts.google.com"),
                       {"response_type": "id_token", "scope": "openid email profile", "prompt": "select_account"}),
}


@dataclass(frozen=True)
class Person:
    provider: str
    subject: str
    email: str
    sure: bool  # the provider runs this mailbox, or has just checked it: it may open the account of that address
    firstname: str = ""
    lastname: str = ""


def client_id(provider: str) -> str:
    return {"google": settings.SIGNIN_GOOGLE_CLIENT_ID, "apple": settings.SIGNIN_APPLE_CLIENT_ID}[provider].strip()


def offered() -> list[str]:
    """Google never alone: an iPhone app that offers it must offer Apple's too (App Review 4.8)."""
    return [p for p in PROVIDERS if client_id(p) and client_id("apple")]


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.SECRET_KEY, salt="identity-state")


def _nonce(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def callback(provider: str) -> str:
    return f"{settings.BASE_URL.rstrip('/')}/auth/{provider}/callback"


def begin(provider: str, next_: str, app: str) -> tuple[str, str]:
    """(the provider's page, the secret of this browser's cookie). `app`: the digest of the phone app's request."""
    p, secret = PROVIDERS[provider], secrets.token_urlsafe(32)
    return f"{p.authorize}?" + urlencode({
        "client_id": client_id(provider), "redirect_uri": callback(provider), "response_mode": "form_post",
        "nonce": _nonce(secret), "state": _signer().dumps({"p": provider, "n": next_, "a": app}), **p.ask}), secret


def state(provider: str, value: str) -> dict | None:
    try:
        data = _signer().loads(value, max_age=TTL_S)
    except BadData:
        return None
    return data if data.get("p") == provider else None


_keys: dict[str, tuple[float, dict]] = {}


async def _key(provider: str, kid: str | None):
    """The provider's public key `kid`; read again when it is not among those known (they turn), once a minute at most."""
    at, known = _keys.get(provider, (0.0, {}))
    age = time.monotonic() - at if at else KEYS_TTL_S
    if age >= KEYS_TTL_S or (kid not in known and age > 60):
        async with httpx.AsyncClient(timeout=8) as client:
            r = await client.get(PROVIDERS[provider].keys)
            r.raise_for_status()
        known = {k["kid"]: jwt.PyJWK(k) for k in r.json()["keys"]}
        _keys[provider] = (time.monotonic(), known)
    if kid not in known:
        raise Refused
    return known[kid]


async def person(provider: str, token: str, secret: str | None, name: dict | None = None) -> Person:
    """Who the token names. `name`: Apple's, sent beside the token the first time only."""
    if not secret:
        raise Refused
    try:
        key = await _key(provider, jwt.get_unverified_header(token).get("kid"))
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=client_id(provider), leeway=60,
                            issuer=list(PROVIDERS[provider].issuers), options={"require": ["exp", "iat", "sub", "aud", "iss"]})
    except (jwt.PyJWTError, httpx.HTTPError, KeyError, ValueError) as e:
        logger.warning("%s sign-in refused: %s", provider, type(e).__name__)
        raise Refused from e
    if not hmac.compare_digest(str(claims.get("nonce", "")), _nonce(secret)):
        raise Refused
    email = str(claims.get("email") or "").strip().lower()
    checked = claims.get("email_verified") in (True, "true") and bool(email)
    # Google also signs in accounts made with an address it does not run, checked once, long ago perhaps
    sure = checked and (provider == "apple" or bool(claims.get("hd")) or email.endswith(("@gmail.com", "@googlemail.com")))
    name = name or {}
    return Person(provider, str(claims["sub"]), email if checked else "", sure,
                  str(name.get("firstName") or claims.get("given_name") or "")[:100].strip(),
                  str(name.get("lastName") or claims.get("family_name") or "")[:100].strip())


async def known(db: AsyncSession, who: Person) -> User | None:
    return await db.scalar(select(User).join(SigninIdentity, SigninIdentity.user_id == User.id).where(
        SigninIdentity.provider == who.provider, SigninIdentity.subject == who.subject))


async def by_email(db: AsyncSession, who: Person) -> User | None:
    return await db.scalar(select(User).where(User.email == who.email)) if who.email else None


async def link(db: AsyncSession, user: User, who: Person) -> None:
    """The person opens `user` from now on. An account whose address nobody had confirmed may have been made by someone
    else, waiting for its owner: its password and passkeys go, and whoever was signed in with it."""
    if not user.email_verified:
        user.email_verified, user.password_hash = True, None
        user.session_version = (user.session_version or 0) + 1
        await db.execute(delete(Passkey).where(Passkey.user_id == user.id))
        await db.execute(delete(SigninIdentity).where(SigninIdentity.user_id == user.id))
    db.add(SigninIdentity(user_id=user.id, provider=who.provider, subject=who.subject))
    await db.flush()
