"""Zwift and MyWhoosh, through Intervals.icu: the plan's coming rides put in the athlete's Intervals.icu calendar, which
both read (owner, 22 Dec 2026: « Fait les connecteurs my woosh »; 26 Dec 2026: « Connecte zwift aussi »;
docs/official-connectors.md › « Zwift et MyWhoosh »). One link for the two: the athlete links Intervals.icu once here.

Why Intervals.icu for Zwift: Zwift's Training API is given to partners only, and Zwift takes no new partner until
spring 2027 (its forum, 14 Nov 2026: « we will not be able to add any new API partners at this time »). Intervals.icu
is one of its partners since 4 Dec 2024: an athlete who links Zwift in Intervals.icu's settings finds the planned
workouts of the coming week in Zwift (home page the day itself, Workouts › Custom › Intervals.icu), targets in share
of the FTP. The way back is Strava's too: Zwift sends its rides there.

Why Intervals.icu: MyWhoosh publishes no API. What it offers its riders (its « Connections » page) is to link their
Intervals.icu account, whose planned workouts of the next 7 days it then shows in its own calendar. The way back needs
nothing here: MyWhoosh sends its rides to Strava, which PaceForge already reads (VirtualRide).

One more target of services/watch_targets (the same names as garmin_training: granted, workout, digest, Api and its
errors), which decides what is sent and when. Its two differences: `sends` (the rides of the plan only, never a race, an
event, a fixed or a declared session: their content is not the plan's) and WINDOW_DAYS (what MyWhoosh reads).

What Intervals.icu publishes (its OpenAPI at intervals.icu/api/v1/docs, its forum's OAuth page, read 22 Dec 2026):
- OAuth 2.0 authorization code: /oauth/authorize (client_id, redirect_uri, scope, state), the code exchanged within two
  minutes at /api/oauth/token (form: client_id, client_secret, code) → {access_token, scope, athlete: {id, name}}. No
  refresh token. Its API terms (3.1, 8.2) forbid an app of several athletes to ask for their personal keys: OAuth only.
- scope CALENDAR:WRITE; DELETE /api/v1/disconnect-app takes PaceForge's access back.
- POST /api/v1/athlete/0/events/bulk?upsert=true: a list of events, each updated when this application already made one
  with its `external_id`, else created; a planned workout is category WORKOUT, its content a .zwo in `file_contents`.
- DELETE /api/v1/athlete/0/events/{id}.
ASSUMED until a first real sending: a 403 is an access withdrawn.

The workout: Zwift's .zwo, power in share of the FTP, so MyWhoosh applies the FTP its own profile holds and no health
data leaves. Each effort and each recovery is a step of its own, at the middle of its zone (coaching_view.POWER, what
« Prévu » says), neither a repeat block nor a ramp: MyWhoosh's riders report both misread. No free text for the same
reason: Intervals.icu reads a description as workout steps.
"""
import hashlib
import json
import logging
import re
import xml.etree.ElementTree as ET
from datetime import timedelta
from urllib.parse import quote, urlencode

import httpx

from app.config import settings
from app.connectors import base

logger = logging.getLogger(__name__)

PROVIDER, NAME = "mywhoosh", "Zwift et MyWhoosh"
PKCE = False
HEALTH = False  # nothing read, no health data sent
BACKFILL = False
SCOPES = "CALENDAR:WRITE"
REFRESH_MARGIN = timedelta(0)  # no refresh token: a token works until it is withdrawn
CONNECTED = ("Intervals.icu relié. Tes séances vélo des 7 prochains jours y arrivent dans quelques minutes : relie aussi "
             "Intervals.icu à Zwift ou à MyWhoosh pour les y retrouver.")
EXPIRED = "L’accès à Intervals.icu a été retiré : reconnecte-toi."
WINDOW_DAYS = 7  # what MyWhoosh reads of the Intervals.icu calendar, and what Intervals.icu sends to Zwift

API_PATHS = {
    "authorize": "/oauth/authorize",
    "token": "/api/oauth/token",
    "upsert": "/api/v1/athlete/0/events/bulk",
    "events": "/api/v1/athlete/0/events",
    "disconnect": "/api/v1/disconnect-app",
}


def urls() -> dict[str, str]:
    root = settings.INTERVALS_BASE_URL.rstrip("/")
    return base.endpoints({key: root + path for key, path in API_PATHS.items()}, settings.INTERVALS_URLS)


# ── OAuth ───────────────────────────────────────────────────────────────────

def authorize_url(state: str, challenge: str | None = None) -> str:
    return urls()["authorize"] + "?" + urlencode(
        {"client_id": settings.INTERVALS_CLIENT_ID, "redirect_uri": base.redirect_uri(PROVIDER), "scope": SCOPES,
         "state": state}, quote_via=quote)


async def exchange(client: httpx.AsyncClient, code: str, verifier: str | None = None) -> dict:
    return await base.token_request(client, urls()["token"], {
        "client_id": settings.INTERVALS_CLIENT_ID, "client_secret": settings.INTERVALS_CLIENT_SECRET, "code": code})


async def refresh(client: httpx.AsyncClient, refresh_token: str, current: str | None = None) -> dict:
    raise base.TokenError("invalid_grant")  # Intervals.icu gives no refresh token


async def identify(client: httpx.AsyncClient, tokens: dict,
                   account_id: int | None = None) -> tuple[str | None, str | None]:
    """(Intervals.icu athlete id, the scopes granted), both in the token's own answer."""
    athlete = tokens.get("athlete")
    uid = athlete.get("id") if isinstance(athlete, dict) else None
    return (str(uid)[:128] if uid not in (None, "") else None), str(tokens.get("scope") or SCOPES)


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"}


