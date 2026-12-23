"""COROS's sessions as PaceForge activities (Activity): the session list imported (a COROS-only session, or merged
with its Strava / Garmin twin), its detail and laps read once each (apply_details), and a session revised when
COROS changes it. services.coros calls these at each sync."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import Activity
from app.services import activity_env
from app.services.activity_sources import find_twin, merge_twins, watch_copy
from app.services.coros_parse import MULTISPORT, RECORD_FORMAT, session_fields

logger = logging.getLogger(__name__)

ACTIVITY_BACKFILL_DAYS = 180  # the sessions' history, as Garmin's
DETAIL, LAPS = "detail", "lap_data"  # raw_data keys: what was read once for a session only COROS has
REVISION = "paceforge_revision"
KEPT = (DETAIL, LAPS, activity_env.ENV_KEY, REVISION, "paceforge_heat", "paceforge_dplus")


def _as_utc(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


async def import_sessions(db: AsyncSession, user_id: int, records: list[dict],
                          utc_offset: float | None) -> tuple[dict, list[tuple[int | None, int, bool, bool]]]:
    """COROS sessions into Activity, one row per outing (activity_sources): the
    one already imported is kept current; a session another service already
    brought only gets its COROS id; else a new row. Returns the counts and the
    sessions only COROS has whose detail (D+) or laps (max HR) are still to read,
    newest first: (labelId, code, detail missing, laps missing)."""
    inserted = linked = updated = 0
    starts = []
    for rec in records:
        f = session_fields(rec, utc_offset)
        if not f:
            continue
        starts.append(f["start_date"])
        act = (await db.execute(select(Activity).where(
            Activity.coros_activity_id == f["coros_activity_id"]))).scalar_one_or_none()
        if act is not None and act.user_id != user_id:
            continue
        if rec.get("code") in MULTISPORT:
            n = await _multisport(db, user_id, f, act)
            if n == "linked":
                linked += 1
                continue
            if n == "kept":
                continue
        if act is None:
            twin = await find_twin(db, user_id, f["sport_type"], f["start_date"], f["distance"], f["moving_time"],
                                   Activity.coros_activity_id.is_(None))
            if twin is not None:
                twin.coros_activity_id = f["coros_activity_id"]
                _keep_copy(twin, f)
                linked += 1
            else:
                db.add(Activity(user_id=user_id, **f))
                inserted += 1
        elif _coros_only(act):  # COROS's own row: kept current, what was read once for it kept
            before = _session_snapshot(act)
            old = act.raw_data or {}
            detail = old.get(DETAIL)
            from_detail = {"total_elevation_gain", "moving_time", "elapsed_time", "average_speed"}
            for k, v in f.items():
                if detail is not None and k in from_detail:  # the detail is more precise than the list
                    continue
                setattr(act, k, v)
            act.raw_data = {**f["raw_data"], **{k: old[k] for k in KEPT if k in old}}
            _revise_session(act, before)
            updated += 1
        else:
            _keep_copy(act, f)
    await db.flush()
    merged = await merge_twins(db, user_id, min(starts)) if starts else 0
    rows = (await db.execute(select(Activity).where(
        Activity.user_id == user_id, Activity.coros_activity_id.is_not(None),
        Activity.strava_activity_id.is_(None), Activity.garmin_activity_id.is_(None))
        .order_by(Activity.start_date.desc()))).scalars().all()
    todo = []
    for a in rows:
        raw = a.raw_data or {}
        if DETAIL not in raw or LAPS not in raw:
            todo.append((a.coros_activity_id, raw.get("code") or 100, DETAIL not in raw, LAPS not in raw))
    return {"inserted": inserted, "linked": linked, "updated": updated, "merged": merged}, todo


async def sessions_upgraded(db: AsyncSession, user_id: int) -> bool:
    """False while the sessions only COROS has, of the 180 days a history
    reads, were all read before their « Start Coordinates » were (no
    RECORD_FORMAT): the history is then read once more (3 calls). Older ones,
    or none, never ask again (as health.nights_upgraded)."""
    fmt = Activity.raw_data["format"].as_integer()
    base = (Activity.user_id == user_id, Activity.coros_activity_id.is_not(None),
            Activity.strava_activity_id.is_(None), Activity.garmin_activity_id.is_(None))
    since = datetime.now(timezone.utc) - timedelta(days=ACTIVITY_BACKFILL_DAYS)
    old = (await db.execute(select(func.count(Activity.id)).where(
        *base, Activity.start_date >= since, fmt.is_distinct_from(RECORD_FORMAT)))).scalar()
    if not old:
        return True
    return bool((await db.execute(select(func.count(Activity.id)).where(*base, fmt == RECORD_FORMAT))).scalar())


def _keep_copy(act: Activity, f: dict) -> None:
    """COROS's own values of an outing Strava has too (Activity.watch_json); another watch's copy stays."""
    if act.strava_activity_id is None or (act.watch_json or {}).get("source") not in (None, "coros"):
        return
    copy = watch_copy("coros", f)
    if act.watch_json != copy:
        act.watch_json = copy


def _coros_only(act: Activity) -> bool:
    return act.strava_activity_id is None and act.garmin_activity_id is None


def _session_snapshot(act: Activity) -> dict:
    return {"start_date": _as_utc(act.start_date), **{key: getattr(act, key) for key in (
        "sport_type", "name", "distance", "moving_time", "elapsed_time", "total_elevation_gain",
        "average_heartrate", "max_heartrate", "average_speed", "average_cadence", "average_watts", "laps", "raw_data")}}


def _revise_session(act: Activity, before: dict) -> None:
    """A real correction invalidates other workers' cached Santé calculations."""
    after = _session_snapshot(act)
    changed = {key for key in after if before[key] != after[key]}
    if changed:
        raw = act.raw_data or {}
        if changed - {"name", "laps", "raw_data"}:
            act.streams_data = None
            act.computed_metrics = None
            raw = {k: v for k, v in raw.items() if k not in ("paceforge_heat", "paceforge_dplus")}
        elif "laps" in changed:
            act.computed_metrics = None
        if "start_date" in changed or raw.get("start_latlng") != (before["raw_data"] or {}).get("start_latlng"):
            raw = {k: v for k, v in raw.items() if k not in (activity_env.ENV_KEY, "paceforge_heat")}
        previous = raw.get(REVISION, 0)
        revision = previous if type(previous) is int and previous >= 0 else 0
        act.raw_data = {**raw, REVISION: revision + 1}


