"""Oura API v2: the ring's nights, announced by Oura's webhook once the athlete's Oura app has synced the ring, and
read back after connecting and twice a day (docs/official-connectors.md says what is verified and what is assumed).
Read only: nothing is ever written to Oura. Health data only (no activity is read): the consent to health data
before connecting, and the data erased when the link goes (services/wearable_data: the Oura agreement, §5(f)).

What Oura publishes (its OpenAPI specification 1.43, cloud.ouraring.com/v2/static/json/openapi-1.43.json, and
cloud.ouraring.com/docs/authentication, read 16 Dec 2026): OAuth 2.0 authorization code at
cloud.ouraring.com/oauth/authorize (response_type=code, client_id, redirect_uri, scope, state; PKCE S256
« recommended »), the code exchanged at api.ouraring.com/oauth/token (form, the client's id and secret), the refresh
token single use (« invalidated after being used »: rotation, committed at once by base.access_token), the token
revoked at api.ouraring.com/oauth/revoke?access_token=…; the athlete's id at GET /v2/usercollection/personal_info
(« no scopes are required » for it), which also holds the profile's weight and height (scope `personal`). Every
request carries a User-Agent (base.http_client). Scopes asked: `daily personal` (the nights; the weight).
GET /v2/usercollection/sleep?start_date&end_date[&next_token] → {data, next_token}: the sleep periods, several a day,
each with bedtime_start, bedtime_end (local time, its offset written), day, type (long_sleep: the night; sleep and
late_nap: a nap; deleted, rest: dropped), time_in_bed, total_sleep_duration, deep_sleep_duration,
light_sleep_duration, rem_sleep_duration, awake_time (seconds), average_breath (breaths a minute), lowest_heart_rate,
average_heart_rate (Oura's « ecore » values), heart_rate and hrv (samples: {interval s, items, timestamp}),
sleep_phase_5_min (one character per 5 minutes: 1 deep, 2 light, 3 REM, 4 awake). The webhook: subscriptions made by
the client (python -m app.connectors.oura create-webhooks), renewed before they lapse (the hourly round); Oura checks
the callback with a GET (verification_token, challenge → {"challenge"}), then POSTs {event_type, data_type,
object_id, event_time, user_id}, signed: x-oura-signature, the upper-case hex HMAC-SHA256 of x-oura-timestamp + the
body with the client secret.
ASSUMED until checked against a real night of the owner's ring: the hrv samples are RMSSD in milliseconds (the
specification says « heart rate variability samples »; Oura's white paper says its HRV is RMSSD), the 5-minute
phases start at bedtime_start, the profile's weight is in kilograms, the webhook's user_id is personal_info's id,
the signed body is the raw body as sent (the documentation's example signs JSON.stringify(body): the compact form is
accepted too), the timestamp in seconds (milliseconds read too), the revocation a GET.

Mapping (source « Oura », details.via = VIA), as Garmin's official link writes its nights (garmin_connect):
- the night (long_sleep; the longest when there are two) named by its wake-up day: its window on the local clock,
  minutes asleep, stage minutes, the 5-minute phases as the hypnogram's intervals (HealthSample);
- PaceForge's nightly HRV, exp(mean ln RMSSD) of the hrv samples inside the asleep phases (health.HRV_METHOD), and
  the night's heart rate, the mean of the heart-rate samples selected the same way (« points »), 12 readings at least
  each; Oura's own average_hrv and lowest_heart_rate are not read as PaceForge's (another method);
- the respiration: average_breath, Oura's average of the night (method OURA_RESP);
- the naps (sleep, late_nap), summed per day they end (health.nap_daily's guards);
- the profile's weight, written when it changes, dated the day it is read, without a measurement time (the API gives
  none: never ranked above a dated weigh-in). The height has no place in PaceForge: not read.
No Oura score (readiness, sleep score, contributors) is read: brand scores, and the agreement's §4(a)(xi).
"""
import hashlib
import hmac
import json
import logging
import math
import re
import statistics
import sys
import time as clock
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urlencode

import httpx

from app.config import settings
from app.connectors import base
from app.services.health import (
    HRV_METHOD,
    STAGES_READ,
    Daily,
    Sample,
    drop_stale_intervals,
    iso_min,
    nap_daily,
    store_daily,
    store_samples,
)
from app.services.night_measurements import FILTER_READ, select_readings