async def deregister(client: httpx.AsyncClient, conn, token: str) -> None:
    r = await client.delete(urls()["disconnect"], headers=_bearer(token))
    if r.status_code not in (200, 202, 204):
        logger.info("Intervals.icu disconnect-app answered %s", r.status_code)


def granted(scopes: str | None) -> bool:
    return SCOPES in re.split(r"[\s,]+", scopes or "")


def missing_permissions(scopes: str | None) -> list[str]:
    return [] if granted(scopes) else ["calendrier"]


# ── the workout ─────────────────────────────────────────────────────────────

def sends(row) -> bool:
    """A ride whose content is the plan's."""
    from app.services import coaching_plan as cp

    s = row.structure
    return cp.is_bike(s) and row.kind != cp.RACE and not cp.is_held(s) and not cp.is_declared(s)


def power(level: int) -> float:
    """A level's share of the FTP: the middle of its zone; the recovery just under its ceiling of 55 %."""
    from app.services.coaching_view import POWER

    low, high = POWER.get(level, POWER[2])
    return 0.5 if low == 0 else round((low + high) / 200, 2)


def blocks(row) -> list[tuple[int, float]]:
    """[(seconds, share of the FTP)] of the whole session, no recovery after the last effort."""
    out: list[tuple[float, int]] = []
    for step in (row.structure or {}).get("steps") or []:
        level = int(step.get("level") or 2)
        if step.get("t") == "bloc":
            from app.services import coaching_plan as cp

            out += [(minutes, lvl) for minutes, lvl, _rest in cp.run_of(step)]
        elif step.get("min"):
            out.append((float(step["min"]), level))
    said = [(round(minutes * 60), power(level)) for minutes, level in out if minutes > 0]
    return said or [(round(float(row.minutes) * 60), power(2))]


def zwo(row, name: str) -> str:
    root = ET.Element("workout_file")
    for tag, text in (("author", "PaceForge"), ("name", name), ("description", ""), ("sportType", "bike")):
        ET.SubElement(root, tag).text = text
    steps = ET.SubElement(root, "workout")
    for seconds, share in blocks(row):
        ET.SubElement(steps, "SteadyState", Duration=str(seconds), Power=f"{share:.2f}")
    return ET.tostring(root, encoding="unicode")


def workout(row, *, reference: float | None = None, critical=None, goal=None, pace_on: bool = False) -> dict:
    """The Intervals.icu event of a session. Its day is part of it: a session moved is an event rewritten."""
    from app.connectors.garmin_training import name

    title = name(row, goal)
    return {"external_id": f"paceforge-{row.id}", "category": "WORKOUT", "type": "Ride",
            "start_date_local": f"{row.day.isoformat()}T00:00:00", "name": title,
            "filename": f"paceforge-{row.id}.zwo", "file_contents": zwo(row, title)}


def digest(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# ── the calls ───────────────────────────────────────────────────────────────

class Stop(base.ConnectorError):
    """Intervals.icu cannot be asked now: the rest waits for a later try."""


class Refused(base.ConnectorError):
    """Never raised (a 403 marks the link « à reconnecter »): services/watch_targets reads the name."""


class Rejected(base.ConnectorError):
    """Another 4xx: this session is not taken as it is written; the others are."""


class Gone(base.ConnectorError):
    """The event is no longer at Intervals.icu."""


class Api:
    """What services/watch_targets asks of a target. An event is a workout and its day at once: scheduling and
    unscheduling ask nothing more."""

    def __init__(self, db, conn, client: httpx.AsyncClient):
        self.db, self.conn, self.client = db, conn, client
        self.calls = 0

    async def _send(self, method: str, url: str, **kw) -> httpx.Response:
        token = await base.access_token(self.db, self.conn, self.client)
        self.calls += 1
        try:
            r = await self.client.request(method, url, headers=_bearer(token), **kw)
        except httpx.HTTPError as e:
            raise Stop("Intervals.icu ne répond pas pour l’instant.") from e
        if r.status_code in (401, 403):
            raise await base.mark_reauth(self.db, self.conn, EXPIRED)
        if r.status_code == 404 and method == "DELETE":
            raise Gone("404")
        if r.status_code >= 400:
            logger.warning("Intervals.icu %s answered %d: %s", method, r.status_code, r.text[:200])
            if r.status_code < 500 and r.status_code not in (408, 429):
                raise Rejected(f"Intervals.icu a refusé la séance ({r.status_code}) : {r.text[:200]}")
            raise Stop(f"Intervals.icu répond {r.status_code}.")
        return r

    async def create(self, payload: dict) -> int:
        """The event made, or rewritten when Intervals.icu already holds this session's (its external_id)."""
        r = await self._send("POST", urls()["upsert"], params={"upsert": "true"}, json=[payload])
        try:
            return int(r.json()[0]["id"])
        except (ValueError, KeyError, TypeError, IndexError) as e:
            raise Stop("Intervals.icu n’a pas renvoyé la séance créée.") from e

    async def update(self, workout_id: int, payload: dict) -> None:
        if await self.create(payload) != workout_id:  # deleted there meanwhile, made again under another id
            raise Gone(str(workout_id))

    async def delete(self, workout_id: int) -> None:
        await self._send("DELETE", f"{urls()['events']}/{workout_id}")

    async def schedule(self, workout_id: int, day) -> int:
        return workout_id

    async def reschedule(self, schedule_id: int, workout_id: int, day) -> None:
        return None

    async def unschedule(self, schedule_id: int) -> None:
        return None

    async def permissions(self) -> str | None:
        return None
