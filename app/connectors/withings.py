"""Withings Public API: the nights of a Withings watch (ScanWatch, Move…) or Sleep Analyzer and the scale's weigh-ins,
announced by Withings' notifications and read back after connecting and twice a day (docs/official-connectors.md says
what is verified and what is assumed). Read only: nothing is ever written to Withings. Health data only (no workout
is read): the consent to health data before connecting. Its data STAYS when the link goes (as Garmin's): Withings'
« Developer Software Agreement » (24 April 2023) asks for the athlete's consent, a privacy notice and their GDPR
rights (§8), nothing on deleting what was received; and it bans no AI processing (the general switches apply).

What Withings publishes (developer.withings.com/llms.md, its OpenAPI specification developer.withings.com/openapi.yaml,
and the « Notifications » pages of its developer guide, read 20 Dec 2026): « Public API », no contract, the app made at
developer.withings.com/dashboard. OAuth 2.0 authorization code at account.withings.com/oauth2_user/authorize2
(response_type=code, client_id, scope comma-separated, redirect_uri, state; no PKCE), the code (valid 30 seconds)
exchanged at wbsapi.withings.net/v2/oauth2 (action=requesttoken, grant_type, client_id, client_secret, code,
redirect_uri), the answer wrapped: {status: 0, body: {userid, access_token, refresh_token, scope, expires_in 10800}};
the refresh token lasts a year and rotates (« the previous token becomes invalid 8 hours after a new one is issued »:
committed at once by base.access_token). Every data call is a form POST with the Bearer token; the HTTP status is 200
and the body's `status` says the outcome (0 ok; 401/343 the token; 601 too many requests; 100 no data).
- Sleep v2 getsummary (startdateymd, enddateymd, data_fields, offset while `more`): one record per sleep, with id,
  startdate, enddate (unix), timezone (tz database), date, data {total_sleep_time, total_timeinbed,
  lightsleepduration, deepsleepduration, remsleepduration, wakeupduration (seconds), rr_average (breaths a minute),
  hr_average}.
- Sleep v2 get (startdate, enddate: 24 hours at most, data_fields=hr,rmssd): the night's states (0 awake, 1 light,
  2 deep, 3 REM; 4 manual, 5 unspecified) as series of {startdate, enddate, state, hr: {timestamp: bpm},
  rmssd: {timestamp: ms}}.
- Measure getmeas (meastypes=1,6, category=1 real measures, startdate, enddate, offset while `more`): the weigh-ins,
  measuregrps {grpid, date (unix), category, measures [{value, type, unit}]}, a value value·10^unit (type 1 weight kg,
  6 fat ratio %).
- Notifications: subscribed per athlete with their token (notify subscribe: callbackurl, appli; 1 weigh-ins, 44 sleep
  summary); Withings checks the callback with a HEAD (2xx) before it registers it, then POSTs a form {userid, appli,
  startdate, enddate} (46: {userid, appli, action} — update, unlink, delete); unsigned: the callback URL carries
  WITHINGS_WEBHOOK_TOKEN (Withings' own advice), checked in constant time. Retried up to 10 times over 4 hours;
  missed ones are not sent again: the twice-daily pull catches them. 120 requests a minute per application.
ASSUMED until checked against a real night of the owner's device: the rmssd samples are RMSSD in milliseconds over a
short window (« a few seconds »: ultra-short RMSSD agrees with the 5-minute standard at rest, Munoz et al. 2015,
PLoS ONE 10(9):e0138921), so the night's value is PaceForge's own (health.HRV_METHOD) as Oura's; the summary's
startdate/enddate frame the night; a weigh-in's `date` is UTC unix seconds.

Mapping (source « Withings », details.via = VIA), as Oura's nights (connectors/oura.py):
- the night (the longest sleep ending on a day) named by its wake-up day: its window on the local clock (its
  timezone), minutes asleep, stage minutes, the states as the hypnogram's intervals (HealthSample);
- PaceForge's nightly HRV, exp(mean ln RMSSD) of the rmssd samples inside the asleep stages, and the night's heart
  rate, the mean of the hr samples selected the same way (« points »), 12 readings at least each; Withings'
  hr_average is not read as PaceForge's (another method);
- the respiration: rr_average, Withings' average of the night (method WITHINGS_RESP);
- the other sleeps of a day (naps), summed (health.nap_daily's guards);
- the weigh-ins: weight (kg) and body fat (%), the day's last one, dated (details.measured_at, UTC), as Garmin's.
No Withings score (sleep score) is read.
"""
import hmac
import logging
import math
import statistics
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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

