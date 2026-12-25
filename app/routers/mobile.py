"""Native companion: PKCE pairing, scoped imports and revocation.

Daily phone aggregates stay outside the nocturnal/recovery tables. No password,
health record, bearer token or authorization code is put in a URL or a log.

The phone also syncs in the background, with its token only: the token's expiry
slides with use, a rotated token keeps working a few days, each phone has a
request budget, and an upload is capped before its token is checked, then
parsed only for a known phone.
"""
import asyncio
import hashlib
import logging
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator
from sqlalchemy import and_, cast, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app.features import plan_ai_enabled
from app.config import settings
from app.csrf import check_csrf, csrf
from app.dependencies import get_current_user, get_db
from app.models.mobile import MobileDaily, MobileDevice
from app.models.user import User
from app.models.health import HealthMetric
from app.services import apple_nights, problems
from app.services.apple_nights import AppleNight
from app.services.auth import RETRY_AFTER, TOO_MANY, client_ip, over_quota

logger = logging.getLogger(__name__)
router = APIRouter(tags=["mobile"])
templates = Jinja2Templates(directory="app/templates")
# the plan adjusted by an AI exists (features.plan_ai_enabled): the COROS notice and /privacy say so, never before
templates.env.globals["plan_ai_active"] = plan_ai_enabled
# « same-origin », never « no-referrer »: under no-referrer a browser sends « Origin: null » with the page's own form posts
# (the Fetch standard), which CrossSiteRequestMiddleware refuses: the sign-in sheet's ticket post answered 403. No
# address of these pages ever leaves the site either way.
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "same-origin", "X-Frame-Options": "DENY"}
Platform = Literal["ios", "android"]
LIMITS = {"weight": (25, 300), "body_fat": (1, 75), "steps": (0, 200000), "hr_day": (25, 230), "resp_day": (4, 60)}
UNITS = {"weight": "kg", "body_fat": "%", "steps": "count", "hr_day": "bpm", "resp_day": "rpm"}
TOKEN_LIFETIME = timedelta(days=180)
# Renewed on use once fewer days remain: at most one write a month per phone.
RENEW_BELOW = timedelta(days=150)
SEEN_EVERY = timedelta(hours=1)
# A rotated token keeps working this long after its last use, until the new one is first used.
PREVIOUS_TOKEN_GRACE = timedelta(days=7)
# 160 daily rows are ~35 kB. A night at its validation maxima is ~1.8 MB.
MAX_DAILY_BYTES = 64 * 1024
MAX_NIGHT_BYTES = 2 * 1024 * 1024


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class PhoneLimiter:
    """At most `limit` authenticated phone requests per device and window.

    Redis shares the count between web workers; without it each worker counts
    alone, which still bounds a looping phone. A full manual sync is ~62 requests.
    """

    def __init__(self, limit: int = 200, window: int = 600, prefix: str = "mobile:rate"):
        self.limit, self.window, self.prefix = limit, window, prefix
        self.local: dict[int | str, tuple[int, int]] = {}
        self.redis = None
        self.redis_down_until = 0.0

    async def _redis_count(self, key: str) -> int | None:
        if time.monotonic() < self.redis_down_until:
            return None
        try:
            if self.redis is None:
                import redis.asyncio as aioredis

                from app.config import settings
                self.redis = aioredis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.25,
                                                     socket_timeout=0.25)
            async with self.redis.pipeline(transaction=True) as pipe:
                count, _ = await pipe.incr(key).expire(key, self.window).execute()
            return int(count)
        except Exception:
            # Not a request failure: count in this process for a minute, then retry Redis.
            logger.warning("Rate limit %s: Redis unavailable, counting per worker", self.prefix)
            self.redis, self.redis_down_until = None, time.monotonic() + 60
            return None

    def _local_count(self, device_id: int | str, slot: int) -> int:
        seen_slot, count = self.local.get(device_id, (slot, 0))
        count = count + 1 if seen_slot == slot else 1
        if len(self.local) > 10000:
            self.local = {k: v for k, v in self.local.items() if v[0] == slot}
        self.local[device_id] = (slot, count)
        return count

    async def over(self, key: int | str) -> int | None:
        """Count one request of `key` in the current window: the seconds until the next one when it is over the
        limit (Retry-After), else None. The windows are fixed slots (a day's is the UTC day)."""
        now = time.time()
        slot = int(now // self.window)
        count = await self._redis_count(f"{self.prefix}:{key}:{slot}")
        if count is None:
            count = self._local_count(key, slot)
        return max(1, int((slot + 1) * self.window - now)) if count > self.limit else None

    async def check(self, device_id: int) -> None:
        if (retry := await self.over(device_id)) is not None:
            raise HTTPException(429, "Trop d’envois depuis ce téléphone. Réessaie plus tard.",
                                headers={"Retry-After": str(retry)})


limiter = PhoneLimiter()


async def capped_body(request: Request, limit: int) -> bytes:
    """Read at most `limit` bytes, before any JSON parsing or validation."""
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > limit):
        raise HTTPException(413, "Envoi trop volumineux.")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise HTTPException(413, "Envoi trop volumineux.")
        chunks.append(chunk)
    return b"".join(chunks)