logger = logging.getLogger(__name__)

PROVIDER, NAME, SOURCE = "oura", "Oura", "Oura"
VIA = "oura_api_v2"
PKCE = True  # Oura: « Recommended »
HEALTH = True  # nights: the consent to health data before connecting
BACKFILL = True  # the last BACKFILL_DAYS nights read right after connecting (in the worker)
CONNECTED = "Oura connecté. Tes 30 dernières nuits arrivent, puis chaque nuit après la synchro de ta bague."
SCOPES = "daily personal"
REFRESH_MARGIN = timedelta(minutes=10)
EXPIRED = "La connexion à Oura a expiré ou a été retirée : reconnecte-toi."
OURA_RESP = "oura_sleep_average"

API_PATHS = {
    "personal_info": "/v2/usercollection/personal_info",
    "sleep": "/v2/usercollection/sleep",
    "subscriptions": "/v2/webhook/subscription",
    "revoke": "/oauth/revoke",
}
BACKFILL_DAYS = 30  # Oura's documentation sets no limit: a month of nights, one request per page
RECENT_DAYS = 3  # what a pull or a push reads again (a night edited in the app the days after)
PUSH_DAYS_MAX = 60  # how far back a push's night may move the read (never more)
SYNC_EVERY = timedelta(hours=12)  # the webhook announces each night; the pull catches a missed one
CLAIM_TTL = timedelta(minutes=15)
PAGES_MAX = 20
OBJECT_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
NIGHT_TYPES = ("long_sleep",)
NAP_TYPES = ("sleep", "late_nap")
MIN_READINGS = 12  # as Garmin's (garmin_connect.MIN_READINGS)
WEBHOOK_EVENTS = ("create", "update", "delete")
WEBHOOK_DATA = ("sleep",)
RENEW_WITHIN = timedelta(days=14)


def urls() -> dict[str, str]:
    api = settings.OURA_API_BASE_URL.rstrip("/")
    defaults = {"authorize": settings.OURA_AUTHORIZE_URL, "token": settings.OURA_TOKEN_URL,
                **{key: api + path for key, path in API_PATHS.items()}}
    return base.endpoints(defaults, settings.OURA_URLS)


# ── OAuth ───────────────────────────────────────────────────────────────────

def authorize_url(state: str, challenge: str | None = None) -> str:
    params = {"response_type": "code", "client_id": settings.OURA_CLIENT_ID, "redirect_uri": base.redirect_uri(PROVIDER),
              "scope": SCOPES, "state": state}
    if challenge:
        params.update({"code_challenge": challenge, "code_challenge_method": "S256"})
    url = urls()["authorize"]
    return url + ("&" if "?" in url else "?") + urlencode(params, quote_via=quote)


async def exchange(client: httpx.AsyncClient, code: str, verifier: str | None = None) -> dict:
    data = {"grant_type": "authorization_code", "code": code, "redirect_uri": base.redirect_uri(PROVIDER),
            "client_id": settings.OURA_CLIENT_ID, "client_secret": settings.OURA_CLIENT_SECRET}
    if verifier:
        data["code_verifier"] = verifier
    return await base.token_request(client, urls()["token"], data)


async def refresh(client: httpx.AsyncClient, refresh_token: str, current: str | None = None) -> dict:
    """A new pair (Oura's refresh token is single use: committed at once by base.access_token)."""
    return await base.token_request(client, urls()["token"], {
        "grant_type": "refresh_token", "refresh_token": refresh_token,
        "client_id": settings.OURA_CLIENT_ID, "client_secret": settings.OURA_CLIENT_SECRET})


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"}


async def identify(client: httpx.AsyncClient, tokens: dict,
                   account_id: int | None = None) -> tuple[str | None, str | None]:
    """(Oura user id, the scopes granted): the id read at personal_info (what the webhook names)."""
    r = await client.get(urls()["personal_info"], headers=_bearer(str(tokens["access_token"])))
    if r.status_code != 200:
        return None, None
    try:
        uid = r.json().get("id")
    except (ValueError, AttributeError):
        return None, None
    scope = tokens.get("scope")
    return (str(uid)[:128] if uid not in (None, "") else None), (str(scope) if scope else SCOPES)


