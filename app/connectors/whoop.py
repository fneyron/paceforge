"""WHOOP API v2: the strap's sleeps and recoveries, announced by WHOOP's webhook and read back after connecting and
twice a day (docs/official-connectors.md says what is verified and what is assumed). Read only: nothing is ever
written to WHOOP. Health data only (no workout is read): the consent to health data before connecting, and the data
erased when the link goes (services/wearable_data: WHOOP's API Terms of Use, §4).

What WHOOP publishes (developer.whoop.com: « OAuth 2.0 », « Webhooks », « Pagination », « API Rate Limiting », and
its OpenAPI specification, api.prod.whoop.com/developer/doc/openapi.json, read 16 Dec 2026): OAuth 2.0 authorization
code at api.prod.whoop.com/oauth/oauth2/auth (response_type=code, client_id, redirect_uri, scope, state), the code
exchanged at /oauth/oauth2/token (form, the client's id and secret), a refresh token only with the `offline` scope,
refreshed with grant_type=refresh_token (the old access AND refresh tokens invalidated: rotation, committed at once
by base.access_token), access revoked with DELETE /developer/v2/user/access (no more webhooks for that athlete).
Scopes asked: offline read:sleep read:recovery read:body_measurement read:profile (the last for the athlete's
user_id, GET /v2/user/profile/basic; the name and e-mail it also holds are not kept).
GET /v2/activity/sleep and /v2/recovery?start&end&limit(≤25)&nextToken → {records, next_token}. A Sleep: id (uuid),
user_id, start, end (UTC), timezone_offset (« +hh:mm »), nap, score_state (SCORED, PENDING_SCORE, UNSCORABLE), score
{stage_summary {total_in_bed_time_milli, total_awake_time_milli, total_light_sleep_time_milli,
total_slow_wave_sleep_time_milli, total_rem_sleep_time_milli, …}, respiratory_rate, …}. A Recovery: sleep_id,
score_state, score {hrv_rmssd_milli (RMSSD, ms), resting_heart_rate, recovery_score, user_calibrating, skin_temp_celsius and
spo2_percentage (WHOOP 4.0 and later), …}. GET
/v2/user/measurement/body → {height_meter, weight_kilogram, max_heart_rate}. The webhook (one URL per app, set in
WHOOP's dashboard, model v2): POST {user_id, id (the sleep's uuid, also for a recovery), type (sleep.updated,
sleep.deleted, recovery.updated, recovery.deleted, workout.…), trace_id}, signed: X-WHOOP-Signature, the base64
HMAC-SHA256 of X-WHOOP-Signature-Timestamp (ms) + the raw body with the client secret; retried 5 times over about an
hour, possibly twice (the trace_id).
ASSUMED until checked against a real night of the owner's strap: respiratory_rate in breaths a minute (the
specification gives no unit), the state PaceForge sends accepted (WHOOP: « eight characters long if you need to
generate it yourself »; base.new_state's is 32).

Mapping (source « WHOOP », details.via = VIA):
- the night (the sleep that is not a nap; the longest when there are two) named by its wake-up day: its window on the
  local clock, minutes asleep (light + slow wave + REM), stage minutes (slow wave as « deep »). WHOOP gives no
  hypnogram: no stage intervals;
- the HRV: the recovery's hrv_rmssd_milli, WHOOP's own nightly RMSSD (health.WHOOP_HRV_METHOD: one value, no
  readings; its own series, never mixed with PaceForge's exp(mean ln RMSSD));
- the respiration: the sleep's respiratory_rate (method WHOOP_RESP);
- the naps (nap: true), summed per day they end;
- the body measurement's weight, written when it changes, without a measurement time (as Oura's profile).
- the night heart rate: the recovery's resting_heart_rate, WHOOP's own average over the sleep, weighted to its deep
  phases (Dial 2025: 1.4 bpm under the ECG's whole-night mean), under its method WHOOP_HR (owner, 24 Dec 2026: every
  device's data; its scale against another device's: services/night_fusion);
- the skin temperature: the recovery's skin_temp_celsius (method WHOOP_TEMP), with the consent that names it;
NOT written: the blood oxygen (wrist readings failed against an oximeter: 22 adults, PMC11723475), the recovery score, strain, sleep performance and the like (WHOOP's scores: its guidelines forbid renaming
them, PaceForge shows none).
"""
import base64
import hashlib
import hmac
import logging
import math
import re
import time as clock
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urlencode

import httpx