def validated(model: type[BaseModel], raw: bytes):
    """Same 422 shape as a typed FastAPI body (the phone reads only field names)."""
    try:
        return model.model_validate_json(raw)
    except ValidationError as exc:
        raise RequestValidationError(
            [{**err, "loc": ("body", *err.get("loc", ()))} for err in exc.errors(include_url=False)]) from None


def utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def page(request: Request, **context):
    return templates.TemplateResponse(request, "mobile.html", context=context, headers=HEADERS)


@router.get("/mobile/privacy")
async def privacy(request: Request):
    from app.services import health_consent

    return page(request, mode="privacy", consent_text=health_consent.TEXT)  # the consent's own words


@router.get("/mobile/session")
async def session(request: Request, nonce: str, user: User = Depends(get_current_user)):
    if not re.fullmatch(r"[a-f0-9]{64}", nonce):
        raise HTTPException(400)
    message = {"type": "session", "nonce": nonce, "user_id": user.id}
    if request.headers.get("accept") == "application/json":
        return JSONResponse(message, headers=HEADERS)
    return page(request, mode="session", message=message)


# the names the app is sent (its results, the sign-in sheet's pages): Garmin's app in full, « Garmin Connect »
# (app.connectors.NAMES); plain text, an older app prints it as it comes
PROVIDERS = {"coros": "COROS", "garmin": "Garmin Connect", "strava": "Strava", "polar": "Polar", "oura": "Oura",
             "whoop": "WHOOP", "withings": "Withings", "wahoo": "Wahoo"}
HEALTH_PROVIDERS = ("coros", "garmin", "polar", "oura", "whoop", "withings")  # their connection asks for the consent to health data
OFFICIAL = HEALTH_PROVIDERS + ("wahoo",)  # every official link the app signs in; Wahoo brings activities only (25 Dec. 2026)
# Oura and WHOOP: their official link only, offered in the app while it is active for the account (16 Dec. 2026);
# an older app ignores their keys
OFFICIAL_ONLY = ("garmin", "polar", "oura", "whoop", "withings", "wahoo")  # Withings (20 Dec. 2026), Polar (23 Dec.) likewise
Provider = Literal["coros", "garmin", "strava", "polar", "oura", "whoop", "withings", "wahoo"]
TICKET_TTL_S = 120  # the app opens its sign-in sheet at once: a ticket older than this was never used for it
TICKET_SALT = "mobile-oauth"


def _state(w: dict) -> str:
    return ("reconnect" if w.get("needs_reauth") else
            "disconnected" if not w["connected"] else
            "syncing" if w.get("syncing") else
            "attention" if w.get("last_error") or w.get("interrupted") else "connected")


