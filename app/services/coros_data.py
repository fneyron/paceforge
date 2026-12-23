"""COROS data in PaceForge under the « COROS API and Data Sharing Agreement » (accepted 1 Dec 2026): what goes when the
athlete lets COROS go, where it is said that data came from COROS, and from which watch.

The contract calls « COROS Data » anything that came through the COROS platform: both paths are covered, the MCP
link (services.coros, coros_connections) and the official Partner API connection (connectors.coros_partner,
official_connections, provider « coros »).

Deletion (art. 9.5: within 24 h of a revocation; 7.2: never kept 90 days after it; 23.5: 30 days after the contract
ends), by `erase`, as soon as no COROS link of either kind remains for the athlete:
- the health rows of source « COROS » (both paths write that label);
- the activities COROS brought: a row only COROS has goes; a row whose fields COROS wrote (raw_data.source « coros »)
  but that another watch also linked goes too — nothing records which of its values that watch would have given, so
  the row is deleted and that service brings the outing back at its next read of that period; a row another service
  owns (Strava's, another watch's) stays, without its COROS id, and on a Strava row every measurement column is put
  back to Strava's own value (its raw_data holds Strava's answer: a value COROS filled in where Strava had none
  goes), laps not in Strava's shape (COROS's or a FIT file's) go, the cached derived values are computed again;
- what was derived from them and stored: a plan session done with a deleted activity is undone (« faite » again only
  if another source brings the run back; ticked « Fait » by hand stays ticked), a race result matched to a deleted
  activity goes, and the « Adapter à ma forme » low mornings read from Santé are cleared (the option stays on).
Callers: « Déconnecter » on both paths (the web, the app's screen), COROS's deauthorization push, the withdrawal of
the health consent, and `sweep` (hourly, beat): any COROS data left for an athlete without a COROS link (a sync that
finished after the disconnect, a failed request) goes within the hour, and a link left « à reconnecter » with nothing
received for STALE_LINK_DAYS (a revocation made on COROS's side looks like that) is let go and its data with it.
Backups (8 weeks at most) are not touched: they age out well within the 90 days of art. 7.2.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import Activity
from app.models.coaching import CoachingSession
from app.models.coros import CorosConnection
from app.models.health import HealthMetric
from app.models.official_connection import OfficialConnection
from app.models.route import Route

logger = logging.getLogger(__name__)

SOURCE = "COROS"
PROVIDER = "coros"
STALE_LINK_DAYS = 60  # under the 90 days of art. 7.2, with a month of margin for the hourly sweep and backups
OTHER_IDS = ("strava_activity_id", "garmin_activity_id", "wahoo_activity_id", "polar_activity_id")
# what COROS writes in a row's raw_data (services.coros, connectors.coros_partner)
COROS_KEYS = ("detail", "lap_data", "format", "multisport", "label", "code")
# the measurement columns a Strava row may hold from a watch (activity_sources.merge_twins, adopt_watch_twin): put
# back to Strava's own value, which its raw_data keeps (strava_activities.activity_from_strava)
STRAVA_MEASURES = ("distance", "moving_time", "elapsed_time", "total_elevation_gain", "average_speed", "max_speed",
                   "average_heartrate", "max_heartrate", "average_cadence", "average_watts", "max_watts",
                   "weighted_average_watts", "suffer_score", "calories")
NOT_NULL = {"distance": 0.0, "moving_time": 0, "elapsed_time": 0, "total_elevation_gain": 0.0}
# a device name, when the data names one (the official push's summary, assumed names; Strava's detail: device_name)
DEVICE_KEYS = ("deviceName", "device_name", "productName", "product_name", "deviceModel", "device")

LINE = "Données fournies par COROS"
FITNESS_ONLY = "Pour la forme et la performance uniquement : ce n’est pas un avis médical."


# ── links ───────────────────────────────────────────────────────────────────

async def linked(db: AsyncSession, user_id: int) -> bool:
    """Whether a COROS link of either kind remains (to reconnect included: no revocation is known)."""
    mcp = await db.scalar(select(exists().where(CorosConnection.user_id == user_id)))
    official = await db.scalar(select(exists().where(OfficialConnection.user_id == user_id,
                                                     OfficialConnection.provider == PROVIDER)))
    return bool(mcp or official)


# ── deletion ────────────────────────────────────────────────────────────────

def _strava_lap(lap) -> bool:
    return isinstance(lap, dict) and "id" in lap  # Strava's laps carry their id; COROS's and a FIT file's never do


def _strip(act: Activity) -> None:
    """A row another service owns: its COROS id, COROS's payload and what COROS may have filled in go."""
    act.coros_activity_id = None
    if (act.watch_json or {}).get("source") == PROVIDER:
        act.watch_json = None
    raw = dict(act.raw_data or {})
    coros_own = raw.get("source") == "coros"
    for key in COROS_KEYS:
        if coros_own or key in ("detail", "lap_data"):
            raw.pop(key, None)
    if act.strava_activity_id is not None:
        for column in STRAVA_MEASURES:
            value = raw.get(column)
            setattr(act, column, value if value is not None else NOT_NULL.get(column))
        laps = act.laps
        if isinstance(laps, list) and not all(_strava_lap(x) for x in laps):
            act.laps = None
        act.computed_metrics = None
        raw.pop("paceforge_dplus", None)
        raw.pop("paceforge_heat", None)
    revision = raw.get("paceforge_revision", 0)
    raw["paceforge_revision"] = (revision if type(revision) is int and revision >= 0 else 0) + 1
    act.raw_data = raw