from app.config import settings
from app.connectors import base
from app.services.health import STAGES_READ, WHOOP_HRV_METHOD, Daily, iso_min, nap_daily, store_daily

logger = logging.getLogger(__name__)

PROVIDER, NAME, SOURCE = "whoop", "WHOOP", "WHOOP"
VIA = "whoop_api_v2"
PKCE = False  # WHOOP's documentation does not mention it
HEALTH = True  # nights: the consent to health data before connecting
BACKFILL = True
CONNECTED = "WHOOP connecté. Tes 30 dernières nuits arrivent, puis chaque nuit dès que WHOOP l’a calculée."
SCOPES = "offline read:sleep read:recovery read:body_measurement read:profile"
REFRESH_MARGIN = timedelta(minutes=10)  # access tokens last about an hour (expires_in)
EXPIRED = "La connexion à WHOOP a expiré ou a été retirée : reconnecte-toi."
WHOOP_RESP = "whoop_sleep"
WHOOP_HR = "whoop_resting_hr"
WHOOP_TEMP = "whoop_skin_temp"

API_PATHS = {
    "profile": "/v2/user/profile/basic",
    "sleep": "/v2/activity/sleep",
    "recovery": "/v2/recovery",
    "body": "/v2/user/measurement/body",
    "access": "/v2/user/access",
}
BACKFILL_DAYS = 30  # WHOOP's documentation sets no limit: a month (two collections, 25 records a page)
RECENT_DAYS = 3
PUSH_DAYS_MAX = 60
SYNC_EVERY = timedelta(hours=12)  # the webhook announces each sleep and recovery; the pull catches a missed one
CLAIM_TTL = timedelta(minutes=15)
PAGE = 25  # the collections' maximum
PAGES_MAX = 20
SLEEP_ID = re.compile(r"[0-9a-fA-F-]{8,64}")
EVENTS = ("sleep.updated", "sleep.deleted", "recovery.updated", "recovery.deleted")


def urls() -> dict[str, str]:
    api = settings.WHOOP_API_BASE_URL.rstrip("/")
    defaults = {"authorize": settings.WHOOP_AUTHORIZE_URL, "token": settings.WHOOP_TOKEN_URL,
                **{key: api + path for key, path in API_PATHS.items()}}
    return base.endpoints(defaults, settings.WHOOP_URLS)


# ── OAuth ───────────────────────────────────────────────────────────────────

def authorize_url(state: str, challenge: str | None = None) -> str:
    params = {"response_type": "code", "client_id": settings.WHOOP_CLIENT_ID,
              "redirect_uri": base.redirect_uri(PROVIDER), "scope": SCOPES, "state": state}
    url = urls()["authorize"]
    return url + ("&" if "?" in url else "?") + urlencode(params, quote_via=quote)


async def exchange(client: httpx.AsyncClient, code: str, verifier: str | None = None) -> dict:
    return await base.token_request(client, urls()["token"], {
        "grant_type": "authorization_code", "code": code, "redirect_uri": base.redirect_uri(PROVIDER),
        "client_id": settings.WHOOP_CLIENT_ID, "client_secret": settings.WHOOP_CLIENT_SECRET})


async def refresh(client: httpx.AsyncClient, refresh_token: str, current: str | None = None) -> dict:
    """A new pair (both tokens rotate: committed at once by base.access_token)."""
    return await base.token_request(client, urls()["token"], {
        "grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": settings.WHOOP_CLIENT_ID,
        "client_secret": settings.WHOOP_CLIENT_SECRET, "scope": "offline"})


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"}


async def identify(client: httpx.AsyncClient, tokens: dict,
                   account_id: int | None = None) -> tuple[str | None, str | None]:
    """(WHOOP user id, the scopes granted): the id read at the basic profile (what the webhook names); its name and
    e-mail are not kept."""
    r = await client.get(urls()["profile"], headers=_bearer(str(tokens["access_token"])))
    if r.status_code != 200:
        logger.error("WHOOP profile answered %s: %r", r.status_code, r.text[:200])
        raise base.ConnectorError(f"WHOOP ne donne pas le profil (erreur {r.status_code}).")
    try:
        uid = r.json().get("user_id")
    except (ValueError, AttributeError):
        return None, None
    scope = tokens.get("scope")
    return (str(uid)[:128] if uid not in (None, "") else None), (str(scope) if scope else SCOPES)


