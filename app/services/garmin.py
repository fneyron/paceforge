"""Garmin: what remains of the former Garmin Connect link, closed on 4 Dec. 2026 (owner: « J'accepte garmin et ferme
l'ancienne »; the Garmin Connect Developer Program Agreement, art. 15.8, forbids asking for the athlete's Garmin
credentials, which that link's login did). Its login, its tokens, its HTTP client, its syncs and its status are
gone; nothing here calls Garmin.

What stays, and why:
- connection_for / disconnect on the emptied `garmin_connections` table: the official connector's « one link per
  brand » (app.connectors.base.legacy_connected, replace_legacy), the account deletion and the withdrawal of the
  consent still let a row go if one were there (the closing migration deleted them all, nothing writes one).
- SPORT_TYPES: Garmin's activity type keys, read by the official connector (app.connectors.garmin_connect._sport).
- The pure parsers of Garmin's JSON (no network): the shape the former link stored its nights, days and sessions
  in (source « Garmin »), which the history keeps and the official connector continues; the Santé, nights and
  activity tests build that stored history with them.
- closed_notice: the one sentence a former Garmin athlete sees where the block was.

Times are the athlete's local wall clock (naive), as Garmin's *Local fields are.
"""
import logging
import math
import statistics
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import Activity
from app.models.garmin import GarminConnection
from app.models.health import HealthMetric
from app.services import activity_env
from app.services.activity_sources import find_twin, merge_twins
from app.services.health import (
    HRV_METHOD,
    STAGES_READ,
    Daily,
    Sample,
    iso_min,
    nap_daily,
)
from app.services.night_measurements import FILTER_READ, select_readings

logger = logging.getLogger(__name__)

SOURCE = "Garmin"


async def connection_for(db: AsyncSession, user_id: int) -> GarminConnection | None:
    return (await db.execute(
        select(GarminConnection).where(GarminConnection.user_id == user_id))).scalar_one_or_none()


async def disconnect(db: AsyncSession, conn: GarminConnection) -> None:
    """Forget a former link's row (none should be left: the closing migration deleted them). Data stays."""
    await db.delete(conn)
    await db.flush()
    logger.info("Garmin former link forgotten for user %d", conn.user_id)


# ── parsers (pure, on Garmin's JSON; unknown shapes give nothing) ───────────

def _d(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def _f(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _local_ms(ms) -> datetime | None:
    """Garmin's *TimestampLocal: the local wall clock written as epoch ms."""
    v = _f(ms)
    if v is None:
        return None
    try:
        return datetime.fromtimestamp(v / 1000, tz=timezone.utc).replace(tzinfo=None)
    except (OverflowError, OSError, ValueError):
        return None


def _gmt(s) -> datetime | None:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "")).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


# sleepLevels activityLevel → stage
_LEVELS = {0: "deep", 1: "core", 2: "rem", 3: "awake"}


def _ms_or_iso(v) -> datetime | None:
    """A GMT time Garmin writes as epoch ms or as an ISO string."""
    if _f(v) is not None:
        return _local_ms(v)
    return _gmt(v) if isinstance(v, str) else None