PROVIDER, NAME, SOURCE = "withings", "Withings", "Withings"
VIA = "withings_public_api"
PKCE = False  # Withings' documentation does not offer it
HEALTH = True  # nights and weigh-ins: the consent to health data before connecting
BACKFILL = True  # the last BACKFILL_DAYS nights and WEIGH_BACKFILL_DAYS of weigh-ins read right after connecting
CONNECTED = ("Withings connecté. Tes 30 dernières nuits et tes pesées arrivent, puis chaque nouvelle nuit ou pesée "
             "après la synchro de ton appareil.")
SCOPES = "user.metrics,user.activity"  # weigh-ins; nights (Withings files sleep under activity)
REFRESH_MARGIN = timedelta(minutes=10)
EXPIRED = "La connexion à Withings a expiré ou a été retirée : reconnecte-toi."
WITHINGS_RESP = "withings_sleep_average"

API_PATHS = {"token": "/v2/oauth2", "sleep": "/v2/sleep", "measure": "/measure", "notify": "/notify"}
BACKFILL_DAYS = 30
WEIGH_BACKFILL_DAYS = 90
RECENT_DAYS = 3  # what a pull or a push reads again
PUSH_DAYS_MAX = 60  # how far back a push may move the read (never more)
SYNC_EVERY = timedelta(hours=12)  # the notifications announce what is new; the pull catches a missed one
CLAIM_TTL = timedelta(minutes=15)
PAGES_MAX = 20
MIN_READINGS = 12  # as Garmin's and Oura's
NIGHT_HOURS_MAX = 16
NOTIFY_APPLIS = (1, 44)  # weigh-ins, sleep summaries
APPLI_WEIGHT, APPLI_SLEEP, APPLI_USER = 1, 44, 46
WEIGHT, FAT_RATIO = 1, 6
# the body statuses that mean the token or the grant is gone (refresh refused, code wrong)
REFUSED_STATUSES = {247, 250, 304, 342, 343, 401, 503}
DATA_FIELDS_SUMMARY = ("total_sleep_time,total_timeinbed,lightsleepduration,deepsleepduration,remsleepduration,"
                       "wakeupduration,rr_average,hr_average")


def urls() -> dict[str, str]:
    api = settings.WITHINGS_API_BASE_URL.rstrip("/")
    defaults = {"authorize": settings.WITHINGS_AUTHORIZE_URL,
                **{key: api + path for key, path in API_PATHS.items()}}
    return base.endpoints(defaults, settings.WITHINGS_URLS)


# ── OAuth ───────────────────────────────────────────────────────────────────

def authorize_url(state: str, challenge: str | None = None) -> str:
    params = {"response_type": "code", "client_id": settings.WITHINGS_CLIENT_ID,
              "redirect_uri": base.redirect_uri(PROVIDER), "scope": SCOPES, "state": state}
    url = urls()["authorize"]
    return url + ("&" if "?" in url else "?") + urlencode(params, quote_via=quote)