def _utc(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


DISCONNECT_ERASES = "Déconnecter supprime tes données COROS de PaceForge."


def _erases(provider: str) -> str:
    return f"Déconnecter supprime tes données {PROVIDERS[provider]} de PaceForge."


def _detail(provider: str, w: dict) -> dict:
    """What the app's screen of a connection prints under its state: the last sync, and a short label when it
    needs a look (the reconnect button says the rest)."""
    from app.services.watch_sync_status import sync_notice

    notice = None
    if w.get("connected") and not w.get("needs_reauth"):
        if provider == "strava":
            notice = w.get("last_error")
        elif w.get("last_error") and (said := sync_notice(PROVIDERS[provider], w["last_error"])):
            notice = said["label"]
        elif w.get("interrupted"):
            notice = "Synchronisation interrompue"
    if provider in ("coros", "oura", "whoop") and w.get("connected") and notice is None:
        # their data goes with the link (COROS's contract, Oura's §5(f), WHOOP's §4): the card says it first, an older
        # app's own confirmation saying the data stays (mobile/src/DevicesScreen.tsx)
        notice = DISCONNECT_ERASES if provider == "coros" else _erases(provider)
    return {"last_sync": _utc(w.get("last_sync_at")) if w.get("connected") else None, "notice": notice}


async def _connections(db: AsyncSession, user: User, nonce: str, **extra) -> dict:
    from app.services import garmin
    from app.services.coros import coros_status
    from app.services.strava import strava_status
    from app.connectors import base as official
    from app.connectors import ready, visible_to
    # the former Garmin link is closed (4 Dec. 2026): Garmin is never « connected » but through its official link
    states = {"coros": await coros_status(db, user.id), "garmin": {"connected": False},
              "strava": strava_status(user)}
    for key in OFFICIAL:  # an official link (app.connectors) is that brand's link
        if ready(key) and await official.connection_for(db, user.id, key):
            states[key] = await official.status(db, user.id, key)
        elif ready(key) and key not in states:
            states[key] = {"connected": False}
    # Oura and WHOOP while they are off: not a word (no key; the app then shows neither)
    # which connections sign in through the official flow, in the sign-in sheet (« link »): said only while one is
    # active, an extra key older apps ignore
    sheet = {key: True for key in OFFICIAL if visible_to(key, user.id)}
    details = {key: _detail(key, w) for key, w in states.items()}
    # Garmin while its official connection is not offered nor held: « closed », the app shows no row and no button
    # for it (older apps, which ignore the key, open /connections/garmin: a sentence, no form); for an athlete it
    # served, the one sentence (details.garmin.notice). Oura and WHOOP likewise, without a sentence.
    closed = {key: True for key in OFFICIAL_ONLY if key in states and not states[key]["connected"] and not sheet.get(key)}
    if closed.get("garmin"):
        details["garmin"]["notice"] = await garmin.closed_notice(db, user.id)
    return {"type": "connections", "nonce": nonce, "user_id": user.id, "name": user.firstname or "Athlète",
            "providers": {key: _state(w) for key, w in states.items()}, "details": details,
            **({"official": sheet} if sheet else {}), **({"closed": closed} if closed else {}), **extra}


@router.get("/mobile/connections")
async def connections(request: Request, nonce: str, user: User = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    """Read-only, session-bound status for the native list; never provider tokens."""
    if not re.fullmatch(r"[a-f0-9]{64}", nonce):
        raise HTTPException(400)
    message = await _connections(db, user, nonce)
    if request.headers.get("accept") == "application/json":
        return JSONResponse(message, headers=HEADERS)
    return page(request, mode="connections", message=message)


@router.post("/mobile/connections")
async def connection_action(request: Request, nonce: str, provider: Provider, action: Literal["sync", "disconnect", "link"],
                            user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The app's screen of a connection (owner, 2026-10-17: the Apple Santé screen's two actions for each one):
    « Synchroniser », « Déconnecter », and for COROS and Strava the link its sign-in sheet opens. Session-bound,
    same-site only (CrossSiteRequestMiddleware); answers the fresh status with a short `result`."""
    if not re.fullmatch(r"[a-f0-9]{64}", nonce):
        raise HTTPException(400)
    name, extra = PROVIDERS[provider], {}
    agent = request.headers.get("user-agent")
    if action == "link":
        if provider in OFFICIAL_ONLY and not _official_sheet(provider, user):  # their official flow, while it is active
            await problems.failed(db, user.id, provider, "Connexion demandée par l’app, pas proposée à ce compte", agent)
            await db.commit()  # kept although the answer is a refusal
            raise HTTPException(400)
        await problems.began(db, user.id, provider, problems.ASKED, agent)
        extra["link"] = f"{settings.BASE_URL.rstrip('/')}/mobile/oauth/{provider}#{_ticket(user, provider)}"
    elif action == "sync":
        extra["result"] = await _sync(db, user, provider)
    else:
        await _disconnect(db, user, provider)
        extra["result"] = (f"{name} déconnecté. Tes données {name} sont supprimées de PaceForge."
                           if provider in ("coros", "oura", "whoop") else f"{name} déconnecté. Les données déjà reçues restent.")
    return JSONResponse(await _connections(db, user, nonce, **extra), headers=HEADERS)


async def _sync(db: AsyncSession, user: User, provider: str) -> str:
    """The sync Réglages starts: queued for a watch (the worker runs it), at once for Strava (/api/sync's)."""
    name = PROVIDERS[provider]
    if provider == "strava":
        from app.routers.dashboard import SyncRunning, _sync_recent_activities, imported_label

        if not user.has_strava_linked:
            return "Strava n’est pas connecté."
        if not user.has_strava_app or not user.strava_credentials_valid:
            return "Reconnecte Strava pour reprendre les imports."
        try:
            received = await _sync_recent_activities(user, db, strict=True)
        except SyncRunning:
            return "Une synchronisation est déjà en cours."
        except Exception:
            await db.rollback()
            logger.warning("Strava sync from the app failed for user %d", user.id, exc_info=True)
            return "Synchronisation incomplète. Réessaie dans un instant."
        return f"{imported_label(received)}." if received else "Déjà à jour."
    from app.connectors import base as official
    from app.connectors import ready
    from app.services import coros as coros_service
    if ready(provider) and (link := await official.connection_for(db, user.id, provider)):
        return await _official_sync(link)
    # Garmin, Oura, WHOOP: their official link only (Garmin's former one is closed, 4 Dec. 2026)
    conn = await coros_service.connection_for(db, user.id) if provider == "coros" else None
    if conn is None:
        return f"{name} n’est pas connecté."
    if conn.needs_reauth:
        return f"Reconnecte {name} pour reprendre les imports."
    if await coros_service.queue_sync(db, conn, pressed=True):
        return "Synchronisation lancée."
    status = await coros_service.coros_status(db, user.id)
    return ("Une synchronisation est déjà en cours." if status.get("syncing") else
            "La synchronisation n’a pas pu démarrer. Réessaie dans un instant.")


async def _official_sync(link) -> str:
    """An official link's « Synchroniser »: COROS's, Oura's or WHOOP's pull queued; Garmin sends what is new by itself."""
    from app.connectors import base as official

    if link.status != official.ACTIVE:
        return f"Reconnecte {PROVIDERS[link.provider]} pour reprendre les imports."
    if link.provider == "garmin":
        return "Garmin Connect envoie tes données dès que ta montre se synchronise."
    from app.tasks.official_connectors import SYNC_TASKS
    try:
        await asyncio.to_thread(SYNC_TASKS[link.provider].apply_async, args=[link.id, False], retry=False)
    except Exception:
        logger.warning("%s official pull not queued for user %d", PROVIDERS[link.provider], link.user_id, exc_info=True)
        return "La synchronisation n’a pas pu démarrer. Réessaie dans un instant."
    return "Synchronisation lancée."


def _official_sheet(provider: str, user: User) -> bool:
    """Whether this connection signs in through its official flow (app.connectors) in the app's sign-in sheet."""
    from app.connectors import visible_to

    return visible_to(provider, user.id)


async def _disconnect(db: AsyncSession, user: User, provider: str) -> None:
    """As Réglages' « Déconnecter » (/settings/{provider}/disconnect): the data already received stays, except
    COROS's (services.coros_data), Oura's and WHOOP's (services.wearable_data), erased. A watch's official link
    (app.connectors) goes too."""
    if provider == "strava":
        from app.services.strava import disconnect
        if user.has_strava_linked:
            await disconnect(db, user)
        return
    from app.connectors import base as official
    if link := await official.connection_for(db, user.id, provider):
        await official.disconnect(db, link)
    if provider == "coros":  # the COROS contract (art. 9.5): its data goes with the link (services.coros_data)
        from app.services import coros as coros_service
        if conn := await coros_service.connection_for(db, user.id):
            await coros_service.disconnect(db, conn)
        from app.services import coros_data
        await coros_data.erase(db, user.id)
    elif provider in ("oura", "whoop"):  # Oura's agreement §5(f), WHOOP's terms §4
        from app.services import wearable_data
        await wearable_data.erase(db, user.id, provider)


def _serializer():
    from itsdangerous import URLSafeTimedSerializer
    return URLSafeTimedSerializer(settings.SECRET_KEY, salt=TICKET_SALT)


def _ticket(user: User, provider: str) -> str:
    """A one-time ticket that signs the app's sign-in sheet in (its cookies are not the app's WebView's): two
    minutes, one use, void after a password reset. It rides in the link's fragment, never sent to a server log."""
    return _serializer().dumps({"u": user.id, "p": provider, "v": user.session_version or 0,
                                "j": secrets.token_urlsafe(12)})


async def _redeem(db: AsyncSession, ticket: str, provider: str) -> User | None:
    from itsdangerous import BadSignature
    from app.services.auth import counter

    try:
        data = _serializer().loads(ticket, max_age=TICKET_TTL_S)
    except BadSignature:  # expired tickets included (SignatureExpired)
        return None
    if not isinstance(data, dict) or data.get("p") != provider:
        return None
    if (await counter().incr([f"mobile-oauth:{digest(str(data.get('j')))}"], TICKET_TTL_S))[0] != 1:
        return None  # used already
    user = await db.get(User, data.get("u"))
    if user is None or (user.session_version or 0) != data.get("v"):
        return None
    return user


# Garmin, Oura and WHOOP only through their official flow, while it is active
SheetProvider = Literal["coros", "strava", "garmin", "polar", "oura", "whoop", "withings", "wahoo"]


def _sheet_open(provider: str) -> None:
    from app.connectors import ready

    if provider in OFFICIAL_ONLY and not ready(provider):
        raise HTTPException(404)


@router.get("/mobile/oauth/{provider}")
async def oauth_page(request: Request, provider: SheetProvider):
    """The sign-in sheet's first page: posts the ticket of its fragment (a link never logs it)."""
    from app.services.app_return import app_return, with_result
    _sheet_open(provider)
    return page(request, mode="oauth", name=PROVIDERS[provider],
                expired=with_result(app_return(provider), "expired"))


@router.post("/mobile/oauth/{provider}")
async def oauth_start(request: Request, provider: SheetProvider, ticket: str = Form(max_length=512),
                      db: AsyncSession = Depends(get_db)):
    """Sign the sheet in as the ticket's account, then start the provider's own connect, back to the app."""
    from app.dependencies import sign_in
    from app.services.app_return import app_return, with_result

    _sheet_open(provider)
    user = await _redeem(db, ticket, provider)
    if user is None or (provider in OFFICIAL_ONLY and not _official_sheet(provider, user)):
        return RedirectResponse(with_result(app_return(provider), "expired"), status_code=303)
    request.session.clear()
    sign_in(request, user)
    await problems.began(db, user.id, provider, problems.CONFIRM, request.headers.get("user-agent"))
    return RedirectResponse(f"/mobile/oauth/{provider}/confirm", status_code=303)


@router.get("/mobile/oauth/{provider}/confirm")
async def oauth_confirm(request: Request, provider: SheetProvider, user: User = Depends(get_current_user)):
    """The account is shown before the provider's consent, as on the site's connection pages: a ticket link sent
    to someone else cannot quietly attach their COROS or Strava to the sender's account."""
    from app.services import health_consent
    from app.services.app_return import app_return, with_result
    # COROS and Garmin bring health data: without the consent, this page asks for it (its box, then the connect).
    # Garmin only through its official flow (the former login is closed, 4 Dec. 2026).
    _sheet_open(provider)
    if provider in OFFICIAL_ONLY and not _official_sheet(provider, user):
        raise HTTPException(404)
    ask = provider in HEALTH_PROVIDERS and not health_consent.given(user)
    # COROS and Garmin through their official flow while it is active for this account (app.connectors)
    start = ("/auth/strava?next=app" if provider == "strava" else
             f"/connect/{provider}?next=app" if _official_sheet(provider, user) else "/coros/connect?next=app")
    return page(request, mode="oauth-confirm", user=user, provider=provider, name=PROVIDERS[provider], start=start,
                coros_official=provider == "coros" and _official_sheet(provider, user),
                cancel=with_result(app_return(provider), "cancelled"), **(health_consent.texts() if ask else {}))


# ── Coaching › « Mon agenda »: Google Agenda and Outlook, signed in in the app's sheet ─────────────────────────
# Google refuses its sign-in inside a WebView (disallowed_useragent): the app opens these pages in the system's
# sign-in sheet (ASWebAuthenticationSession, Custom Tabs), as COROS and Strava, with the same one-time ticket (its
# provider « agenda-google », « agenda-microsoft »). The sheet closes on paceforge://agenda with the outcome's code.

AgendaProvider = Literal["google", "microsoft"]


def agenda_ticket(user: User, provider: str) -> str:
    return _ticket(user, f"agenda-{provider}")


def _agenda_sheet(provider: str) -> str:
    """The service's name; 404 while its connector is not configured."""
    from app.services import coaching_accounts as accounts

    if not accounts.ready(provider):
        raise HTTPException(404)
    return accounts.NAMES[provider]


@router.get("/mobile/oauth/agenda/{provider}")
async def agenda_oauth_page(request: Request, provider: AgendaProvider):
    """The sheet's first page: posts the ticket of its fragment."""
    from app.services import coaching_accounts as accounts

    return page(request, mode="oauth", name=_agenda_sheet(provider),
                expired=accounts.back_to(provider, "expire", app=True))


@router.post("/mobile/oauth/agenda/{provider}")
async def agenda_oauth_start(request: Request, provider: AgendaProvider, ticket: str = Form(max_length=512),
                             db: AsyncSession = Depends(get_db)):
    """Sign the sheet in as the ticket's account, then the account is shown before the provider's consent."""
    from app import features
    from app.dependencies import sign_in
    from app.services import coaching_accounts as accounts

    _agenda_sheet(provider)
    user = await _redeem(db, ticket, f"agenda-{provider}")
    if user is None or not features.coaching_for(user):
        return RedirectResponse(accounts.back_to(provider, "expire", app=True), status_code=303)
    request.session.clear()
    sign_in(request, user)
    return RedirectResponse(f"/mobile/oauth/agenda/{provider}/confirm", status_code=303)


@router.get("/mobile/oauth/agenda/{provider}/confirm")
async def agenda_oauth_confirm(request: Request, provider: AgendaProvider, user: User = Depends(get_current_user)):
    """Whose agenda it joins, before the provider's consent: a ticket link sent to someone else cannot quietly
    attach their calendar to the sender's account."""
    from app.services import coaching_accounts as accounts

    name = _agenda_sheet(provider)
    return page(request, mode="oauth-confirm", user=user, name=name,
                lead=f"Seules tes heures occupées dans {name}, jamais les titres, seront lues pour le compte PaceForge de",
                start=f"/coaching/agenda/{provider}/connect?app=1",
                cancel=accounts.back_to(provider, "annule", app=True))


def _connect_page(request: Request, user: User, challenge: str, platform: str, error: str | None = None):
    from app.services import health_consent
    # Apple Santé and Health Connect bring health data: the pairing page asks for the consent not given yet
    ask = health_consent.texts() if not health_consent.given(user) else {}
    return templates.TemplateResponse(request, "mobile.html", status_code=400 if error else 200, headers=HEADERS,
                                      context={"mode": "connect", "user": user, "challenge": challenge,
                                               "platform": platform, "csrf": csrf(request), "error": error, **ask})


@router.get("/mobile/connect")
async def connect(request: Request, challenge: str, platform: Platform, user: User = Depends(get_current_user)):
    if not re.fullmatch(r"[a-f0-9]{64}", challenge):
        raise HTTPException(400)
    return _connect_page(request, user, challenge, platform)


@router.post("/mobile/connect")
async def pair(request: Request, challenge: str = Form(), platform: Platform = Form(),
               csrf_token: str = Form(), health_consent: str | None = Form(default=None),
               user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    from app.services import health_consent as consent

    check_csrf(request, csrf_token)
    if not re.fullmatch(r"[a-f0-9]{64}", challenge):
        raise HTTPException(400)
    if not consent.given(user):
        if health_consent != "1":
            return _connect_page(request, user, challenge, platform, error=consent.MISSING)
        consent.record(user)
    now = datetime.now(timezone.utc)
    await db.execute(delete(MobileDevice).where(MobileDevice.user_id == user.id, MobileDevice.expires_at < now))
    count = len((await db.scalars(select(MobileDevice.id).where(MobileDevice.user_id == user.id))).all())
    if count >= 10:
        raise HTTPException(409, "Supprime une ancienne association dans Téléphones associés.")
    code = secrets.token_urlsafe(32)
    db.add(MobileDevice(user_id=user.id, platform=platform, code_hash=digest(code), challenge=challenge,
                       expires_at=now + timedelta(minutes=2)))
    # committed before the code is shown: the phone exchanges it at once, and get_db's own commit runs only once
    # the response is sent (the receipts, tokens and deletions below are committed before answering for the same reason)
    await db.commit()
    return page(request, mode="paired", message={"type": "pair", "challenge": challenge, "code": code})


class Exchange(BaseModel):
    code: str = Field(min_length=43, max_length=128)
    verifier: str = Field(min_length=43, max_length=128)


@router.post("/api/mobile/exchange")
async def exchange(body: Exchange, request: Request, db: AsyncSession = Depends(get_db)):
    # each exchange is a guess at a pairing code: a few an hour per address are plenty for the phones behind it
    if await over_quota("exchange", ip=client_ip(request)):
        raise HTTPException(429, TOO_MANY, headers={"Retry-After": RETRY_AFTER})
    now = datetime.now(timezone.utc)
    token = secrets.token_urlsafe(48)
    # Atomic consume: two concurrent exchanges cannot create two valid credentials.
    row = (await db.execute(update(MobileDevice).where(
        MobileDevice.code_hash == digest(body.code), MobileDevice.challenge == digest(body.verifier),
        MobileDevice.expires_at > now,
    ).values(code_hash=None, challenge=None, token_hash=digest(token), expires_at=now + timedelta(days=180))
       .returning(MobileDevice.user_id))).first()
    if not row:
        raise HTTPException(401, "Association expirée ou invalide.")
    user = await db.get(User, row.user_id)
    await db.commit()
    return JSONResponse({"token": token, "user_id": user.id, "name": user.firstname or "Athlète"}, headers=HEADERS)


def bearer(authorization: str) -> str:
    if not authorization.startswith("Bearer ") or not 7 < len(authorization) <= 200:
        raise HTTPException(401, "Téléphone non associé.")
    return digest(authorization[7:])


async def device(authorization: str = Header(default=""), db: AsyncSession = Depends(get_db)) -> MobileDevice:
    used = bearer(authorization)
    now = datetime.now(timezone.utc)
    row = await db.scalar(select(MobileDevice).where(MobileDevice.token_hash == used))
    previous = False
    if row is not None and row.prev_token_hash is not None and utc(row.expires_at) > now:
        # The phone has stored its rotated token: the previous one stops working.
        row.prev_token_hash = row.prev_expires_at = None
    elif row is None:
        row = await db.scalar(select(MobileDevice).where(MobileDevice.prev_token_hash == used))
        if row is not None and (row.prev_expires_at is None or utc(row.prev_expires_at) <= now):
            row = None
        previous = row is not None
    if row is None or utc(row.expires_at) <= now:
        raise HTTPException(401, "Associe à nouveau ce téléphone.")
    # Sliding expiry: a phone that keeps syncing, including in the background,
    # is never logged out; an unused one still expires 180 days after its last use.
    if utc(row.expires_at) - now < RENEW_BELOW:
        row.expires_at = now + TOKEN_LIFETIME
    if previous:
        # Still in use while the new token is unused (an answer lost on the way, a
        # runtime that kept the old token): its grace slides, within the phone's expiry.
        grace = min(now + PREVIOUS_TOKEN_GRACE, utc(row.expires_at))
        if grace - utc(row.prev_expires_at) >= SEEN_EVERY:
            row.prev_expires_at = grace
    if row.last_seen_at is None or now - utc(row.last_seen_at) >= SEEN_EVERY:
        row.last_seen_at = now
    return row


async def limited(phone: MobileDevice = Depends(device)) -> MobileDevice:
    await limiter.check(phone.id)
    return phone


@router.post("/api/mobile/token")
async def rotate(authorization: str = Header(default=""), phone: MobileDevice = Depends(limited),
                 db: AsyncSession = Depends(get_db)):
    """A new token for this phone (asked in the foreground only).

    The token that asked stays valid while it is still used (7 days after its last
    use), until the new one is first used: a response lost on the way, or a phone
    killed before storing it, keeps working.
    """
    now = datetime.now(timezone.utc)
    token = secrets.token_urlsafe(48)
    phone.prev_token_hash, phone.prev_expires_at = bearer(authorization), now + PREVIOUS_TOKEN_GRACE
    phone.token_hash, phone.expires_at = digest(token), now + TOKEN_LIFETIME
    await db.commit()
    return JSONResponse({"token": token, "user_id": phone.user_id, "expires_at": phone.expires_at.isoformat()},
                        headers=HEADERS)


class Daily(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    date: date
    metric: Literal["weight", "body_fat", "steps", "hr_day", "resp_day"]
    value: float
    unit: str
    sources: list[Annotated[str, StringConstraints(min_length=1, max_length=150)]] = Field(min_length=1, max_length=20)
    measured_at: datetime | None = None

    @model_validator(mode="after")
    def validate_measure(self):
        low, high = LIMITS[self.metric]
        now = datetime.now(timezone.utc)
        if not low <= self.value <= high or self.unit != UNITS[self.metric]:
            raise ValueError("Valeur ou unité invalide.")
        if not now.date()-timedelta(days=90) <= self.date <= now.date()+timedelta(days=1):
            raise ValueError("Date hors de la fenêtre autorisée.")
        if self.metric in ("weight", "body_fat") and self.measured_at is None:
            raise ValueError("Date de mesure requise.")
        if self.measured_at is not None:
            if self.measured_at.tzinfo is None or self.measured_at > now + timedelta(minutes=5):
                raise ValueError("Horodatage invalide.")
            if abs((self.measured_at.date()-self.date).days) > 1:
                raise ValueError("La mesure ne correspond pas au jour importé.")
        if self.metric == "steps" and self.value != int(self.value):
            raise ValueError("Nombre de pas entier requis.")
        return self


class Import(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: list[Daily] = Field(max_length=160)

    @model_validator(mode="after")
    def unique_days(self):
        keys = [(d.date, d.metric) for d in self.days]
        if len(set(keys)) != len(keys):
            raise ValueError("Une valeur par jour et type de mesure.")
        return self


def read_at(value: str | None, now: datetime) -> datetime | None:
    """When the phone read the values it sends (`X-PaceForge-Read-At`), if plausible."""
    if not value or len(value) > 40:
        return None
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None or not now - timedelta(days=1) <= at <= now + timedelta(minutes=5):
        return None
    return at.astimezone(timezone.utc)


async def latest_per_metric(db: AsyncSession, phone: MobileDevice) -> dict:
    """The retained row of each metric's most recent day: one row per metric."""
    scope = (MobileDaily.user_id == phone.user_id, MobileDaily.platform == phone.platform)
    last = select(MobileDaily.metric, func.max(MobileDaily.date).label("day")).where(*scope) \
        .group_by(MobileDaily.metric).subquery()
    rows = await db.scalars(select(MobileDaily).join(last, and_(
        MobileDaily.metric == last.c.metric, MobileDaily.date == last.c.day)).where(*scope))
    return {row.metric: {"date": row.date.isoformat(), "value": row.value,
                         "measured_at": utc(row.measured_at).isoformat() if row.measured_at else None}
            for row in rows}


def daily_upsert(dialect: str, day: Daily, phone: MobileDevice, seen: datetime | None, now: datetime):
    """One day's insert-or-update; a no-op when nothing changed."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    postgres = dialect != "sqlite"
    values = day.model_dump(exclude={"unit"})
    values.update(user_id=phone.user_id, platform=phone.platform, device_id=phone.id, updated_at=now)
    stmt = (pg_insert if postgres else sqlite_insert)(MobileDaily).values(**values)
    new = stmt.excluded
    # The production column is `json` (migration d4a5b6c7d8e9), which has no equality
    # operator on PostgreSQL: compare the sources as jsonb there.
    sources = ((cast(MobileDaily.sources, JSONB), cast(new.sources, JSONB)) if postgres
               else (MobileDaily.sources, new.sources))
    # Identical re-sends (every background run) change nothing: no updated_at,
    # receipt count or Santé data version bump.
    changed = or_(MobileDaily.value.is_distinct_from(new.value), sources[0].is_distinct_from(sources[1]),
                  MobileDaily.measured_at.is_distinct_from(new.measured_at))
    if day.metric in ("weight", "body_fat"):
        # An older snapshot must not replace a later weigh-in: not from another
        # device, nor from a delayed request. The same phone may replace its own
        # day when it read Santé after that row was stored: the later weigh-in
        # was deleted there, and the day's previous one is now its latest.
        ordered = MobileDaily.measured_at.is_(None) | (new.measured_at >= MobileDaily.measured_at)
        if seen is not None:
            ordered = ordered | ((MobileDaily.device_id == phone.id) & (MobileDaily.updated_at <= seen))
        changed = changed & ordered
    return stmt.on_conflict_do_update(
        index_elements=["user_id", "platform", "date", "metric"],
        set_={key: getattr(new, key) for key in ("value", "sources", "measured_at", "device_id", "updated_at")},
        where=changed,
    ).returning(MobileDaily)


# An upload, in this order: the token's form (401 before anything is read); the
# raw body, capped (413), with no connection held while a slow phone sends it;
# the token and the request budget, checked in a short session released at once;
# then the parse (off the event loop), and the writes in the request's session.
# A body is never parsed for an unknown phone, and a revoked phone always gets 401.
async def phone_token(authorization: str = Header(default="")) -> str:
    return bearer(authorization)


async def daily_bytes(request: Request, _: str = Depends(phone_token)) -> bytes:
    return await capped_body(request, MAX_DAILY_BYTES)


async def night_bytes(request: Request, _: str = Depends(phone_token)) -> bytes:
    return await capped_body(request, MAX_NIGHT_BYTES)


async def uploader(request: Request, authorization: str = Header(default=""), db: AsyncSession = Depends(get_db),
                   auth: AsyncSession = Depends(get_db, use_cache=False)) -> MobileDevice:
    """The phone behind an upload, looked up and budgeted in a session of its own, with its account's consent to
    health data (request.state.health_consent: refused_without_consent).

    That session is committed at once (sliding expiry, retired previous token), so
    its connection is back in the pool before the body is parsed. The request's
    session is declared first: FastAPI caches the first `get_db` it solves. When
    both are one session (the tests share theirs), it is left to the request.
    """
    from app.services import health_consent

    phone = await device(authorization, auth)
    await limiter.check(phone.id)
    request.state.health_consent = await health_consent.allowed(auth, phone.user_id)
    if auth is not db:
        await auth.commit()
    return phone


async def synced(db: AsyncSession, phone: MobileDevice, now: datetime) -> None:
    # In the request's session: the phone was read in the token check's.
    await db.execute(update(MobileDevice).where(MobileDevice.id == phone.id)
                     .values(last_sync_at=now))


def parse_night(raw: bytes) -> tuple[AppleNight, list]:
    packet = validated(AppleNight, raw)
    try:
        return packet, apple_nights.reduce_night(packet)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def refused_without_consent(request: Request, phone: MobileDevice) -> JSONResponse | None:
    """A push of an account without the consent to health data (read by `uploader`): 403 before its body is
    parsed, nothing stored. The app (mobile/src/sync.ts, api.ts) then keeps what it read: nothing is marked sent,
    Health Connect's change tokens do not move, the nights are read again, the phone stays paired (a 401 would ask
    to pair it again, a 2xx would count the data as received); its next run after the consent sends it all. `code`
    is for the app."""
    from app.services import health_consent

    if getattr(request.state, "health_consent", False):
        return None
    logger.info("Phone push of user %d refused: no consent to health data", phone.user_id)
    return JSONResponse(health_consent.PHONE_REFUSED, status_code=403, headers=HEADERS)


@router.post("/api/mobile/daily")
async def ingest(request: Request, raw: bytes = Depends(daily_bytes), phone: MobileDevice = Depends(uploader),
                 db: AsyncSession = Depends(get_db), x_paceforge_read_at: str | None = Header(default=None)):
    if refused := refused_without_consent(request, phone):
        return refused
    body = await asyncio.to_thread(validated, Import, raw)
    now = datetime.now(timezone.utc)
    seen = read_at(x_paceforge_read_at, now)
    received = 0
    for day in body.days:
        result = await db.scalars(daily_upsert(db.bind.dialect.name, day, phone, seen, now),
                                  execution_options={"populate_existing": True})
        received += len(result.all())
    if received:
        await synced(db, phone, now)
    await db.commit()  # a receipt the phone trusts: it never sends these days again
    # A receipt describes what the server retained, including a later weigh-in
    # already sent by another phone. An ignored old snapshot is not an update.
    return JSONResponse({"received": received, "skipped": len(body.days) - received,
                         "checked_at": now.isoformat(), "latest": await latest_per_metric(db, phone)},
                        headers=HEADERS)


@router.post("/api/mobile/nights")
async def ingest_night(request: Request, raw: bytes = Depends(night_bytes), phone: MobileDevice = Depends(uploader),
                       db: AsyncSession = Depends(get_db)):
    if refused := refused_without_consent(request, phone):
        return refused
    # Up to ~25 000 validated objects, then quadratic overlap checks: off the event loop.
    packet, rows = await asyncio.to_thread(parse_night, raw)
    if packet.hrv_sdnn if phone.platform == "android" else packet.hrv_rmssd:
        raise HTTPException(422, "Mesure de VFC inattendue pour ce téléphone.")
    received = await apple_nights.ingest(db, phone.user_id, packet, rows, phone.platform)
    now = datetime.now(timezone.utc)
    if received:
        await synced(db, phone, now)
    await db.commit()  # a receipt the phone trusts: it never sends this night again
    return {"received": received, "checked_at": now.isoformat()}


@router.delete("/api/mobile/device")
async def disconnect(phone: MobileDevice = Depends(device), db: AsyncSession = Depends(get_db)):
    await db.delete(phone)
    await db.commit()
    return {"disconnected": True}


@router.get("/mobile/devices")
async def devices(request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    phones = (await db.scalars(select(MobileDevice).where(MobileDevice.user_id == user.id,
              MobileDevice.token_hash.is_not(None)).order_by(MobileDevice.created_at.desc()))).all()
    return page(request, mode="devices", user=user, phones=phones, csrf=csrf(request))


@router.post("/mobile/devices/revoke")
async def revoke(request: Request, device_id: int = Form(), csrf_token: str = Form(),
                 user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    check_csrf(request, csrf_token)
    await db.execute(delete(MobileDevice).where(MobileDevice.user_id == user.id, MobileDevice.id == device_id))
    await db.commit()  # gone before the list it redirects to is read
    return RedirectResponse("/mobile/devices", status_code=303)


@router.post("/mobile/data/delete")
async def erase(request: Request, csrf_token: str = Form(), user: User = Depends(get_current_user),
                db: AsyncSession = Depends(get_db)):
    check_csrf(request, csrf_token)
    await db.execute(delete(MobileDaily).where(MobileDaily.user_id == user.id))
    await db.execute(delete(HealthMetric).where(HealthMetric.user_id == user.id,
                     or_(*(HealthMetric.source.startswith(p) for p in apple_nights.PREFIXES.values()))))
    await db.execute(delete(MobileDevice).where(MobileDevice.user_id == user.id))
    await db.commit()
    return RedirectResponse("/mobile/devices", status_code=303)