async def _multisport(db: AsyncSession, user_id: int, f: dict, act: Activity | None) -> str | None:
    """A triathlon is one COROS record but one row per leg elsewhere: when the
    legs are there, the COROS id goes on the first and no row of its own is kept
    (« linked » or « kept »); None: no leg yet, the record is saved as one session."""
    start = f["start_date"]
    end = start + timedelta(seconds=f["elapsed_time"])
    legs = (await db.execute(select(Activity).where(
        Activity.user_id == user_id, Activity.start_date >= start - timedelta(minutes=3),
        Activity.start_date <= end, Activity.coros_activity_id.is_distinct_from(f["coros_activity_id"]))
        .order_by(Activity.start_date))).scalars().all()
    if not legs:
        return None
    if act is not None and not _coros_only(act):
        return "kept"  # already on a leg
    if act is not None:
        await db.delete(act)  # saved before the legs arrived: they replace it
        await db.flush()
    first = next((x for x in legs if x.coros_activity_id is None), None)
    if first is None:
        return "kept"
    first.coros_activity_id = f["coros_activity_id"]
    return "linked"


async def apply_details(db: AsyncSession, user_id: int, details: dict[int, dict],
                        laps: dict[int, dict] | None = None) -> int:
    """What was read for sessions only COROS has: the detail (D+, total and
    moving time, cadence, power) and the laps (the max HR of the whole
    activity: COROS's detail has none; the auto laps' time and average HR, in
    Activity.laps as Strava's laps are: what Santé's Entraînement dial reads).
    Each is kept on the session, read once even when it said nothing new."""
    laps = laps or {}
    n = 0
    for label in sorted(set(details) | set(laps)):
        act = (await db.execute(select(Activity).where(
            Activity.coros_activity_id == label, Activity.user_id == user_id))).scalar_one_or_none()
        if act is None or not _coros_only(act):
            continue
        before = _session_snapshot(act)
        if label in laps:
            lp = laps[label]
            if lp.get("hr_max"):
                act.max_heartrate = lp["hr_max"]
            if lp.get("laps"):
                act.laps = lp["laps"]
            act.raw_data = {**(act.raw_data or {}), LAPS: {k: v for k, v in lp.items() if k != "laps"}}
        if label not in details:
            _revise_session(act, before)
            n += 1
            continue
        d = details[label]
        if d.get("dplus") is not None:
            act.total_elevation_gain = d["dplus"]
        if not act.distance and d.get("km"):
            act.distance = d["km"] * 1000
        moving = round(d["km"] * d["moving_pace"]) if d.get("moving_pace") and d.get("km") else None
        if moving and moving <= (d.get("moving") or moving) * 1.02:
            act.moving_time = moving
        elif d.get("moving"):
            act.moving_time = d["moving"]
        if d.get("total"):
            act.elapsed_time = max(d["total"], act.moving_time or 0)
        if d.get("hr_max") and not (laps.get(label) or (act.raw_data or {}).get(LAPS) or {}).get("hr_max"):
            act.max_heartrate = d["hr_max"]  # the laps' whole-activity row first
        if d.get("watts"):
            act.average_watts = d["watts"]
        if d.get("cadence"):
            run = act.sport_type in ("Run", "TrailRun", "VirtualRun", "Hike", "Walk")
            act.average_cadence = d["cadence"] / 2 if run else d["cadence"]
        if act.distance and act.moving_time:
            act.average_speed = act.distance / act.moving_time
        act.raw_data = {**(act.raw_data or {}), DETAIL: d}  # read once, even when it said nothing new
        _revise_session(act, before)
        n += 1
    await db.flush()
    return n