async def _token(client: httpx.AsyncClient, data: dict) -> dict:
    """Withings' token request: its wrapped answer unwrapped (the tokens, the user id), else base.TokenError
    (« invalid_grant » for a refused code or refresh token, « http_<status> » or « withings_<status> » otherwise)."""
    r = await client.post(urls()["token"], data={"action": "requesttoken", "client_id": settings.WITHINGS_CLIENT_ID,
                                                 "client_secret": settings.WITHINGS_CLIENT_SECRET, **data},
                          headers={"Accept": "application/json"})
    if r.status_code != 200:
        raise base.TokenError(f"http_{r.status_code}")
    try:
        answer = r.json()
    except ValueError:
        raise base.TokenError("http_200") from None
    status = answer.get("status") if isinstance(answer, dict) else None
    body = answer.get("body") if isinstance(answer, dict) else None
    if status == 0 and isinstance(body, dict) and body.get("access_token"):
        return body
    if status in REFUSED_STATUSES:
        raise base.TokenError("invalid_grant")
    raise base.TokenError(f"withings_{status}"[:40])


async def exchange(client: httpx.AsyncClient, code: str, verifier: str | None = None) -> dict:
    return await _token(client, {"grant_type": "authorization_code", "code": code,
                                 "redirect_uri": base.redirect_uri(PROVIDER)})


async def refresh(client: httpx.AsyncClient, refresh_token: str, current: str | None = None) -> dict:
    """A new pair (Withings' refresh token rotates: committed at once by base.access_token)."""
    return await _token(client, {"grant_type": "refresh_token", "refresh_token": refresh_token})


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"}


async def identify(client: httpx.AsyncClient, tokens: dict,
                   account_id: int | None = None) -> tuple[str | None, str | None]:
    """(Withings user id, the scopes granted): both come with the tokens (what the notifications name)."""
    uid = tokens.get("userid")
    scope = tokens.get("scope")
    return (str(uid)[:128] if uid not in (None, "") else None), (str(scope) if scope else SCOPES)


async def deregister(client: httpx.AsyncClient, conn, token: str) -> None:
    """The athlete's notifications revoked at Withings (notify revoke, one per appli). Withings' Public API offers
    no token revocation: the athlete removes PaceForge from their Withings account (« Partenaires »)."""
    for appli in NOTIFY_APPLIS:
        r = await client.post(urls()["notify"], headers=_bearer(token),
                              data={"action": "revoke", "callbackurl": webhook_url(), "appli": appli})
        if r.status_code != 200:
            logger.info("Withings notification revocation answered %s", r.status_code)


PERMISSION_LABELS = {"user.activity": "nuits", "user.metrics": "pesées"}


def missing_permissions(scopes: str | None) -> list[str]:
    """What the athlete did not grant of what PaceForge reads."""
    if not scopes:
        return []
    granted = {s.strip() for s in scopes.replace(" ", ",").split(",") if s.strip()}
    return [label for scope, label in PERMISSION_LABELS.items() if scope not in granted]


# ── the notifications ───────────────────────────────────────────────────────

class PayloadError(ValueError):
    pass


def webhook_url() -> str:
    """The callback each subscription names: the secret token in its query (Withings signs nothing)."""
    return (settings.BASE_URL.rstrip("/") + "/webhook/withings?"
            + urlencode({"token": settings.WITHINGS_WEBHOOK_TOKEN.strip()}))


def token_ok(token: str | None) -> bool:
    """The callback's token against WITHINGS_WEBHOOK_TOKEN (constant time); none configured refuses all."""
    expected = settings.WITHINGS_WEBHOOK_TOKEN.strip()
    if not expected or not token:
        return False
    return hmac.compare_digest(token.strip().encode(), expected.encode())


def _int(v) -> int | None:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def parse_push(form) -> dict:
    """{user_id, appli, startdate, enddate, action} of a notification (a form); PayloadError when it is not one."""
    get = form.get if hasattr(form, "get") else (lambda k: None)
    uid, appli = get("userid"), _int(get("appli"))
    if uid in (None, "") or not str(uid).strip().isdigit() or appli is None:
        raise PayloadError("no user or no appli")
    return {"user_id": str(uid).strip()[:128], "appli": appli, "startdate": _int(get("startdate")),
            "enddate": _int(get("enddate")), "action": str(get("action") or "")[:20]}