def _readings(rows, value_keys, time_keys, offset: timedelta) -> list[tuple[datetime, float]]:
    """[(local time, value)] of a list of raw readings (unknown shapes skipped)."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        v = next((_f(r.get(k)) for k in value_keys if _f(r.get(k)) is not None), None)
        t = next((_ms_or_iso(r.get(k)) for k in time_keys if r.get(k) is not None), None)
        if v is not None and t is not None:
            out.append((t + offset, v))
    return sorted(out)


def parse_sleep(data) -> dict | None:
    """dailySleepData of one night (named by its wake-up day): the main sleep
    window, minutes asleep, the stage intervals when Garmin gives them, its
    timezone, and the raw readings PaceForge averages itself (heart rate, HRV,
    respiration). Sleep scores, HRV status and averages are not read."""
    if not isinstance(data, dict):
        return None
    dto = data.get("dailySleepDTO") or {}
    day = _d(dto.get("calendarDate"))
    start, end = _local_ms(dto.get("sleepStartTimestampLocal")), _local_ms(dto.get("sleepEndTimestampLocal"))
    if not day or not start or not end or not timedelta(0) < end - start <= timedelta(hours=16):
        return None
    stages = {}
    for kind, key in (("deep", "deepSleepSeconds"), ("core", "lightSleepSeconds"),
                      ("rem", "remSleepSeconds"), ("awake", "awakeSleepSeconds")):
        v = _f(dto.get(key))
        if v is not None:
            stages[kind] = round(v / 60)
    asleep = _f(dto.get("sleepTimeSeconds"))
    asleep = round(asleep / 60) if asleep else sum(stages.get(k, 0) for k in ("deep", "core", "rem")) or None
    out = {"day": day, "start": start, "end": end, "asleep": asleep, "intervals": [], "tz": None,
           "hr": [], "hrv": [], "resp": [], "resp_avg": _f(dto.get("averageRespirationValue")), "stages": stages}
    gmt_start = _f(dto.get("sleepStartTimestampGMT"))
    if gmt_start is not None:
        offset = timedelta(milliseconds=_f(dto.get("sleepStartTimestampLocal")) - gmt_start)
        out["tz"] = round(offset.total_seconds() / 60)
        for lv in data.get("sleepLevels") or []:
            if not isinstance(lv, dict):
                continue
            a, b = _gmt(lv.get("startGMT")), _gmt(lv.get("endGMT"))
            kind = _LEVELS.get(_f(lv.get("activityLevel")))
            if a and b and kind and b > a:
                out["intervals"].append((kind, a + offset, b + offset))
        out["hr"] = _readings(data.get("sleepHeartRate"), ("value",), ("startGMT",), offset)
        out["hrv"] = _readings(data.get("hrvData"), ("value",), ("startGMT",), offset)
        out["resp"] = _readings(data.get("wellnessEpochRespirationDataDTOList"), ("respirationValue", "value"),
                                ("startTimeGMT", "startGMT"), offset)
    return out


ALTITUDE_PLAUSIBLE = (-500, 9000)  # m


def parse_summary(data) -> dict | None:
    """usersummary of one day: steps, kcal and intensity minutes (the « watch
    worn » marker; stress is context only, body battery and resting HR are not read), and the
    day's average altitude where the watch was worn
    (`averageMonitoringEnvironmentAltitude`, m, barometric models; key from
    open-source Garmin clients, no live account seen: without it, the
    night's altitude comes from the activities, Santé v4.4)."""
    if not isinstance(data, dict) or not _d(data.get("calendarDate")):
        return None
    mod, vig = _f(data.get("moderateIntensityMinutes")), _f(data.get("vigorousIntensityMinutes"))
    alt = _f(data.get("averageMonitoringEnvironmentAltitude"))
    return {
        "day": _d(data["calendarDate"]),
        "steps": _f(data.get("totalSteps")),
        "stress": _f(data.get("averageStressLevel")),
        "kcal": _f(data.get("totalKilocalories")),
        "exercise": round((mod or 0) + (vig or 0)) if mod is not None or vig is not None else None,
        **({"alt": alt} if alt is not None and ALTITUDE_PLAUSIBLE[0] <= alt <= ALTITUDE_PLAUSIBLE[1] else {}),
    }


# Garmin activity type → the sport types the app knows (Strava's)
SPORT_TYPES = {
    "running": "Run", "street_running": "Run", "track_running": "Run", "treadmill_running": "Run",
    "indoor_running": "Run", "ultra_run": "Run", "obstacle_run": "Run", "virtual_run": "VirtualRun",
    "trail_running": "TrailRun",
    "cycling": "Ride", "road_biking": "Ride", "virtual_ride": "VirtualRide", "indoor_cycling": "VirtualRide",
    "mountain_biking": "MountainBikeRide", "gravel_cycling": "GravelRide", "e_bike_fitness": "EBikeRide",
    "e_bike_mountain": "EBikeRide",
    "hiking": "Hike", "walking": "Walk", "casual_walking": "Walk", "speed_walking": "Walk",
    "mountaineering": "Hike",
    "lap_swimming": "Swim", "open_water_swimming": "Swim",
    "strength_training": "WeightTraining", "yoga": "Yoga",
    "resort_skiing_snowboarding_ws": "AlpineSki", "backcountry_skiing": "BackcountrySki",
    "cross_country_skiing_ws": "NordicSki", "skate_skiing_ws": "NordicSki",
}


INDOOR_TYPES = {"treadmill_running", "indoor_running", "virtual_run", "indoor_cycling", "virtual_ride",
                "indoor_rowing"}


def activity_fields(a: dict) -> dict | None:
    """The Activity columns of one Garmin session (activitylist), in Strava's
    units (m, s, m/s, run cadence per leg); an indoor one is marked
    `trainer`, as Strava and COROS mark theirs (never « chaud », never a
    place to sleep)."""
    try:
        gid = int(a["activityId"])
        start = datetime.strptime(str(a["startTimeGMT"])[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        return None
    type_key = ((a.get("activityType") or {}).get("typeKey") or "").lower()
    elapsed = _f(a.get("elapsedDuration")) or _f(a.get("duration")) or 0
    moving = _f(a.get("movingDuration")) or _f(a.get("duration")) or elapsed
    spm = _f(a.get("averageRunningCadenceInStepsPerMinute"))
    return {
        "garmin_activity_id": gid,
        "sport_type": SPORT_TYPES.get(type_key, "Workout"),
        "name": (a.get("activityName") or "Activité Garmin")[:255],
        "start_date": start,
        "distance": _f(a.get("distance")) or 0.0,
        "moving_time": round(moving),
        "elapsed_time": round(elapsed),
        "total_elevation_gain": _f(a.get("elevationGain")) or 0.0,
        "average_speed": _f(a.get("averageSpeed")),
        "max_speed": _f(a.get("maxSpeed")),
        "average_heartrate": _f(a.get("averageHR")),
        "max_heartrate": _f(a.get("maxHR")),
        "average_cadence": spm / 2 if spm else _f(a.get("averageBikingCadenceInRevPerMinute")),
        "average_watts": _f(a.get("avgPower")),
        "max_watts": _f(a.get("maxPower")),
        "weighted_average_watts": _f(a.get("normPower")),
        "calories": _f(a.get("calories")),
        "raw_data": {**a, "source": "garmin", **({"trainer": True} if type_key in INDOOR_TYPES else {})},
    }


# ── samples and daily values ────────────────────────────────────────────────

MIN_READINGS = 12  # (H) distinct readings retained after sleep filtering


def _asleep_readings(readings, night, lo, hi) -> tuple[list[float], dict]:
    return select_readings([(t, v) for t, v in readings if lo <= v <= hi],
                           night["start"], night["end"], night["intervals"])


def night_samples(night: dict) -> list[Sample]:
    """The night's stage intervals as Garmin timed them, clipped to the main
    sleep window: the hypnogram's timeline. Without them, nothing (minutes
    laid out as blocks would be an invented timeline)."""
    out = []
    for kind, a, b in sorted(night["intervals"], key=lambda x: x[1]):
        a, b = max(a, night["start"]), min(b, night["end"])
        if b > a:
            out.append(Sample("sleep", kind, a, b, round((b - a).total_seconds() / 60, 2), SOURCE))
    return out


def _ok(value, lo: float, hi: float) -> bool:
    return isinstance(value, (int, float)) and lo <= value <= hi


def night_stages(night: dict) -> dict | None:
    """The main night's stage minutes {deep, light, rem, awake}: the DTO's
    (deep/light/rem/awake seconds), else summed from its real sleepLevels
    intervals inside the main window; None without any sleep stage."""
    st = night.get("stages") or {}
    parts = {"deep": st.get("deep"), "light": st.get("core"), "rem": st.get("rem"), "awake": st.get("awake") or 0}
    if all(parts[k] is not None for k in ("deep", "light", "rem")) and parts["deep"] + parts["light"] + parts["rem"]:
        return parts
    summed = {"deep": 0.0, "light": 0.0, "rem": 0.0, "awake": 0.0}
    for x in night_samples(night):
        summed["light" if x.kind == "core" else x.kind] += x.value
    out = {k: round(v) for k, v in summed.items()}
    return out if out["deep"] + out["light"] + out["rem"] else None


def night_dailies(night: dict, timeline: bool) -> list[Daily]:
    """PaceForge's values of one night: main sleep (with its stage minutes,
    night_stages), HRV (exp of the mean ln RMSSD), heart rate and respiration
    (means), from asleep stages when timed (wake and unknown gaps excluded).
    Without timed stages, a labelled main-window estimate. 12 readings after
    filtering are required (H), never rescued with awake readings."""
    d, out = night["day"], []
    if _ok(night.get("asleep"), 1, 16 * 60):
        det = {"main_start": iso_min(night["start"]), "main_end": iso_min(night["end"]),
               "period": round((night["end"] - night["start"]).total_seconds() / 60),
               "bedtime": night["start"].strftime("%H:%M"), "wake": night["end"].strftime("%H:%M"),
               "timeline": timeline}
        if night.get("tz") is not None:
            det["tz"] = night["tz"]
        stages = night_stages(night)
        if stages:
            det["stages"] = stages
        det[STAGES_READ] = True
        det[FILTER_READ] = True
        out.append(Daily("sleep", d, night["asleep"], det))
    hrv, hrv_scope = _asleep_readings(night["hrv"], night, 5, 300)
    if len(hrv) >= MIN_READINGS:
        out.append(Daily("hrv", d, round(math.exp(statistics.fmean(math.log(v) for v in hrv)), 1),
                         {"n": len(hrv), "tz": night.get("tz"), "method": HRV_METHOD, **hrv_scope}))
    hr, hr_scope = _asleep_readings(night["hr"], night, 25, 200)
    if len(hr) >= MIN_READINGS and _ok(statistics.fmean(hr), 25, 120):
        out.append(Daily("hr_night", d, round(statistics.fmean(hr), 1),
                         {"min": min(hr), "max": max(hr), "n": len(hr), "method": "points", "nap_day": False,
                          **hr_scope}))
    resp, resp_scope = _asleep_readings(night["resp"], night, 4, 40)
    if len(resp) >= MIN_READINGS:
        out.append(Daily("resp_night", d, round(statistics.fmean(resp), 1),
                         {"n": len(resp), "method": "points", **resp_scope}))
    elif _ok(night.get("resp_avg"), 4, 40):
        out.append(Daily("resp_night", d, night["resp_avg"], {"method": "garmin_summary"}))
    return out


def build_daily(data: dict, today: date) -> list[Daily]:
    """The per-day values, implausible ones left out."""
    out: list[Daily] = []
    for d, v in data["summaries"].items():
        if _ok(v.get("stress"), 0, 100):
            out.append(Daily("stress", d, v["stress"], {"method": "garmin_daily"}))
        if _ok(v.get("steps"), 1, 200_000):  # 0 steps: the watch wasn't worn that day
            det = {"kcal": v.get("kcal"), "exercise": v.get("exercise")}
            if v.get("alt") is not None:  # the night after it reads it (nights: « en altitude »)
                det["alt"] = v["alt"]
            out.append(Daily("steps", d, v["steps"], det))
    for d, v in data.get("heart_days", {}).items():
        out.append(Daily("hr_day", d, v["avg"], {"min": v["min"], "max": v["max"],
                         "n": v["n"], "method": "garmin_24h", "readings": v["readings"]}))
    for night in (data.get("nights") or {}).values():
        out += night_dailies(night, bool(night_samples(night)))
    nights = data.get("nights") or {}
    for d, v in (data.get("naps") or {}).items():
        n = nights.get(d)
        row = nap_daily(d, v.get("asleep"), v.get("period"), v.get("windows"), (n["start"], n["end"]) if n else None)
        if row:
            out.append(row)
    return out


# ── the history it stored ───────────────────────────────────────────────────

async def import_activities(db: AsyncSession, user_id: int, rows: list[dict]) -> dict:
    """Garmin sessions into Activity, one row per outing (activity_sources): the
    one already imported is updated; a session another service already brought
    only gets its Garmin id; else a new row. Rows Strava saved apart are merged."""
    inserted = linked = updated = 0
    starts = []
    for raw in rows:
        f = activity_fields(raw) if isinstance(raw, dict) else None
        if not f:
            continue
        starts.append(f["start_date"])
        act = (await db.execute(select(Activity).where(
            Activity.garmin_activity_id == f["garmin_activity_id"]))).scalar_one_or_none()
        if act is not None and act.user_id != user_id:
            continue
        if act is None:
            twin = await find_twin(db, user_id, f["sport_type"], f["start_date"], f["distance"], f["moving_time"],
                                   Activity.garmin_activity_id.is_(None))
            if twin is not None:
                twin.garmin_activity_id = f["garmin_activity_id"]
                linked += 1
            else:
                db.add(Activity(user_id=user_id, **f))
                inserted += 1
        elif act.strava_activity_id is None and act.coros_activity_id is None:  # Garmin's own row: keep it current
            env = (act.raw_data or {}).get(activity_env.ENV_KEY)
            for k, v in f.items():
                setattr(act, k, v)
            if env is not None:  # what was looked up for it stays
                act.raw_data = {**f["raw_data"], activity_env.ENV_KEY: env}
            updated += 1
    await db.flush()
    merged = await merge_twins(db, user_id, min(starts)) if starts else 0
    return {"inserted": inserted, "linked": linked, "updated": updated, "merged": merged}


async def drop_rejected_values(db: AsyncSession, user_id: int, nights: dict, rows: list[Daily]) -> int:
    """Remove a former mean only when newly received readings cannot support it.

    Missing/failed provider responses never erase history. A parsed raw series
    rejected by the sleep filter or minimum count must not leave yesterday's
    calculation behind, even if many nights fail the stricter filter at once.
    Other providers, users and days are untouched.
    """
    produced = {(r.metric, r.day) for r in rows}
    deleted = 0
    for metric, key in (("hrv", "hrv"), ("hr_night", "hr"), ("resp_night", "resp")):
        rejected = [d for d, night in nights.items() if night[key] and (metric, d) not in produced]
        if rejected:
            result = await db.execute(delete(HealthMetric).where(
                HealthMetric.user_id == user_id, HealthMetric.source == SOURCE,
                HealthMetric.metric == metric, HealthMetric.date.in_(rejected)))
            deleted += result.rowcount or 0
    return deleted


# ── the former link, closed (owner, 4 Dec. 2026: « J'accepte garmin et ferme l'ancienne ») ──────────────────────
# The e-mail and password login above is no longer reachable (Garmin's agreement, art. 15.8): no route, no task.
# An athlete it served keeps what it brought (same source « Garmin », continued by the official connection); the
# place of its block says so, in one sentence, until the official connection is offered to them.

CLOSED = ("L’ancienne connexion Garmin est fermée : tes données déjà reçues restent. "
          "La connexion officielle la remplacera.")
UNAVAILABLE = "La connexion Garmin n’est pas disponible pour l’instant."


async def had_garmin(db: AsyncSession, user_id: int) -> bool:
    """Whether Garmin ever brought this account something (an activity or a measurement): the former link's
    athletes, whose rows the closing migration deleted, are known by their data."""
    if await db.scalar(select(Activity.id).where(Activity.user_id == user_id,
                                                 Activity.garmin_activity_id.is_not(None)).limit(1)):
        return True
    return bool(await db.scalar(select(HealthMetric.id).where(HealthMetric.user_id == user_id,
                                                              HealthMetric.source == SOURCE).limit(1)))


async def closed_notice(db: AsyncSession, user_id: int) -> str | None:
    """The sentence in place of the Garmin block (Réglages, the connection page, the app): for an athlete Garmin
    already brought data to, while the official connection is not offered to them and they hold none."""
    from app.connectors import visible_to
    from app.models.official_connection import OfficialConnection

    if visible_to("garmin", user_id):
        return None
    if await db.scalar(select(OfficialConnection.id).where(OfficialConnection.user_id == user_id,
                                                           OfficialConnection.provider == "garmin").limit(1)):
        return None
    return CLOSED if await had_garmin(db, user_id) else None