async def deregister(client: httpx.AsyncClient, conn, token: str) -> None:
    """PaceForge's access revoked at Oura (its revoke endpoint, the access token in the query)."""
    r = await client.get(urls()["revoke"], params={"access_token": token}, headers={"Accept": "application/json"})
    if r.status_code not in (200, 202, 204):
        logger.info("Oura token revocation answered %s", r.status_code)


PERMISSION_LABELS = {"daily": "nuits", "personal": "poids"}


def missing_permissions(scopes: str | None) -> list[str]:
    """What the athlete did not grant of what PaceForge reads (Oura lets each data type be shared or not)."""
    if not scopes:
        return []
    granted = set(scopes.split())
    return [label for scope, label in PERMISSION_LABELS.items() if scope not in granted]


# ── the webhook ─────────────────────────────────────────────────────────────

SIGNATURE_HEADER, TIMESTAMP_HEADER = "x-oura-signature", "x-oura-timestamp"
FRESH_S = 2 * 3600  # Oura retries « for about an hour »: a signed push older than this is a replay


class PayloadError(ValueError):
    pass


def verification_ok(token: str | None) -> bool:
    """The GET Oura makes when a subscription is created: its verification_token against
    OURA_WEBHOOK_VERIFICATION_TOKEN (constant time); none configured refuses all."""
    expected = settings.OURA_WEBHOOK_VERIFICATION_TOKEN.strip()
    if not expected or not token:
        return False
    return hmac.compare_digest(token.strip().encode(), expected.encode())


def _stamp_s(value: str | None) -> float | None:
    try:
        t = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(t) or t <= 0:
        return None
    return t / 1000 if t > 1e11 else t  # milliseconds read too


def signature_ok(raw: bytes, signature: str | None, timestamp: str | None, now: float | None = None) -> bool:
    """x-oura-signature against HMAC-SHA256(client secret, x-oura-timestamp + body), upper-case hex (constant
    time), the body as sent or in its compact JSON form (what the documentation's example signs); a timestamp older
    or later than FRESH_S is refused (a replay)."""
    secret = settings.OURA_CLIENT_SECRET.strip()
    stamp = _stamp_s(timestamp)
    if not secret or not signature or stamp is None:
        return False
    if abs((now if now is not None else clock.time()) - stamp) > FRESH_S:
        return False
    bodies = [raw]
    try:
        compact = json.dumps(json.loads(raw), separators=(",", ":"), ensure_ascii=False).encode()
        if compact != raw:
            bodies.append(compact)
    except (ValueError, UnicodeDecodeError):
        pass
    given = signature.strip().upper().encode()
    ok = False
    for body in bodies:
        expected = hmac.new(secret.encode(), str(timestamp).strip().encode() + body, hashlib.sha256).hexdigest()
        ok |= hmac.compare_digest(given, expected.upper().encode())
    return ok


def parse_push(body) -> dict:
    """{event_type, data_type, user_id, object_id} of a push; PayloadError when it is not an Oura event."""
    if not isinstance(body, dict) or not isinstance(body.get("event_type"), str) \
            or not isinstance(body.get("data_type"), str):
        raise PayloadError("not an event")
    uid, oid = body.get("user_id"), body.get("object_id")
    if uid in (None, "") or (oid is not None and not OBJECT_ID.fullmatch(str(oid))):
        raise PayloadError("no user or a bad object id")
    return {"event_type": body["event_type"], "data_type": body["data_type"], "user_id": str(uid),
            "object_id": str(oid) if oid is not None else None}


# ── periods → nights ────────────────────────────────────────────────────────

