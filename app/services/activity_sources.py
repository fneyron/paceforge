"""One row per outing, whichever service brought it first.

Strava, Garmin, COROS, Wahoo and Polar can each send the same session. The first one in
creates the row; the others only attach their id to it:
- a watch (Garmin, COROS, Wahoo, Polar) finding the outing already there links its id to
  that row (`find_twin`);
- Strava finding a watch-only row of the outing takes it over: Strava's fields
  (splits, name…) replace the watch's, the watch ids stay
  (`adopt_watch_twin`);
- rows that were saved twice before this rule existed are merged
  (`merge_twins`).
The outing test is activity_dedupe's: same sport family, starts within 3 min,
distances within 15 % (or no distance on either and durations within 15 %).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import Activity
from app.models.route import Route
from app.services import garmin_data
from app.services.activity_dedupe import _DUP_DISTANCE_TOL, _DUP_WINDOW_S, _same_family

WATCH_IDS = ("garmin_activity_id", "coros_activity_id", "wahoo_activity_id", "polar_activity_id")
KEEP = {"id", "created_at", "watch_json", *WATCH_IDS}  # what Strava never overwrites on a watch row


# what a watch says of an outing, kept apart once Strava's values take the row (Activity.watch_json)
WATCH_FIELDS = ("distance", "moving_time", "elapsed_time", "total_elevation_gain", "average_heartrate",
                "max_heartrate", "average_speed", "max_speed", "calories")


def watch_copy(source: str, fields: dict) -> dict:
    """`fields` (a watch's session, by column) as Activity.watch_json keeps it, without what the watch did not say."""
    start = fields.get("start_date")
    return {"source": source, "sport_type": fields.get("sport_type"),
            "start_date": _aware(start).astimezone(timezone.utc).isoformat() if start else None,
            **{k: fields[k] for k in WATCH_FIELDS if fields.get(k)}}


# what else a copy may hold: the watch's laps, its sport code (COROS's calls ask for it), what was read once for it
COPY_EXTRAS = ("laps", "code", "detail", "lap_data")


def copy_of_row(row: Activity) -> dict | None:
    """The copy of a row Strava never wrote on; None when a value on it may be Strava's (its payload names itself:
    `resource_state`) or no watch brought it. COROS's keeps its laps and what was read once for the session."""
    if row.strava_activity_id is not None or "resource_state" in (row.raw_data or {}):
        return None
    source = next((k.removesuffix("_activity_id") for k in WATCH_IDS if getattr(row, k) is not None), None)
    if source is None:
        return None
    copy = watch_copy(source, {k: getattr(row, k) for k in ("sport_type", "start_date", *WATCH_FIELDS)})
    if source == "coros":
        held = {**(row.raw_data or {}), "laps": row.laps}
        copy |= {k: held[k] for k in COPY_EXTRAS if held.get(k) is not None}
    return copy


def same_outing(a_sport: str, a_dist: float | None, a_time: float | None,
                b_sport: str, b_dist: float | None, b_time: float | None) -> bool:
    """Starts are checked by the caller (the 3 min window of the query)."""
    if not _same_family(a_sport, b_sport):
        return False
    da, db_ = a_dist or 0, b_dist or 0
    big = max(da, db_)
    if big > 0:
        return abs(da - db_) / big <= _DUP_DISTANCE_TOL
    ta, tb = a_time or 0, b_time or 0  # no distance (strength, yoga…): the durations agree
    return max(ta, tb) > 0 and abs(ta - tb) / max(ta, tb) <= _DUP_DISTANCE_TOL


async def find_twin(db: AsyncSession, user_id: int, sport: str, start: datetime, distance: float | None,
                    moving: float | None, *where) -> Activity | None:
    """The athlete's row of the same outing among those matching `where`, the closest start first."""
    window = timedelta(seconds=_DUP_WINDOW_S)
    rows = (await db.execute(select(Activity).where(
        Activity.user_id == user_id, Activity.start_date >= start - window,
        Activity.start_date <= start + window, *where))).scalars().all()
    rows = [r for r in rows if same_outing(r.sport_type, r.distance, r.moving_time, sport, distance, moving)]
    return min(rows, key=lambda r: abs((_aware(r.start_date) - _aware(start)).total_seconds()), default=None)


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


async def adopt_watch_twin(db: AsyncSession, activity: Activity) -> Activity:
    """A new Strava session (not added yet): the watch-only row of the same
    outing takes Strava's id and fields and is returned; else `activity` is
    added and returned."""
    twin = None
    if activity.start_date is not None:
        twin = await find_twin(db, activity.user_id, activity.sport_type, activity.start_date, activity.distance,
                               activity.moving_time, Activity.strava_activity_id.is_(None))
    if twin is not None:
        # claimed under a row lock, still without a Strava id: a parallel worker taking it over for
        # the other recording of the outing (watch and phone) must not overwrite this one
        twin = (await db.execute(select(Activity).where(
            Activity.id == twin.id, Activity.strava_activity_id.is_(None))
            .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if twin is None:
        db.add(activity)
        return activity
    twin.watch_json = copy_of_row(twin) or twin.watch_json
    revision = (twin.raw_data or {}).get("paceforge_revision", 0)
    old_raw = twin.raw_data
    for col in Activity.__table__.columns.keys():
        value = getattr(activity, col)
        if col not in KEEP and value is not None:
            setattr(twin, col, value)
    # the Garmin contract: a row that held Garmin's values keeps saying so (garmin_data.carry)
    twin.raw_data = {**garmin_data.carry(old_raw, twin.raw_data),
                     "paceforge_revision": (revision if type(revision) is int and revision >= 0 else 0) + 1}
    return twin


async def merge_twins(db: AsyncSession, user_id: int, since: datetime) -> int:
    """Watch-only rows whose outing Strava saved apart (the watch came first,
    before Strava rows took them over): their ids move to Strava's row and the
    watch row goes. Returns how many were merged."""
    watch_rows = (await db.execute(select(Activity).where(
        Activity.user_id == user_id, Activity.strava_activity_id.is_(None),
        Activity.start_date >= since))).scalars().all()
    merged = 0
    for w in watch_rows:
        ids = {k: getattr(w, k) for k in WATCH_IDS if getattr(w, k) is not None}
        if not ids:
            continue
        free = [getattr(Activity, k).is_(None) for k in ids]
        s = await find_twin(db, user_id, w.sport_type, w.start_date, w.distance, w.moving_time,
                            Activity.strava_activity_id.is_not(None), *free)
        if s is None:
            continue
        s.watch_json = copy_of_row(w) or w.watch_json or s.watch_json
        # what the watch measured and Strava's row lacks (HR, power, calories…) stays
        keep = {c: getattr(w, c) for c in Activity.__table__.columns.keys()
                if c not in KEEP | {"strava_activity_id", "raw_data", "name", "sport_type", "start_date"}
                and getattr(w, c) is not None and not getattr(s, c)}
        # Preserve a real race association before deleting its watch copy; a planned route alone proves nothing.
        routes = (await db.execute(select(Route).where(
            Route.user_id == user_id, Route.result_activity_id == w.id))).scalars().all()
        for route in routes:
            route.result_activity_id = s.id
            if route.result_json:
                route.result_json = {**route.result_json, "activity_id": s.id}
        revisions = [(a.raw_data or {}).get("paceforge_revision", 0) for a in (w, s)]
        w_raw = dict(w.raw_data or {})
        revision = max(v if type(v) is int and v >= 0 else 0 for v in revisions)
        await db.delete(w)  # its ids are unique: free them first
        await db.flush()
        for k, v in {**keep, **ids}.items():
            setattr(s, k, v)
        s.raw_data = {**garmin_data.carry(w_raw, s.raw_data), "paceforge_revision": revision + 1}
        merged += 1
    if merged:
        await db.flush()
    return merged