async def erase(db: AsyncSession, user_id: int, *, force: bool = False) -> dict | None:
    """Delete this athlete's COROS data (module docstring). None, and nothing touched, while a COROS link remains
    (unless `force`: the caller lets that link go in the same transaction). Flushes, never commits."""
    if not force and await linked(db, user_id):
        return None
    result = await db.execute(delete(HealthMetric).where(
        HealthMetric.user_id == user_id, HealthMetric.source == SOURCE))
    health = getattr(result, "rowcount", 0) or 0
    rows = (await db.execute(select(Activity).where(
        Activity.user_id == user_id, Activity.coros_activity_id.is_not(None)))).scalars().all()
    gone, stripped = [], 0
    for act in rows:
        others = any(getattr(act, c) is not None for c in OTHER_IDS)
        if not others or (act.strava_activity_id is None and (act.raw_data or {}).get("source") == "coros"):
            gone.append(act.id)
        else:
            _strip(act)
            stripped += 1
    if gone:
        await db.execute(update(CoachingSession).where(
            CoachingSession.activity_id.in_(gone), CoachingSession.status == "done",
            CoachingSession.manual.is_(False)).values(status="planned", activity_id=None, done_minutes=None))
        await db.execute(update(CoachingSession).where(CoachingSession.activity_id.in_(gone))
                         .values(activity_id=None, done_minutes=None))
        await db.execute(update(Route).where(Route.result_activity_id.in_(gone))
                         .values(result_activity_id=None, result_json=None))
        await db.execute(delete(Activity).where(Activity.id.in_(gone)))
    if health:
        await _clear_form(db, user_id)
    await db.flush()
    out = {"health": health, "deleted": len(gone), "stripped": stripped}
    if health or gone or stripped:
        logger.info("COROS data of user %d erased: %s", user_id, out)
    return out


async def _clear_form(db: AsyncSession, user_id: int) -> None:
    """The low mornings the plan kept from Santé (COROS nights among them) go; the option stays as the athlete set it."""
    from app.services import coaching

    plan = await coaching.get_plan(db, user_id)
    if plan is None or (plan.form_on_at is None and plan.form_state is None):
        return
    on_at = plan.form_on_at
    await coaching.clear_form(db, user_id)
    plan.form_on_at = on_at


async def let_go(db: AsyncSession, user_id: int) -> dict | None:
    """Both links forgotten (no call to COROS: the caller already told it, or COROS told us) and the data erased."""
    from app.services import coros_watch

    await coros_watch.forget(db, user_id)
    await db.execute(delete(CorosConnection).where(CorosConnection.user_id == user_id))
    await db.execute(delete(OfficialConnection).where(OfficialConnection.user_id == user_id,
                                                      OfficialConnection.provider == PROVIDER))
    return await erase(db, user_id, force=True)


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