def _f(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _local(value) -> tuple[datetime, int] | None:
    """An Oura local time (ISO 8601 with its offset) → (the wall clock, naive; minutes east of UTC)."""
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    off = t.utcoffset()
    if off is None or abs(off) > timedelta(hours=15):
        return None
    return t.replace(tzinfo=None), round(off.total_seconds() / 60)


def period(rec: dict) -> dict | None:
    """One sleep period's window and kind; None when unreadable."""
    a, b = _local(rec.get("bedtime_start")), _local(rec.get("bedtime_end"))
    if a is None or b is None or not timedelta(0) < b[0] - a[0] <= timedelta(hours=16):
        return None
    return {"id": str(rec.get("id") or ""), "type": str(rec.get("type") or ""), "start": a[0], "end": b[0],
            "tz": b[1], "rec": rec}


_PHASES = {"1": "deep", "2": "core", "3": "rem", "4": "awake"}


def intervals(p: dict) -> list[tuple[str, datetime, datetime]]:
    """The 5-minute phases (ASSUMED from bedtime_start) as stage intervals, consecutive ones joined, cut at the
    window's end."""
    out: list[tuple[str, datetime, datetime]] = []
    phases = p["rec"].get("sleep_phase_5_min")
    if not isinstance(phases, str):
        return out
    for i, ch in enumerate(phases):
        kind = _PHASES.get(ch)
        if kind is None:
            continue
        a = p["start"] + timedelta(minutes=5 * i)
        b = min(a + timedelta(minutes=5), p["end"])
        if b <= a:
            break
        if out and out[-1][0] == kind and out[-1][2] == a:
            out[-1] = (kind, out[-1][1], b)
        else:
            out.append((kind, a, b))
    return out


def readings(sample, lo: float, hi: float) -> list[tuple[datetime, float]]:
    """{interval, items, timestamp} → [(local time, value)], the missing and implausible items out."""
    if not isinstance(sample, dict):
        return []
    start, step = _local(sample.get("timestamp")), _f(sample.get("interval"))
    items = sample.get("items")
    if start is None or not step or step <= 0 or not isinstance(items, list):
        return []
    out = []
    for i, v in enumerate(items):
        value = _f(v)
        if value is not None and lo <= value <= hi:
            out.append((start[0] + timedelta(seconds=step * i), value))
    return out


def _minutes(rec: dict, key: str) -> int | None:
    v = _f(rec.get(key))
    return round(v / 60) if v is not None and v >= 0 else None


def night_rows(p: dict) -> tuple[list[Daily], list[Sample]]:
    """The night's rows (sleep, hrv, hr_night, resp_night) and its stage intervals."""
    rec, day = p["rec"], p["end"].date()
    stages = intervals(p)
    samples = [Sample("sleep", k, a, b, round((b - a).total_seconds() / 60, 2), SOURCE) for k, a, b in stages]
    out: list[Daily] = []
    asleep = _minutes(rec, "total_sleep_duration")
    if asleep is None or not 1 <= asleep <= 16 * 60:
        return out, []
    in_bed = _minutes(rec, "time_in_bed")
    det = {"main_start": iso_min(p["start"]), "main_end": iso_min(p["end"]),
           "period": in_bed if in_bed else round((p["end"] - p["start"]).total_seconds() / 60),
           "bedtime": p["start"].strftime("%H:%M"), "wake": p["end"].strftime("%H:%M"), "timeline": bool(samples),
           "tz": p["tz"], STAGES_READ: True, FILTER_READ: True, "via": VIA}
    st = {k: _minutes(rec, key) for k, key in (("deep", "deep_sleep_duration"), ("light", "light_sleep_duration"),
                                                ("rem", "rem_sleep_duration"), ("awake", "awake_time"))}
    if all(st[k] is not None for k in ("deep", "light", "rem")) and (st["deep"] or 0) + (st["light"] or 0) + (
            st["rem"] or 0):
        det["stages"] = {"deep": st["deep"], "light": st["light"], "rem": st["rem"], "awake": st["awake"] or 0}
    out.append(Daily("sleep", day, asleep, det))
    hrv, scope = select_readings(readings(rec.get("hrv"), 5, 300), p["start"], p["end"], stages)
    if len(hrv) >= MIN_READINGS:
        out.append(Daily("hrv", day, round(math.exp(statistics.fmean(math.log(v) for v in hrv)), 1),
                         {"n": len(hrv), "tz": p["tz"], "method": HRV_METHOD, "statistic": "rmssd", **scope,
                          "via": VIA}))
    hr, scope = select_readings(readings(rec.get("heart_rate"), 25, 200), p["start"], p["end"], stages)
    if len(hr) >= MIN_READINGS and 25 <= (mean := statistics.fmean(hr)) <= 120:
        out.append(Daily("hr_night", day, round(mean, 1),
                         {"min": min(hr), "max": max(hr), "n": len(hr), "method": "points", "nap_day": False,
                          **scope, "partial": False, "via": VIA}))
    breath = _f(rec.get("average_breath"))
    if breath is not None and 4 <= breath <= 40:
        out.append(Daily("resp_night", day, round(breath, 1), {"method": OURA_RESP, "via": VIA}))
    return out, samples


def nights(records: list[dict]) -> tuple[list[Daily], list[Sample], dict[date, tuple[datetime, datetime]]]:
    """Every row the periods make: one night per wake-up day, the naps of each day, the stage intervals."""
    periods = [p for rec in records if isinstance(rec, dict) and (p := period(rec)) is not None]
    mains: dict[date, dict] = {}
    for p in periods:
        if p["type"] in NIGHT_TYPES:
            d = p["end"].date()
            if d not in mains or (_f(p["rec"].get("total_sleep_duration")) or 0) > (
                    _f(mains[d]["rec"].get("total_sleep_duration")) or 0):
                mains[d] = p
    rows: list[Daily] = []
    samples: list[Sample] = []
    windows: dict[date, tuple[datetime, datetime]] = {}
    for d, p in sorted(mains.items()):
        r, s = night_rows(p)
        if r:
            rows += r
            samples += s
            windows[d] = (p["start"], p["end"])
    naps: dict[date, list[dict]] = {}
    for p in periods:
        if p["type"] in NAP_TYPES:
            naps.setdefault(p["end"].date(), []).append(p)
    for d, ps in sorted(naps.items()):
        asleep = sum(_f(p["rec"].get("total_sleep_duration")) or 0 for p in ps) / 60
        row = nap_daily(d, round(asleep), None, [(p["start"], p["end"]) for p in ps], windows.get(d))
        if row:
            row.details = {**(row.details or {}), "via": VIA}
            rows.append(row)
    return rows, samples, windows


NIGHT_METRICS = ("sleep", "nap", "hrv", "hr_night", "resp_night")


async def store_nights(db, conn, records: list[dict], lo: date, hi: date) -> dict:
    """The periods read for the days lo → hi stored (a row of those days Oura no longer gives goes:
    health.store_daily's `covered`), their intervals replaced."""
    rows, samples, windows = nights(records)
    days = {lo + timedelta(days=i) for i in range((hi - lo).days + 1)}
    rows = [r for r in rows if r.day in days]
    samples = [s for s in samples if s.end.date() in days or s.start.date() in days]
    result = await store_daily(db, conn.user_id, rows, SOURCE, covered={m: days for m in NIGHT_METRICS})
    if result.get("no_consent"):
        return result
    await store_samples(db, conn.user_id, samples)
    await drop_stale_intervals(db, conn.user_id, SOURCE, {d: w for d, w in windows.items() if d in days}, samples)
    return result


async def store_weight(db, conn, info: dict) -> dict:
    from app.services.wearable_data import profile_weight

    return await profile_weight(db, conn.user_id, SOURCE, _f(info.get("weight")), VIA)


# ── reading Oura ────────────────────────────────────────────────────────────

class Unauthorized(Exception):
    pass


async def _get(client: httpx.AsyncClient, url: str, token: str, params: dict | None = None):
    r = await client.get(url, params=params, headers=_bearer(token))
    if r.status_code == 401:
        raise Unauthorized()
    if r.status_code == 404:
        return None
    if r.status_code == 403:
        raise base.ConnectorError("Oura refuse l’accès à tes nuits : vérifie ton abonnement Oura et ce que tu "
                                  "partages avec PaceForge.")
    if r.status_code == 429:
        raise base.ConnectorError("Oura limite les requêtes pour l’instant : nouvel essai plus tard.")
    if r.status_code >= 400:
        raise base.ConnectorError(f"Oura ne répond pas pour l’instant (erreur {r.status_code}).")
    try:
        return r.json()
    except ValueError as e:
        raise base.ConnectorError("Oura a renvoyé une réponse illisible.") from e


class Reader:
    """Calls with the link's token, refreshed once on a 401 (then: reconnect)."""

    def __init__(self, db, conn, client: httpx.AsyncClient):
        self.db, self.conn, self.client = db, conn, client
        self.token: str | None = None

    async def get(self, url: str, params: dict | None = None):
        token = self.token or await base.access_token(self.db, self.conn, self.client)
        self.token = token
        try:
            return await _get(self.client, url, token, params)
        except Unauthorized:
            token = self.token = await base.access_token(self.db, self.conn, self.client, rejected=token)
            try:
                return await _get(self.client, url, token, params)
            except Unauthorized:
                raise await base.mark_reauth(self.db, self.conn, EXPIRED) from None

    async def periods(self, lo: date, hi: date) -> list[dict]:
        """The sleep periods Oura files under the days lo-1 → hi+1 (a night's day is Oura's own)."""
        out: list[dict] = []
        params = {"start_date": (lo - timedelta(days=1)).isoformat(), "end_date": (hi + timedelta(days=1)).isoformat()}
        for _ in range(PAGES_MAX):
            body = await self.get(urls()["sleep"], params)
            if not isinstance(body, dict):
                break
            out += [r for r in body.get("data") or [] if isinstance(r, dict)]
            token = body.get("next_token")
            if not token:
                break
            params = {**params, "next_token": str(token)}
        return out


def _today() -> date:
    return datetime.now(timezone.utc).date()


async def sync(db, conn, *, backfill: bool = False, lo: date | None = None) -> dict:
    """Read the nights of the last days (BACKFILL_DAYS right after connecting) and the profile's weight."""
    hi = _today() + timedelta(days=1)
    lo = lo or hi - timedelta(days=(BACKFILL_DAYS if backfill else RECENT_DAYS))
    async with base.http_client() as client:
        reader = Reader(db, conn, client)
        records = await reader.periods(lo, hi)
        result = {"nights": await store_nights(db, conn, records, lo, hi)}
        if not result["nights"].get("no_consent") and "personal" in (conn.scopes or SCOPES).split():
            info = await reader.get(urls()["personal_info"])
            if isinstance(info, dict):
                result["weight"] = await store_weight(db, conn, info)
    return result


async def process_push(db, conn, items: list[dict]) -> dict:
    """A push's events for one link: the night it names read (its day), then the days from it to today read again
    (a deletion: the last days; the rows Oura no longer gives go)."""
    today = _today()
    lo = today - timedelta(days=RECENT_DAYS)
    async with base.http_client() as client:
        reader = Reader(db, conn, client)
        for item in items:
            oid = str(item.get("object_id") or "")
            if item.get("event_type") == "delete" or not OBJECT_ID.fullmatch(oid):
                continue
            rec = await reader.get(f"{urls()['sleep']}/{quote(oid, safe='')}")
            p = period(rec) if isinstance(rec, dict) else None
            if p is not None:
                lo = max(min(lo, p["end"].date()), today - timedelta(days=PUSH_DAYS_MAX))
        records = await reader.periods(lo, today + timedelta(days=1))
        result = await store_nights(db, conn, records, lo, today + timedelta(days=1))
    conn.last_push_at = datetime.now(timezone.utc)
    return result


async def run_sync(db, conn, *, backfill: bool = False) -> dict | None:
    """Claim, pull, record how it went (a plain French error shown in Réglages). None when another worker holds it,
    or the link is paused (to reconnect, its tokens unreadable)."""
    if conn.status != base.ACTIVE or not base.tokens_readable(conn) or not await base.claim(db, conn, CLAIM_TTL):
        return None
    try:
        result = await sync(db, conn, backfill=backfill)
        conn.last_sync_at = datetime.now(timezone.utc)
        conn.last_error = None
        outcome = {"ok": True, "result": result}
    except base.ConnectorAuthError as e:
        outcome = {"ok": False, "error": str(e)}
    except base.ConnectorKeyError as e:
        await db.rollback()
        outcome = {"ok": False, "error": str(e)}
    except (base.ConnectorError, httpx.HTTPError) as e:
        logger.warning("Oura official pull failed for user %d: %r", conn.user_id, e)
        await db.rollback()
        conn.last_error = str(e) if isinstance(e, base.ConnectorError) else "Oura ne répond pas pour l’instant."
        outcome = {"ok": False, "error": conn.last_error}
    conn.sync_claimed_at = None
    await db.commit()
    return outcome


# ── the client's webhook subscriptions (the owner, once; renewed by the round) ──

def webhook_url() -> str:
    return settings.BASE_URL.rstrip("/") + "/webhook/oura"


def _client_headers() -> dict:
    return {"x-client-id": settings.OURA_CLIENT_ID, "x-client-secret": settings.OURA_CLIENT_SECRET,
            "Accept": "application/json"}


async def list_webhooks(client: httpx.AsyncClient) -> list[dict]:
    r = await client.get(urls()["subscriptions"], headers=_client_headers())
    if r.status_code != 200:
        raise base.ConnectorError(f"Oura ne répond pas pour l’instant (erreur {r.status_code}).")
    body = r.json()
    return [s for s in body if isinstance(s, dict)] if isinstance(body, list) else []


async def create_webhooks(url: str | None = None) -> list[dict]:
    """One subscription per event of the sleep data type (create, update, delete), the ones already there kept.
    Oura checks the callback (GET, OURA_WEBHOOK_VERIFICATION_TOKEN) before it answers."""
    if not settings.OURA_WEBHOOK_VERIFICATION_TOKEN.strip():
        raise base.ConnectorError("OURA_WEBHOOK_VERIFICATION_TOKEN must be set first.")
    url = url or webhook_url()
    async with base.http_client() as client:
        have = {(s.get("event_type"), s.get("data_type")) for s in await list_webhooks(client)
                if s.get("callback_url") == url}
        made = []
        for data_type in WEBHOOK_DATA:
            for event in WEBHOOK_EVENTS:
                if (event, data_type) in have:
                    continue
                r = await client.post(urls()["subscriptions"], headers=_client_headers(), json={
                    "callback_url": url, "verification_token": settings.OURA_WEBHOOK_VERIFICATION_TOKEN.strip(),
                    "event_type": event, "data_type": data_type})
                if r.status_code not in (200, 201):
                    raise base.ConnectorError(f"Oura a refusé l’abonnement {event}/{data_type} "
                                              f"(erreur {r.status_code}).")
                made.append(r.json())
    return made


def _expires(sub: dict) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(sub.get("expiration_time")).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


async def renew_webhooks(now: datetime | None = None) -> int:
    """The client's subscriptions that lapse within RENEW_WITHIN renewed (one GET when none is due). How many."""
    now = now or datetime.now(timezone.utc)
    n = 0
    async with base.http_client() as client:
        for sub in await list_webhooks(client):
            exp = _expires(sub)
            if sub.get("id") and exp is not None and exp - now < RENEW_WITHIN:
                r = await client.put(f"{urls()['subscriptions']}/renew/{quote(str(sub['id']), safe='')}",
                                     headers=_client_headers())
                if r.status_code in (200, 201):
                    n += 1
                else:
                    logger.warning("Oura webhook subscription %s not renewed (%s)", sub["id"], r.status_code)
    return n


def main(argv: list[str]) -> int:
    """python -m app.connectors.oura create-webhooks [url] | show-webhooks | renew-webhooks (the owner: the client's
    credentials and OURA_WEBHOOK_VERIFICATION_TOKEN must be set, the web app serving /webhook/oura)."""
    import asyncio

    if not (settings.OURA_CLIENT_ID.strip() and settings.OURA_CLIENT_SECRET.strip()):
        print("OURA_CLIENT_ID and OURA_CLIENT_SECRET must be set.", file=sys.stderr)
        return 2
    if argv[:1] == ["create-webhooks"]:
        print(json.dumps(asyncio.run(create_webhooks(argv[1] if len(argv) > 1 else None)), indent=2))
        return 0
    if argv[:1] == ["show-webhooks"]:
        async def show():
            async with base.http_client() as client:
                return await list_webhooks(client)
        print(json.dumps(asyncio.run(show()), indent=2))
        return 0
    if argv[:1] == ["renew-webhooks"]:
        print(asyncio.run(renew_webhooks()))
        return 0
    print("usage: python -m app.connectors.oura create-webhooks [url] | show-webhooks | renew-webhooks",
          file=sys.stderr)
    return 2


if __name__ == "__main__":  # pragma: no cover - an owner's command
    sys.exit(main(sys.argv[1:]))