async def deregister(client: httpx.AsyncClient, conn, token: str) -> None:
    """PaceForge's access revoked at WHOOP (DELETE /v2/user/access): its webhooks for the athlete stop too."""
    r = await client.delete(urls()["access"], headers=_bearer(token))
    if r.status_code not in (200, 202, 204):
        logger.info("WHOOP access revocation answered %s", r.status_code)


PERMISSION_LABELS = {"read:sleep": "nuits", "read:recovery": "récupérations", "read:body_measurement": "poids"}


def missing_permissions(scopes: str | None) -> list[str]:
    if not scopes:
        return []
    granted = set(scopes.split())
    return [label for scope, label in PERMISSION_LABELS.items() if scope not in granted]


# ── the webhook ─────────────────────────────────────────────────────────────

SIGNATURE_HEADER, TIMESTAMP_HEADER = "x-whoop-signature", "x-whoop-signature-timestamp"
FRESH_S = 2 * 3600  # WHOOP retries « over the course of about one hour »: older is a replay


class PayloadError(ValueError):
    pass


def signature_ok(raw: bytes, signature: str | None, timestamp: str | None, now: float | None = None) -> bool:
    """X-WHOOP-Signature against base64(HMAC-SHA256(client secret, timestamp + raw body)) (constant time); a
    timestamp (ms) older or later than FRESH_S is refused (a replay)."""
    secret = settings.WHOOP_CLIENT_SECRET.strip()
    if not secret or not signature or not timestamp:
        return False
    try:
        stamp = float(timestamp.strip())
    except ValueError:
        return False
    if not math.isfinite(stamp) or abs((now if now is not None else clock.time()) - stamp / 1000) > FRESH_S:
        return False
    expected = base64.b64encode(hmac.new(secret.encode(), timestamp.strip().encode() + raw, hashlib.sha256)
                                .digest()).decode()
    return hmac.compare_digest(signature.strip().encode(), expected.encode())


def parse_push(body) -> dict:
    """{type, user_id, id, trace_id} of a push; PayloadError when it is not a WHOOP event."""
    if not isinstance(body, dict) or not isinstance(body.get("type"), str):
        raise PayloadError("not an event")
    uid, oid = body.get("user_id"), body.get("id")
    if uid in (None, "") or isinstance(uid, bool):
        raise PayloadError("no user")
    if oid is not None and not SLEEP_ID.fullmatch(str(oid)):
        raise PayloadError("bad id")
    return {"type": body["type"], "user_id": str(uid), "id": str(oid) if oid is not None else None,
            "trace_id": str(body.get("trace_id") or "")[:64]}


# ── sleeps and recoveries → nights ──────────────────────────────────────────