# ── summaries → nights ──────────────────────────────────────────────────────

def _f(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _zone(name) -> ZoneInfo | timezone:
    try:
        return ZoneInfo(str(name))
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return timezone.utc


def _local(ts, zone) -> tuple[datetime, int] | None:
    """Unix seconds → (the wall clock in `zone`, naive; minutes east of UTC)."""
    t = _f(ts)
    if t is None or t <= 0:
        return None
    try:
        at = datetime.fromtimestamp(t, tz=timezone.utc).astimezone(zone)
    except (OverflowError, OSError, ValueError):
        return None
    off = at.utcoffset() or timedelta(0)
    return at.replace(tzinfo=None), round(off.total_seconds() / 60)


def period(rec: dict) -> dict | None:
    """One sleep's window (local clock), its zone; None when unreadable."""
    zone = _zone(rec.get("timezone"))
    a, b = _local(rec.get("startdate"), zone), _local(rec.get("enddate"), zone)
    if a is None or b is None or not timedelta(0) < b[0] - a[0] <= timedelta(hours=NIGHT_HOURS_MAX):
        return None
    data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
    return {"id": str(rec.get("id") or ""), "start": a[0], "end": b[0], "tz": b[1], "zone": zone,
            "t0": int(_f(rec.get("startdate")) or 0), "t1": int(_f(rec.get("enddate")) or 0), "data": data}


_STATES = {0: "awake", 1: "core", 2: "deep", 3: "rem"}


def intervals(p: dict, series) -> list[tuple[str, datetime, datetime]]:
    """The night's states (Sleep v2 get) as stage intervals on its local clock, consecutive ones joined, cut to its
    window (manual and unspecified states left out)."""
    out: list[tuple[str, datetime, datetime]] = []
    rows = []
    for s in series if isinstance(series, list) else []:
        if not isinstance(s, dict):
            continue
        state = _int(s.get("state"))
        kind = _STATES.get(state) if state is not None else None
        start, end = _local(s.get("startdate"), p["zone"]), _local(s.get("enddate"), p["zone"])
        if kind is None or start is None or end is None:
            continue
        a0, b0 = max(start[0], p["start"]), min(end[0], p["end"])
        if a0 < b0:
            rows.append((a0, b0, kind))
    for a, b, kind in sorted(rows):
        if out and out[-1][2] > a:  # overlapping states: the later one starts where the former ends
            a = out[-1][2]
            if a >= b:
                continue
        if out and out[-1][0] == kind and out[-1][2] == a:
            out[-1] = (kind, out[-1][1], b)
        else:
            out.append((kind, a, b))
    return out


def readings(p: dict, series, key: str, lo: float, hi: float) -> list[tuple[datetime, float]]:
    """The night's {timestamp: value} samples of `key` → [(local time, value)], the implausible ones out."""
    out = []
    for s in series if isinstance(series, list) else []:
        values = s.get(key) if isinstance(s, dict) else None
        if not isinstance(values, dict):
            continue
        for ts, v in values.items():
            value, at = _f(v), _local(_int(ts), p["zone"])
            if value is not None and at is not None and lo <= value <= hi:
                out.append((at[0], value))
    return out


def _minutes(data: dict, key: str) -> int | None:
    v = _f(data.get(key))
    return round(v / 60) if v is not None and v >= 0 else None


def night_rows(p: dict, series) -> tuple[list[Daily], list[Sample]]:
    """The night's rows (sleep, hrv, hr_night, resp_night) and its stage intervals."""
    data, day = p["data"], p["end"].date()
    stages = intervals(p, series)
    samples = [Sample("sleep", k, a, b, round((b - a).total_seconds() / 60, 2), SOURCE) for k, a, b in stages]
    out: list[Daily] = []
    asleep = _minutes(data, "total_sleep_time")
    if asleep is None or not 1 <= asleep <= NIGHT_HOURS_MAX * 60:
        return out, []
    in_bed = _minutes(data, "total_timeinbed")
    det = {"main_start": iso_min(p["start"]), "main_end": iso_min(p["end"]),
           "period": in_bed if in_bed else round((p["end"] - p["start"]).total_seconds() / 60),
           "bedtime": p["start"].strftime("%H:%M"), "wake": p["end"].strftime("%H:%M"), "timeline": bool(samples),
           "tz": p["tz"], STAGES_READ: True, FILTER_READ: True, "via": VIA}
    st = {k: _minutes(data, key) for k, key in (("deep", "deepsleepduration"), ("light", "lightsleepduration"),
                                                ("rem", "remsleepduration"), ("awake", "wakeupduration"))}
    if all(st[k] is not None for k in ("deep", "light", "rem")) and (st["deep"] or 0) + (st["light"] or 0) + (
            st["rem"] or 0):
        det["stages"] = {"deep": st["deep"], "light": st["light"], "rem": st["rem"], "awake": st["awake"] or 0}
    out.append(Daily("sleep", day, asleep, det))
    hrv, scope = select_readings(readings(p, series, "rmssd", 5, 300), p["start"], p["end"], stages)
    if len(hrv) >= MIN_READINGS:
        out.append(Daily("hrv", day, round(math.exp(statistics.fmean(math.log(v) for v in hrv)), 1),
                         {"n": len(hrv), "tz": p["tz"], "method": HRV_METHOD, "statistic": "rmssd", **scope,
                          "via": VIA}))
    hr, scope = select_readings(readings(p, series, "hr", 25, 200), p["start"], p["end"], stages)
    if len(hr) >= MIN_READINGS and 25 <= (mean := statistics.fmean(hr)) <= 120:
        out.append(Daily("hr_night", day, round(mean, 1),
                         {"min": min(hr), "max": max(hr), "n": len(hr), "method": "points", "nap_day": False,
                          **scope, "partial": False, "via": VIA}))
    breath = _f(data.get("rr_average"))
    if breath is not None and 4 <= breath <= 40:
        out.append(Daily("resp_night", day, round(breath, 1), {"method": WITHINGS_RESP, "via": VIA}))
    return out, samples


def mains_and_naps(records: list[dict]) -> tuple[dict[date, dict], dict[date, list[dict]]]:
    """The night of each wake-up day (the longest sleep ending that day) and the day's other sleeps."""
    periods = [p for rec in records if isinstance(rec, dict) and (p := period(rec)) is not None]
    mains: dict[date, dict] = {}
    for p in periods:
        d = p["end"].date()
        if d not in mains or (_f(p["data"].get("total_sleep_time")) or 0) > (
                _f(mains[d]["data"].get("total_sleep_time")) or 0):
            mains[d] = p
    naps: dict[date, list[dict]] = {}
    for p in periods:
        d = p["end"].date()
        if mains.get(d) is not p:
            naps.setdefault(d, []).append(p)
    return mains, naps


def nights(records: list[dict], details: dict[str, list]) -> tuple[list[Daily], list[Sample],
                                                                    dict[date, tuple[datetime, datetime]]]:
    """Every row the summaries make, each night with its states and samples (`details`: the night's id → its Sleep
    v2 get series)."""
    mains, naps = mains_and_naps(records)
    rows: list[Daily] = []
    samples: list[Sample] = []
    windows: dict[date, tuple[datetime, datetime]] = {}
    for d, p in sorted(mains.items()):
        r, s = night_rows(p, details.get(p["id"]) or [])
        if r:
            rows += r
            samples += s
            windows[d] = (p["start"], p["end"])
    for d, ps in sorted(naps.items()):
        asleep = sum(_f(p["data"].get("total_sleep_time")) or 0 for p in ps) / 60
        row = nap_daily(d, round(asleep), None, [(p["start"], p["end"]) for p in ps], windows.get(d))
        if row:
            row.details = {**(row.details or {}), "via": VIA}
            rows.append(row)
    return rows, samples, windows


NIGHT_METRICS = ("sleep", "nap", "hrv", "hr_night", "resp_night")
WEIGH_METRICS = ("weight", "body_fat")


async def store_nights(db, conn, records: list[dict], details: dict[str, list], lo: date, hi: date) -> dict:
    """The sleeps read for the days lo → hi stored (a row of those days Withings no longer gives goes:
    health.store_daily's `covered`), their intervals replaced."""
    rows, samples, windows = nights(records, details)
    days = {lo + timedelta(days=i) for i in range((hi - lo).days + 1)}
    rows = [r for r in rows if r.day in days]
    samples = [s for s in samples if s.end.date() in days or s.start.date() in days]
    result = await store_daily(db, conn.user_id, rows, SOURCE, covered={m: days for m in NIGHT_METRICS})
    if result.get("no_consent"):
        return result
    await store_samples(db, conn.user_id, samples)
    await drop_stale_intervals(db, conn.user_id, SOURCE, {d: w for d, w in windows.items() if d in days}, samples)
    return result


# ── weigh-ins ───────────────────────────────────────────────────────────────

def _measure(m: dict) -> float | None:
    value, unit = _f(m.get("value")), _int(m.get("unit"))
    if value is None or unit is None or not -10 <= unit <= 10:
        return None
    return value * 10 ** unit


def weigh_rows(groups: list[dict], zone) -> list[Daily]:
    """The weigh-ins: weight (kg, 25 to 300) and body fat (%, 1 to 75), the day's last one, dated (athlete_weight and
    Santé read details.measured_at, UTC). Only real measures (category 1), not objectives."""
    best: dict[tuple[str, date], tuple[float, Daily]] = {}
    for g in groups:
        if not isinstance(g, dict) or _int(g.get("category")) not in (None, 1):
            continue
        ts = _f(g.get("date"))
        local = _local(ts, zone)
        if ts is None or local is None:
            continue
        at = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
        for m in g.get("measures") or []:
            if not isinstance(m, dict):
                continue
            value, kind = _measure(m), _int(m.get("type"))
            if value is None:
                continue
            if kind == WEIGHT and 25 <= value <= 300:
                row = Daily("weight", local[0].date(), round(value, 2), {"measured_at": at, "via": VIA})
            elif kind == FAT_RATIO and 1 <= value <= 75:
                row = Daily("body_fat", local[0].date(), round(value, 1), {"measured_at": at, "via": VIA})
            else:
                continue
            key = (row.metric, row.day)
            if key not in best or ts >= best[key][0]:
                best[key] = (ts, row)
    return [row for _, row in sorted(best.values(), key=lambda x: (x[1].metric, x[1].day))]


async def store_weighs(db, conn, groups: list[dict], zone, lo: date, hi: date) -> dict:
    rows = weigh_rows(groups, zone)
    days = {lo + timedelta(days=i) for i in range((hi - lo).days + 1)}
    rows = [r for r in rows if r.day in days]
    return await store_daily(db, conn.user_id, rows, SOURCE, covered={m: days for m in WEIGH_METRICS})


# ── reading Withings ────────────────────────────────────────────────────────

class Unauthorized(Exception):
    pass


async def _post(client: httpx.AsyncClient, url: str, token: str, data: dict):
    """A data call: its body, None when Withings has no data; Unauthorized on a token it refuses."""
    r = await client.post(url, data=data, headers=_bearer(token))
    if r.status_code == 401:
        raise Unauthorized()
    if r.status_code == 429:
        raise base.ConnectorError("Withings limite les requêtes pour l’instant : nouvel essai plus tard.")
    if r.status_code >= 400:
        raise base.ConnectorError(f"Withings ne répond pas pour l’instant (erreur {r.status_code}).")
    try:
        answer = r.json()
    except ValueError as e:
        raise base.ConnectorError("Withings a renvoyé une réponse illisible.") from e
    status = answer.get("status") if isinstance(answer, dict) else None
    if status == 0:
        return answer.get("body")
    if status in (401, 343):
        raise Unauthorized()
    if status == 100:
        return None
    if status == 601:
        raise base.ConnectorError("Withings limite les requêtes pour l’instant : nouvel essai plus tard.")
    raise base.ConnectorError(f"Withings ne répond pas pour l’instant (erreur {status}).")


class Reader:
    """Calls with the link's token, refreshed once when Withings refuses it (then: reconnect)."""

    def __init__(self, db, conn, client: httpx.AsyncClient):
        self.db, self.conn, self.client = db, conn, client
        self.token: str | None = None

    async def post(self, url: str, data: dict):
        token = self.token or await base.access_token(self.db, self.conn, self.client)
        self.token = token
        try:
            return await _post(self.client, url, token, data)
        except Unauthorized:
            token = self.token = await base.access_token(self.db, self.conn, self.client, rejected=token)
            try:
                return await _post(self.client, url, token, data)
            except Unauthorized:
                raise await base.mark_reauth(self.db, self.conn, EXPIRED) from None

    async def _pages(self, url: str, data: dict, key: str) -> tuple[list[dict], dict | None]:
        out: list[dict] = []
        last: dict | None = None
        for _ in range(PAGES_MAX):
            body = await self.post(url, data)
            if not isinstance(body, dict):
                break
            last = body
            out += [r for r in body.get(key) or [] if isinstance(r, dict)]
            offset = _int(body.get("offset"))
            if not body.get("more") or offset is None:
                break
            data = {**data, "offset": offset}
        return out, last

    async def summaries(self, lo: date, hi: date) -> list[dict]:
        """The sleeps Withings files under the days lo-1 → hi+1."""
        rows, _ = await self._pages(urls()["sleep"], {
            "action": "getsummary", "startdateymd": (lo - timedelta(days=1)).isoformat(),
            "enddateymd": (hi + timedelta(days=1)).isoformat(), "data_fields": DATA_FIELDS_SUMMARY}, "series")
        return rows

    async def night_series(self, p: dict) -> list:
        """A night's states and samples (Sleep v2 get: 24 hours at most)."""
        t1 = min(p["t1"], p["t0"] + 24 * 3600)
        body = await self.post(urls()["sleep"], {"action": "get", "startdate": p["t0"], "enddate": t1,
                                                 "data_fields": "hr,rmssd"})
        series = body.get("series") if isinstance(body, dict) else None
        return series if isinstance(series, list) else []

    async def weighs(self, lo: date, hi: date) -> tuple[list[dict], object]:
        """The weigh-ins of the days lo-1 → hi+1, and the athlete's zone Withings gives with them."""
        start = int(datetime.combine(lo - timedelta(days=1), datetime.min.time(), timezone.utc).timestamp())
        end = int(datetime.combine(hi + timedelta(days=2), datetime.min.time(), timezone.utc).timestamp())
        rows, last = await self._pages(urls()["measure"], {
            "action": "getmeas", "meastypes": f"{WEIGHT},{FAT_RATIO}", "category": 1, "startdate": start,
            "enddate": end}, "measuregrps")
        return rows, _zone((last or {}).get("timezone") or "Europe/Paris")

    async def subscribe(self) -> int:
        """The athlete's notifications (weigh-ins, sleep summaries) made, those already there kept. How many made.
        Needs WITHINGS_WEBHOOK_TOKEN and an https BASE_URL (Withings refuses any other callback)."""
        if not settings.WITHINGS_WEBHOOK_TOKEN.strip() or not settings.BASE_URL.startswith("https://"):
            return 0
        url, made = webhook_url(), 0
        listed = await self.post(urls()["notify"], {"action": "list"})
        have = {(_int(p.get("appli")), p.get("callbackurl")) for p in (listed or {}).get("profiles") or []
                if isinstance(p, dict)}
        for appli in NOTIFY_APPLIS:
            if (appli, url) in have:
                continue
            await self.post(urls()["notify"], {"action": "subscribe", "callbackurl": url, "appli": appli,
                                               "comment": "PaceForge"})
            made += 1
        return made


def _today() -> date:
    return datetime.now(timezone.utc).date()


async def read_nights(db, conn, reader: Reader, lo: date, hi: date) -> dict:
    records = await reader.summaries(lo, hi)
    mains, _ = mains_and_naps(records)
    details = {}
    for d, p in mains.items():
        if lo <= d <= hi and p["id"]:
            details[p["id"]] = await reader.night_series(p)
    return await store_nights(db, conn, records, details, lo, hi)


async def read_weighs(db, conn, reader: Reader, lo: date, hi: date) -> dict:
    groups, zone = await reader.weighs(lo, hi)
    return await store_weighs(db, conn, groups, zone, lo, hi)


def _granted(conn, scope: str) -> bool:
    return scope in {s.strip() for s in (conn.scopes or SCOPES).replace(" ", ",").split(",")}


async def sync(db, conn, *, backfill: bool = False) -> dict:
    """Read the nights and weigh-ins of the last days (BACKFILL_DAYS / WEIGH_BACKFILL_DAYS right after connecting,
    and the notifications subscribed then)."""
    hi = _today() + timedelta(days=1)
    result: dict = {}
    async with base.http_client() as client:
        reader = Reader(db, conn, client)
        if _granted(conn, "user.activity"):
            lo = hi - timedelta(days=BACKFILL_DAYS if backfill else RECENT_DAYS)
            result["nights"] = await read_nights(db, conn, reader, lo, hi)
            if result["nights"].get("no_consent"):
                return result
        if _granted(conn, "user.metrics"):
            lo = hi - timedelta(days=WEIGH_BACKFILL_DAYS if backfill else RECENT_DAYS)
            result["weighs"] = await read_weighs(db, conn, reader, lo, hi)
        if backfill:
            try:
                result["subscribed"] = await reader.subscribe()
            except base.ConnectorAuthError:
                raise
            except base.ConnectorError as e:  # the twice-daily pull stands in for them
                logger.warning("Withings notifications not subscribed for user %d: %s", conn.user_id, e)
    return result


def _day_of(ts: int | None) -> date | None:
    if ts is None or ts <= 0:
        return None
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc).date()
    except (OverflowError, OSError, ValueError):
        return None