async def stale_links(db: AsyncSession, now: datetime) -> set[int]:
    """Athletes whose COROS link is « à reconnecter » with nothing received for STALE_LINK_DAYS."""
    limit = now - timedelta(days=STALE_LINK_DAYS)
    out = set()
    for c in (await db.execute(select(CorosConnection).where(CorosConnection.needs_reauth.is_(True)))).scalars():
        if (_aware(c.last_sync_at) or _aware(c.connected_at) or now) < limit:
            out.add(c.user_id)
    for o in (await db.execute(select(OfficialConnection).where(
            OfficialConnection.provider == PROVIDER, OfficialConnection.status != "active"))).scalars():
        stamps = [t for t in (_aware(o.last_push_at), _aware(o.last_sync_at)) if t is not None]
        if (max(stamps) if stamps else _aware(o.created_at) or now) < limit:
            out.add(o.user_id)
    return out


async def sweep(db: AsyncSession, now: datetime | None = None) -> dict:
    """The hourly safety net: COROS data of athletes with no COROS link, and stale links with theirs. Commits per
    athlete (one failure never holds the others back)."""
    now = now or datetime.now(timezone.utc)
    mcp = select(CorosConnection.user_id)
    official = select(OfficialConnection.user_id).where(OfficialConnection.provider == PROVIDER)
    holders = set((await db.execute(select(HealthMetric.user_id).distinct().where(
        HealthMetric.source == SOURCE))).scalars())
    holders |= set((await db.execute(select(Activity.user_id).distinct().where(
        Activity.coros_activity_id.is_not(None)))).scalars())
    linked_ids = set((await db.execute(mcp)).scalars()) | set((await db.execute(official)).scalars())
    orphans = holders - linked_ids
    stale = await stale_links(db, now)
    erased = released = 0
    for user_id in sorted(orphans | stale):
        try:
            if user_id in stale:
                await let_go(db, user_id)
                released += 1
            else:
                await erase(db, user_id)
            await db.commit()
            erased += 1
        except Exception:
            await db.rollback()
            logger.exception("COROS data of user %d not erased (the next sweep tries again)", user_id)
    return {"erased": erased, "released": released}


# ── attribution (art. 14.5) ─────────────────────────────────────────────────

def device_model(raw: dict | None) -> str | None:
    """The COROS watch a session names, exactly as its data says it; None when it names none (never guessed). A name
    from another service's record (Strava's device_name) counts only when it is a COROS one."""
    raw = raw or {}
    own = raw.get("source") == "coros"
    for key in DEVICE_KEYS:
        value = raw.get(key)
        if not isinstance(value, str):
            continue
        name = " ".join(value.split())[:60]
        if name and (own or name.upper().startswith("COROS")):
            return name
    return None


def activity_source(act) -> dict | None:
    """{"line", "model"} for a session COROS brought (its id on the row), else None."""
    if getattr(act, "coros_activity_id", None) is None:
        return None
    model = device_model(getattr(act, "raw_data", None))
    return {"line": LINE + (f" · {model}" if model else ""), "model": model}


async def uses_coros(db: AsyncSession, user_id: int, *, since_days: int = 120) -> dict:
    """What of COROS a page built from the athlete's recent data may show: its nights (rows of source COROS) and its
    sessions (a COROS id), within `since_days`."""
    nights, sessions = (await db.execute(select(*uses_clauses(user_id, since_days)))).one()  # one statement
    return uses_dict(nights, sessions)


def uses_clauses(user_id: int, since_days: int = 120) -> tuple:
    """The two EXISTS of `uses_coros`, for a page that asks several sources in one statement (Santé's budget)."""
    since = datetime.now(timezone.utc) - timedelta(days=since_days)
    nights_q = exists().where(HealthMetric.user_id == user_id, HealthMetric.source == SOURCE,
                              HealthMetric.date >= since.date())
    sessions_q = exists().where(Activity.user_id == user_id, Activity.coros_activity_id.is_not(None),
                                Activity.start_date >= since)
    return nights_q, sessions_q


def uses_dict(nights, sessions) -> dict:
    return {"nights": bool(nights), "sessions": bool(sessions), "any": bool(nights or sessions)}