def _f(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


_OFFSET = re.compile(r"([+-])(\d{2}):?(\d{2})")


def _offset_min(value) -> int | None:
    s = str(value or "").strip()
    if s == "Z":
        return 0
    m = _OFFSET.fullmatch(s)
    if not m:
        return None
    minutes = int(m.group(2)) * 60 + int(m.group(3))
    return (-minutes if m.group(1) == "-" else minutes) if minutes <= 15 * 60 else None


def _instant(value) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def sleep(rec: dict) -> dict | None:
    """One sleep on the athlete's clock (naive local times, its offset); None when unreadable."""
    a, b, off = _instant(rec.get("start")), _instant(rec.get("end")), _offset_min(rec.get("timezone_offset"))
    if a is None or b is None or off is None or not timedelta(0) < b - a <= timedelta(hours=16):
        return None
    shift = timedelta(minutes=off)
    return {"id": str(rec.get("id") or ""), "nap": rec.get("nap") is True, "start": (a + shift).replace(tzinfo=None),
            "end": (b + shift).replace(tzinfo=None), "tz": off, "rec": rec}


def _stage_min(summary: dict, key: str) -> int | None:
    v = _f(summary.get(key))
    return round(v / 60000) if v is not None and v >= 0 else None


def _scored(rec: dict) -> dict | None:
    score = rec.get("score")
    return score if rec.get("score_state") == "SCORED" and isinstance(score, dict) else None


def night_rows(s: dict, recovery: dict | None) -> list[Daily]:
    """The night's rows: sleep (scored only: the stages come with the score), hrv and hr_night (its recovery's RMSSD and
    resting heart rate), resp."""
    score = _scored(s["rec"])
    given = score.get("stage_summary") if score else None
    summary: dict = given if isinstance(given, dict) else {}
    st = {k: _stage_min(summary, key) for k, key in (
        ("deep", "total_slow_wave_sleep_time_milli"), ("light", "total_light_sleep_time_milli"),
        ("rem", "total_rem_sleep_time_milli"), ("awake", "total_awake_time_milli"))}
    if any(st[k] is None for k in ("deep", "light", "rem")):
        return []
    asleep = (st["deep"] or 0) + (st["light"] or 0) + (st["rem"] or 0)
    if not 1 <= asleep <= 16 * 60:
        return []
    day = s["end"].date()
    in_bed = _stage_min(summary, "total_in_bed_time_milli")
    det = {"main_start": iso_min(s["start"]), "main_end": iso_min(s["end"]),
           "period": in_bed if in_bed else round((s["end"] - s["start"]).total_seconds() / 60),
           "bedtime": s["start"].strftime("%H:%M"), "wake": s["end"].strftime("%H:%M"), "timeline": False,
           "tz": s["tz"], STAGES_READ: True, "via": VIA,
           "stages": {"deep": st["deep"], "light": st["light"], "rem": st["rem"], "awake": st["awake"] or 0}}
    out = [Daily("sleep", day, asleep, det)]
    rec_score = _scored(recovery) if isinstance(recovery, dict) else None
    hrv = _f(rec_score.get("hrv_rmssd_milli")) if rec_score else None
    if hrv is not None and 5 <= hrv <= 300:
        out.append(Daily("hrv", day, round(hrv, 1), {
            "method": WHOOP_HRV_METHOD, "statistic": "rmssd", "tz": s["tz"],
            "calibrating": rec_score.get("user_calibrating") is True if rec_score else False, "via": VIA}))
    rhr = _f(rec_score.get("resting_heart_rate")) if rec_score else None
    if rhr is not None and 25 <= rhr <= 130:
        out.append(Daily("hr_night", day, round(rhr, 1), {"method": WHOOP_HR, "tz": s["tz"], "via": VIA}))
    temp = _f(rec_score.get("skin_temp_celsius")) if rec_score else None
    if temp is not None and 25 <= temp <= 42:
        out.append(Daily("skin_temp", day, round(temp, 2), {"method": WHOOP_TEMP, "via": VIA}))
    resp = _f(score.get("respiratory_rate")) if score else None
    if resp is not None and 4 <= resp <= 40:
        out.append(Daily("resp_night", day, round(resp, 1), {"method": WHOOP_RESP, "via": VIA}))
    return out


def nights(sleeps: list[dict], recoveries: list[dict]) -> list[Daily]:
    """Every row the sleeps make: one night per wake-up day (with its recovery's HRV), the naps of each day."""
    by_sleep = {str(r.get("sleep_id")): r for r in recoveries if isinstance(r, dict) and r.get("sleep_id")}
    readable = [s for rec in sleeps if isinstance(rec, dict) and (s := sleep(rec)) is not None]
    mains: dict[date, dict] = {}
    for s in readable:
        if not s["nap"]:
            d = s["end"].date()
            if d not in mains or s["end"] - s["start"] > mains[d]["end"] - mains[d]["start"]:
                mains[d] = s
    rows: list[Daily] = []
    windows = {}
    for d, s in sorted(mains.items()):
        r = night_rows(s, by_sleep.get(s["id"]))
        if r:
            rows += r
            windows[d] = (s["start"], s["end"])
    naps: dict[date, list[dict]] = {}
    for s in readable:
        if s["nap"] and _scored(s["rec"]):
            naps.setdefault(s["end"].date(), []).append(s)
    for d, ss in sorted(naps.items()):
        minutes = 0
        for s in ss:
            summary = _scored(s["rec"]).get("stage_summary") or {}  # type: ignore[union-attr]
            minutes += sum(_stage_min(summary, k) or 0 for k in (
                "total_light_sleep_time_milli", "total_slow_wave_sleep_time_milli", "total_rem_sleep_time_milli"))
        row = nap_daily(d, minutes, None, [(s["start"], s["end"]) for s in ss], windows.get(d))
        if row:
            row.details = {**(row.details or {}), "via": VIA}
            rows.append(row)
    return rows


NIGHT_METRICS = ("sleep", "nap", "hrv", "hr_night", "resp_night", "skin_temp")


async def store_nights(db, conn, sleeps: list[dict], recoveries: list[dict], lo: date, hi: date) -> dict:
    """The sleeps read for the days lo → hi stored (a row of those days WHOOP no longer gives goes)."""
    days = {lo + timedelta(days=i) for i in range((hi - lo).days + 1)}
    rows = [r for r in nights(sleeps, recoveries) if r.day in days]
    return await store_daily(db, conn.user_id, rows, SOURCE, covered={m: days for m in NIGHT_METRICS})


# ── reading WHOOP ───────────────────────────────────────────────────────────

class Unauthorized(Exception):
    pass


async def _get(client: httpx.AsyncClient, url: str, token: str, params: dict | None = None):
    r = await client.get(url, params=params, headers=_bearer(token))
    if r.status_code == 401:
        raise Unauthorized()
    if r.status_code == 404:
        return None
    if r.status_code == 429:
        raise base.ConnectorError("WHOOP limite les requêtes pour l’instant : nouvel essai plus tard.")
    if r.status_code >= 400:
        raise base.ConnectorError(f"WHOOP ne répond pas pour l’instant (erreur {r.status_code}).")
    try:
        return r.json()
    except ValueError as e:
        raise base.ConnectorError("WHOOP a renvoyé une réponse illisible.") from e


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

    async def collection(self, key: str, lo: date, hi: date) -> list[dict]:
        """A collection's records from the day before lo to the day after hi (UTC bounds around local days)."""
        params = {"start": f"{(lo - timedelta(days=1)).isoformat()}T00:00:00.000Z",
                  "end": f"{(hi + timedelta(days=1)).isoformat()}T00:00:00.000Z", "limit": PAGE}
        out: list[dict] = []
        for _ in range(PAGES_MAX):
            body = await self.get(urls()[key], params)
            if not isinstance(body, dict):
                break
            out += [r for r in body.get("records") or [] if isinstance(r, dict)]
            token = body.get("next_token")
            if not token:
                break
            params = {**params, "nextToken": str(token)}
        return out


def _today() -> date:
    return datetime.now(timezone.utc).date()


async def _read_store(db, conn, reader: Reader, lo: date, hi: date) -> dict:
    sleeps = await reader.collection("sleep", lo, hi)
    granted = set((conn.scopes or SCOPES).split())
    recoveries = await reader.collection("recovery", lo, hi) if "read:recovery" in granted else []
    return await store_nights(db, conn, sleeps, recoveries, lo, hi)


async def sync(db, conn, *, backfill: bool = False) -> dict:
    """Read the sleeps and recoveries of the last days (BACKFILL_DAYS right after connecting) and the weight."""
    hi = _today() + timedelta(days=1)
    lo = hi - timedelta(days=(BACKFILL_DAYS if backfill else RECENT_DAYS))
    async with base.http_client() as client:
        reader = Reader(db, conn, client)
        result = {"nights": await _read_store(db, conn, reader, lo, hi)}
        if not result["nights"].get("no_consent") and "read:body_measurement" in (conn.scopes or SCOPES).split():
            body = await reader.get(urls()["body"])
            if isinstance(body, dict):
                from app.services.wearable_data import profile_weight

                result["weight"] = await profile_weight(db, conn.user_id, SOURCE, _f(body.get("weight_kilogram")),
                                                        VIA)
    return result


async def process_push(db, conn, items: list[dict]) -> dict:
    """A push's events for one link: the sleep it names read (its day), then the days from it to today read again
    (a deletion: the last days; the rows WHOOP no longer gives go)."""
    today = _today()
    lo = today - timedelta(days=RECENT_DAYS)
    async with base.http_client() as client:
        reader = Reader(db, conn, client)
        for item in items:
            sid = str(item.get("id") or "")
            if not str(item.get("type") or "").endswith(".updated") or not SLEEP_ID.fullmatch(sid):
                continue
            rec = await reader.get(f"{urls()['sleep']}/{quote(sid, safe='')}")
            s = sleep(rec) if isinstance(rec, dict) else None
            if s is not None:
                lo = max(min(lo, s["end"].date()), today - timedelta(days=PUSH_DAYS_MAX))
        result = await _read_store(db, conn, reader, lo, today + timedelta(days=1))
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
        logger.warning("WHOOP official pull failed for user %d: %r", conn.user_id, e)
        await db.rollback()
        conn.last_error = str(e) if isinstance(e, base.ConnectorError) else "WHOOP ne répond pas pour l’instant."
        outcome = {"ok": False, "error": conn.last_error}
    conn.sync_claimed_at = None
    await db.commit()
    return outcome


def webhook_url() -> str:
    """What to enter in WHOOP's dashboard (Webhook URL, model version v2)."""
    return settings.BASE_URL.rstrip("/") + "/webhook/whoop"