async def process_push(db, conn, items: list[dict]) -> dict:
    """A notification's items for one link: the days it names (bounded: PUSH_DAYS_MAX back at most) read again,
    nights for a sleep summary, weigh-ins for a weigh-in."""
    today = _today()
    floor = today - timedelta(days=PUSH_DAYS_MAX)
    spans: dict[int, tuple[date, date]] = {}
    for item in items:
        appli = _int(item.get("appli"))
        if appli not in NOTIFY_APPLIS:
            continue
        a = _day_of(_int(item.get("startdate"))) or today - timedelta(days=RECENT_DAYS)
        b = _day_of(_int(item.get("enddate"))) or today
        a, b = max(min(a, b), floor), min(max(a, b) + timedelta(days=1), today + timedelta(days=1))
        if appli in spans:
            a, b = min(a, spans[appli][0]), max(b, spans[appli][1])
        spans[appli] = (a, b)
    result: dict = {}
    async with base.http_client() as client:
        reader = Reader(db, conn, client)
        if APPLI_SLEEP in spans:
            result["nights"] = await read_nights(db, conn, reader, *spans[APPLI_SLEEP])
        if APPLI_WEIGHT in spans and not (result.get("nights") or {}).get("no_consent"):
            result["weighs"] = await read_weighs(db, conn, reader, *spans[APPLI_WEIGHT])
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
        logger.warning("Withings official pull failed for user %d: %r", conn.user_id, e)
        await db.rollback()
        conn.last_error = str(e) if isinstance(e, base.ConnectorError) else "Withings ne répond pas pour l’instant."
        outcome = {"ok": False, "error": conn.last_error}
    conn.sync_claimed_at = None
    await db.commit()
    return outcome
