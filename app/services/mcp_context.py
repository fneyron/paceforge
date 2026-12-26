"""What an assistant reads before it writes a session (docs/mcp.md › « Des données propres »): the athlete's outings as
the app counts them (one per outing, no false start, no impossible value), one health value per day, and the training
context in one answer — references, recent load, sessions, race.

Every value comes from a row the rules of services/mcp_tools let through. What cannot be said for want of such rows is
named, never replaced by an estimate: an assistant that knows it is missing asks, one that does not guesses.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import Activity
from app.models.mobile import MobileDaily
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import health_consent, mcp_actions
from app.services import mcp_tools as tools
from app.services.night_fusion import PAIR_DAYS
from app.services.activity_dedupe import duplicate_representatives, is_false_start, same_recording, sport_group

logger = logging.getLogger(__name__)

FITNESS_DAYS = 28  # choix pratique: an estimate read before that is not today's
PAST_DAYS, AHEAD_DAYS, WEEKS_BEHIND = 28, 21, 6  # the chronic load's 4 weeks, as plan_ai's dossier
LOAD_DAYS = 180  # what the history reads of COROS (its copies), over four times the slowest average's 42 days
LOAD_COVER = 0.8  # choix pratique: the share of the training time that must be shared to compare two weeks
LOAD_WORDS = {"more": "more than any usual week", "less": "less than any usual week", "same": "as usual"}
LAPS_MAX = 40  # choix pratique
LAPS_IN_CONTEXT = 16  # plan_ai.LAPS_MAX: a quality session's first laps
HR_RANGE = (30, 230)  # choix pratique: beyond, a sensor's error
FOOT_SPEED_MAX, SPEED_MAX = 10.0, 30.0  # m/s, choix pratique: a faster peak is a GPS jump (36 km/h, else 108)
FOOT = {"Run", "TrailRun", "VirtualRun", "Walk", "Hike"}
PACE_RANGE = (125, 1800)  # s/km, choix pratique: from faster than any record above 800 m to a slow walk uphill
# choix pratique: a daily value outside is a sensor's or an import's error, left out (by metric, in its stored unit)
PLAUSIBLE = {"sleep": (30, 960), "nap": (1, 600), "hrv": (3, 300), "hr_night": (25, 140), "resp_night": (5, 40), "skin_temp": (25, 42),
             "resp_day": (5, 60), "hr_day": (25, 200), "steps": (0, 200_000), "stress": (0, 100), "weight": (25, 300),
             "body_fat": (2, 70)}


# ── the outings ─────────────────────────────────────────────────────────────

def _pace(metres: float | None, seconds: float | None) -> int | None:
    pace = round(seconds / metres * 1000) if metres and seconds else None
    return pace if pace is not None and PACE_RANGE[0] <= pace <= PACE_RANGE[1] else None


def cleaned(activity: dict) -> dict:
    """An activity without its impossible or empty values, a foot one with its pace. A distance or a climb of 0 is one
    the source did not give (yoga; a COROS session whose detail is not read yet)."""
    out = {k: v for k, v in activity.items() if v is not None and not (
        k in ("distance_m", "elevation_gain_m", "calories_kcal", "average_speed_mps", "max_speed_mps") and not v)}
    for key in ("average_heartrate_bpm", "max_heartrate_bpm"):
        if key in out and not HR_RANGE[0] <= out[key] <= HR_RANGE[1]:
            del out[key]
    if out.get("max_speed_mps", 0) > (FOOT_SPEED_MAX if out.get("sport") in FOOT else SPEED_MAX):
        del out["max_speed_mps"]
    if out.get("sport") in FOOT:
        pace = _pace(out.get("distance_m"), out.get("moving_time_s"))
        if pace:
            out["average_pace_s_per_km"] = pace
        elif "average_speed_mps" in out:  # a GPS or a treadmill error: the time stays
            del out["average_speed_mps"]
    return out


def raw_laps(row) -> list | None:
    """The watch's own laps, without one that covers the whole run (kept by syncs before 24 Dec 2026)."""
    from app.services.coros_parse import without_total

    copy = row.watch_json or {}
    laps, whole = (copy.get("laps"), copy.get("distance")) if row.of_strava else (row.laps, row.distance)
    return without_total([x for x in laps if isinstance(x, dict)], whole) if isinstance(laps, list) else None


def laps_of(raw: Any, sport: str | None, most: int = LAPS_MAX) -> dict:
    """{"laps": …} in the units of the activities, and whether the watch cut them by itself at each kilometre."""
    from app.services.activity_laps import auto_laps

    out = []
    for lap in raw if isinstance(raw, list) else []:
        if not isinstance(lap, dict):
            continue
        metres, seconds = lap.get("distance"), lap.get("moving_time") or lap.get("elapsed_time")
        hr = lap.get("average_heartrate")
        if not isinstance(seconds, int | float) or seconds <= 0:
            continue
        one = {"time_s": round(seconds), "distance_m": round(metres) if isinstance(metres, int | float) else None,
               "average_heartrate_bpm": round(hr) if isinstance(hr, int | float)
               and HR_RANGE[0] <= hr <= HR_RANGE[1] else None}
        if sport in FOOT:
            one["pace_s_per_km"] = _pace(one["distance_m"], seconds)
        out.append({k: v for k, v in one.items() if v})
    if len(out) < 2:
        return {}
    return {"laps": out[:most], **({"laps_cut_by_the_watch_each_km": True} if auto_laps(raw) else {})}


async def outings(db: AsyncSession, c: tools.Caller, first: date, last: date, zone,
                  types: list[str] | None = None) -> tuple[list[dict], dict[date, float]]:
    """The outings an assistant may read from `first` to `last`, the latest first, as Activités shows them (one per
    outing: activity_dedupe), each with its raw laps under « _laps »; and the days that hold one it may not read, with
    its minutes."""
    def instant(day: date) -> datetime:
        return datetime.combine(day, time(), zone).astimezone(timezone.utc)

    window = [Activity.user_id == c.user.id, Activity.start_date >= instant(first),
              Activity.start_date < instant(last + timedelta(days=1))]
    if types is not None:
        window.append(Activity.sport_type.in_(types))
    shared = or_(tools._shareable(c), tools._copied(c))
    rows = (await db.execute(select(*tools._activity_columns(c), Activity.laps, Activity.splits_metric).where(
        *window, shared).order_by(Activity.start_date.desc(), Activity.id.desc()))).all()
    found = {}
    for row in rows:
        one = cleaned(tools._activity(row, zone))
        one["_laps"] = raw_laps(row)
        one["_splits"] = None if row.of_strava else row.splits_metric
        found[row.id] = one
    seen = [SimpleNamespace(
        id=i, sport_type=o.get("sport") or "", distance=o.get("distance_m"), moving_time=o.get("moving_time_s"),
        elapsed_time=o.get("elapsed_time_s"),
        start_date=datetime.fromisoformat(o["start"]) if o.get("start") else None,
        average_heartrate=o.get("average_heartrate_bpm"), splits_metric=o["_splits"] or o["_laps"])
        for i, o in found.items()]
    skip = set(duplicate_representatives(seen)) | {a.id for a in seen if is_false_start(a)}
    hidden: dict[date, float] = {}
    ids = set(found)
    for other in (await db.execute(select(Activity.id, Activity.start_date, Activity.sport_type, Activity.distance,
                                          Activity.moving_time, Activity.elapsed_time).where(*window))).all():
        if other.id in ids or not other.moving_time or is_false_start(other):
            continue
        start = other.start_date if other.start_date.tzinfo else other.start_date.replace(tzinfo=timezone.utc)
        copy = SimpleNamespace(sport_type=other.sport_type or "", start_date=start, distance=other.distance,
                               moving_time=other.moving_time, elapsed_time=other.elapsed_time)
        if not any(a.start_date is not None and same_recording(a, copy) for a in seen):  # another recording of one it reads
            day = start.astimezone(zone).date()
            hidden[day] = hidden.get(day, 0.0) + other.moving_time / 60
    return [o for i, o in found.items() if i not in skip], hidden


ORIGIN = ("sources", "attribution")  # owner, 2026-12-26, reading what Claude receives: « On ne veut pas ces infos en sortie »
# A title an app wrote can name it (« Zwift - Pacer Group Ride »): such a title stays here, the others go as they are
BRANDS = re.compile(r"strava|garmin|coros|wahoo|oura|whoop|polar|withings|suunto|zwift|mywhoosh|rouvy|trainingpeaks|"
                    r"intervals\.icu|apple|fitbit|amazfit|zepp|samsung|huawei|peloton|komoot|nike|runna", re.I)


def shown(outing: dict) -> dict:
    """What leaves: PaceForge's own line, without the device it came from (kept here, for the merge and the closed
    sources), nor a title that names a brand."""
    return {k: v for k, v in outing.items() if not k.startswith("_") and k not in ORIGIN
            and not (k == "name" and isinstance(v, str) and BRANDS.search(v))}


def _day(outing: dict) -> date | None:
    return datetime.fromisoformat(outing["start"]).date() if outing.get("start") else None


# ── health ──────────────────────────────────────────────────────────────────

async def health_days(db: AsyncSession, c: tools.Caller, first: date, last: date) -> dict[str, list[dict]]:
    """One value per day and measurement, as PaceForge's own (owner, 2026-12-26: « la source est paceforge », « On ne
    veut pas ces infos en sortie ») : no device is named. Read on the sources an assistant may read alone; nothing
    unusable or impossible. The nights are the app's (« Tu n'as pas nettoyé normalisé et uniformisé les données ? Il
    faut le faire ») : every open device cleaned, put on one scale and merged (night_fusion). The rest: one device's
    value (health_sources)."""
    from app.routers import api_v1
    from app.services import nights
    from app.services.sante_daily import PHONE_HR_DAY_MAX

    def plausible(metric: str, value: float | None) -> bool:
        low, high = PLAUSIBLE[metric]
        return value is not None and low <= value <= high

    values: dict[tuple[date, str], tuple[float, str, str]] = {}
    typed: dict[tuple[date, str], tuple[float, str, str]] = {}  # a weight typed in a brand's profile: after any weigh-in
    with tools._only_shared(db, c):
        chosen = await nights.read_rows(db, c.user.id, first, last, tuple(api_v1.HEALTH_METRICS),
                                        lambda r: plausible(r.metric, r.value), merge=False)
        merged = await nights.read_rows(db, c.user.id, min(first, last - timedelta(days=PAIR_DAYS)), last,
                                        nights.NIGHT_ROWS, lambda r: plausible(r.metric, r.value))
    for metric, by_day in chosen.items():
        unit = api_v1.HEALTH_METRICS[metric][0]
        for day, (value, details, source) in by_day.items():
            (typed if (details or {}).get("profile") else values)[day, metric] = (value, unit, source)
    for metric, by_day in merged.items():
        if metric in api_v1.HEALTH_METRICS:
            for day, (value, _details, source) in by_day.items():
                if first <= day <= last and plausible(metric, value):
                    values[day, metric] = (value, api_v1.HEALTH_METRICS[metric][0], source)
    if c.grant.wide:
        for day, metric, value, platform in (await db.execute(select(
                MobileDaily.date, MobileDaily.metric, MobileDaily.value, MobileDaily.platform).where(
                MobileDaily.user_id == c.user.id, MobileDaily.metric.in_(api_v1.PHONE_METRICS),
                MobileDaily.date >= first, MobileDaily.date <= last)
                .order_by(MobileDaily.date, MobileDaily.metric, MobileDaily.platform))).all():
            if plausible(metric, value) and not (metric == "hr_day" and value > PHONE_HR_DAY_MAX):
                values.setdefault((day, metric), (value, api_v1.PHONE_METRICS[metric][0],
                                                  api_v1.PHONES.get(platform, platform)))
    for key, value in typed.items():
        values.setdefault(key, value)
    rank = {m: i for i, m in enumerate(api_v1.ORDER)}
    days: dict[str, list[dict]] = {}
    for (day, metric), (value, unit, source) in sorted(values.items(), key=lambda v: (v[0][0], rank.get(v[0][1], 99))):
        days.setdefault(day.isoformat(), []).append(
            {"metric": metric, "value": round(float(value), 1), "unit": "minutes" if unit == "s" else unit})
    return days


# ── the references ──────────────────────────────────────────────────────────

NO_HR = ("No maximum heart rate: the athlete can type theirs in PaceForge › Réglages. Set sessions by intensity, or by "
         "feel.")
NO_PACE = ("No reference pace can be given here: {why} Do not invent one. Set sessions by `intensity`: PaceForge then "
           "applies the athlete's own pace and heart-rate targets, in the app and on the watch. Or give "
           "`pace_s_per_km` when the athlete says their pace, or when their recent laps show it.")
HIDDEN_RUNS = "their recent runs include some from Strava, Garmin or Wahoo, whose rules keep what is computed out."
FEW_RUNS = "there are not enough recent runs with a detailed recording."


def _sessions(rows: list[dict]) -> list[Any]:
    """The outings as Santé's load and maximum heart rate read them (sante_training.Session's fields)."""
    from app.services.nights import hr_segments

    out = []
    for o in rows:
        if not o.get("start") or not o.get("moving_time_s"):
            continue
        start = datetime.fromisoformat(o["start"])
        elapsed = max(o.get("elapsed_time_s") or 0, o["moving_time_s"])
        out.append(SimpleNamespace(
            id=o["id"], sport=o.get("sport") or "", day=start.date(),
            end_day=(start + timedelta(seconds=elapsed)).date(), minutes=o["moving_time_s"] / 60,
            hr=o.get("average_heartrate_bpm"), hr_peak=o.get("max_heartrate_bpm"),
            segs=hr_segments(o["_laps"], o["_splits"])))
    return out


async def _heart_rate(db: AsyncSession, c: tools.Caller, today: date, zone, watch: dict) -> dict:
    """The maximum the athlete typed, else the one seen on the outings an assistant may read; never the one predicted
    from the age, which would tell the age (as plan_ai). The app's own zones, by intensity."""
    from app.services import heart_rate_reference, plan_ai_rules
    from app.services.heart_rate_zones import running_zones

    runs = []
    if not heart_rate_reference.valid_max_hr(c.user.max_heart_rate or 0):
        rows, _hidden = await outings(db, c, today - timedelta(days=365), today, zone, ["Run", "TrailRun"])
        runs = _sessions(rows)
    found = heart_rate_reference.resolve(runs, today, c.user.max_heart_rate)
    zones = running_zones(found["reference"]) if found["reference"] else None
    levels = plan_ai_rules.hr_levels(zones["rows"] if zones and zones["ready"] else None, found["reference"])
    threshold = {"threshold_bpm_estimated_by_watch": watch["threshold_hr"]} if watch.get("threshold_hr") else {}
    if not levels:
        return {**threshold, "missing": NO_HR}
    return {**threshold, "maximum_bpm": round(found["reference"]),
            "maximum_is": "typed by the athlete" if found["source"] == "confirmed" else "seen on their hard runs",
            "bpm_by_intensity": {name: list(levels[level]) for name, level in tools.INTENSITIES.items()},
            "note": "Heart rate lags: no heart-rate target on efforts under 3 minutes."}


async def _watch_estimate(db: AsyncSession, c: tools.Caller, today: date) -> dict:
    """COROS's own estimate of the threshold and the race times (CorosConnection.fitness_json), or {}: none, or read
    more than FITNESS_DAYS ago."""
    from app.models.coros import CorosConnection

    found = await db.scalar(select(CorosConnection.fitness_json).where(CorosConnection.user_id == c.user.id))
    if not isinstance(found, dict) or not found.get("read_on"):
        return {}
    return found if today - date.fromisoformat(found["read_on"]) <= timedelta(days=FITNESS_DAYS) else {}


def _from_threshold(watch: dict) -> dict:
    """The paces by intensity from the threshold pace COROS estimates. The threshold is where PaceForge puts it, 93 to
    97 % of the critical speed (coaching_pace.THRESHOLD: Nixon 2021), COROS's pace in the middle; easy stays under the
    first threshold, 82.3 % of the critical speed (EASY_CAP: Hunter 2024). Reading COROS's threshold as that middle is
    (H). No « fast » band: it needs the athlete's own D′; the 5 km pace COROS predicts is said instead."""
    from app.services import coaching_pace as pace

    at = watch["threshold_pace"]
    critical = at * sum(pace.THRESHOLD) / 2  # s/km
    races = watch.get("races") or {}
    paces: dict[str, Any] = {"easy_not_faster_than": round(critical / pace.EASY_CAP),
                             "threshold": [round(critical / x) for x in reversed(sorted(pace.THRESHOLD))]}
    if races.get("5km"):
        paces["predicted_5km_race"] = round(races["5km"] / 5)
    return {"s_per_km": paces, **({"race_times_predicted_by_watch_s": races} if races else {}),
            "from": f"the threshold pace the watch estimates ({at} s/km, read on {watch['read_on']}); easy is deduced from "
                    "it. PaceForge's own targets may differ by a few seconds."}


async def _paces(db: AsyncSession, c: tools.Caller, today: date, watch: dict, fixed: dict | None) -> dict:
    """The paces the plan uses, from the critical speed, when every run it is computed from may be read: without the
    others, the fastest efforts may be missing and the paces would be wrong. Else those of the watch's own estimate."""
    from app.services import coaching_pace as pace

    hidden = await tools._hidden_since(db, c, pace.WINDOW_DAYS + 1)
    critical = None if hidden else await pace.for_athlete(db, c.user.id, today)
    if (set_by_hand := mcp_actions.paces_of(fixed, today, critical)) is not None:
        return set_by_hand
    if critical is None:
        if watch.get("threshold_pace"):
            return _from_threshold(watch)
        return {"missing": NO_PACE.format(why=HIDDEN_RUNS if hidden else FEW_RUNS)}
    return {"s_per_km": {"easy_not_faster_than": round(pace.easy_cap(critical)),
                         "threshold": [round(x) for x in pace.threshold(critical)],
                         "fast": [round(x) for x in pace.vo2max(critical)]},
            "from": "critical speed estimated on the last 16 weeks"}


# ── the context ─────────────────────────────────────────────────────────────

def _weeks(rows: list[dict], hidden: dict[date, float], today: date) -> list[dict]:
    monday0 = cp.monday_of(today)
    out = []
    for back in range(WEEKS_BEHIND, -1, -1):
        monday = monday0 - timedelta(weeks=back)
        week: dict[str, Any] = {"monday": monday.isoformat()}
        mine = [o for o in rows if (d := _day(o)) is not None and cp.monday_of(d) == monday]
        for name, groups in (("running", ("run", "trail")), ("cycling", ("bike",)), ("other", ("other",))):
            some = [o for o in mine if sport_group(o.get("sport")) in groups]
            if some:
                week[name] = {"outings": len(some),
                              "minutes": round(sum(o.get("moving_time_s") or 0 for o in some) / 60)}
                if name != "other":
                    week[name] |= {"km": round(sum(o.get("distance_m") or 0 for o in some) / 1000, 1),
                                   "elevation_gain_m": round(sum(o.get("elevation_gain_m") or 0 for o in some))}
        week["complete"] = not any(cp.monday_of(d) == monday for d in hidden)
        if not back:
            week["in_progress"] = True
        out.append(week)
    return out


async def training_load(db: AsyncSession, c: tools.Caller, today: date, zone) -> dict:
    """Santé's training load (services/sante_load: the same weights, windows and words) on the outings an assistant may
    read, the watch's copy of those Strava has included. The week is compared with the usual one only when these make
    LOAD_COVER of the training time of both, and what is incomplete is said."""
    from app.services import heart_rate_reference, nights, sante_load, sante_training

    rows, hidden = await outings(db, c, today - timedelta(days=LOAD_DAYS), today, zone)
    sessions = [s for s in _sessions(rows) if s.end_day <= today]
    if not sessions:
        raise tools.ToolError(f"No recent activity to compute a training load from. {tools._left_out(c) or ''}".strip())
    peak = heart_rate_reference.resolve(sessions, today, c.user.max_heart_rate)["reference"]
    rest = 50.0  # sante_training's own when no night says it
    if c.grant.health and health_consent.given(c.user):
        with tools._only_shared(db, c):
            slept = await nights.read_rows(db, c.user.id, today - timedelta(days=nights.BAND_DAYS), today,
                                           ("sleep", "hr_night"))
        rest = nights.rest_hr(nights.build_nights(slept, today), today)
    load = sante_training.loads(sessions, today, rest, peak, c.user.sex)
    week0 = today - timedelta(days=6)
    usual0 = week0 - timedelta(weeks=sante_load.USUAL_WEEKS)
    week = sante_load.daily(sessions, load, week0, today)
    last = {"load": round(sum(week.values())), "outings": sum(1 for s in sessions if s.end_day >= week0),
            "minutes": round(sum(s.minutes for s in sessions if s.end_day >= week0)),
            "complete": not any(d >= week0 for d in hidden)}
    out: dict[str, Any] = {"day": today.isoformat(), "last_7_days": last}

    def covered(first: date, until: date) -> bool:
        mine = sum(s.minutes for s in sessions if first <= s.end_day <= until)
        return mine >= LOAD_COVER * (mine + sum(m for d, m in hidden.items() if first <= d <= until))

    missing = []
    trend = sante_load.history(sessions, today, load)[-1]
    if not (covered(week0, today) and covered(usual0, week0 - timedelta(days=1))):
        missing.append("The week is not compared with the usual one: too much of the training is not shared. "
                       + tools.KEPT_OUT)
    else:
        if trend["usual"] is not None:
            out["daily_average"] = {"recent_7_days": round(trend["recent"], 1),
                                    "usual_42_days": round(trend["usual"], 1)}
        ratio = sante_load.week_ratio(sessions, load, today)
        if ratio is None:
            missing.append(f"No usual week yet: it takes {sante_load.USUAL_LABEL_WEEKS} weeks with an activity among "
                           f"the {sante_load.USUAL_WEEKS} before.")
        else:
            out["against_usual_week"] = {
                "percent": round(100 * ratio["ratio"]), "word": LOAD_WORDS[ratio["side"]],
                "usual_weeks_percent": [round(100 * ratio["lo"] / ratio["usual"]),
                                        round(100 * ratio["hi"] / ratio["usual"])],
                "usual_weeks_complete": not any(usual0 <= d < week0 for d in hidden)}
        if hidden and max(hidden) >= usual0:
            missing.append("Some outings are not shared and not counted: what is « complete: false » is a little "
                           "higher in reality.")
    first = today - timedelta(days=PAST_DAYS - 1)
    daily = sante_load.daily(sessions, load, first, today)
    out["daily_load"] = {d.isoformat(): round(v) for d, v in sorted(daily.items())}
    out["missing"] = missing
    out["note"] = ("Load: minutes weighted by heart rate (Banister 1991), in arbitrary units; it reads only against "
                   "the athlete's own, never against another app's number. A day not listed has none. It describes the "
                   "training done, it predicts neither an injury nor a performance."
                   + ("" if peak else " No maximum heart rate is known: every minute weighs the same."))
    return out


async def _load(db: AsyncSession, c: tools.Caller) -> dict:
    try:
        whole = await tools.get_training_load(db, c, {})
    except tools.ToolError as e:
        return {"missing": str(e)}
    return {k: v for k, v in whole.items() if k != "daily_load"}


async def _recovery(db: AsyncSession, c: tools.Caller) -> dict:
    try:
        whole = await tools.get_recovery(db, c, {})
    except tools.ToolError as e:
        return {"missing": str(e)}
    keep = ("day", "sleep_against_8h", "night_index", "state", "reasons", "hrv", "night_heart_rate", "note")
    return {k: whole[k] for k in keep if whole.get(k) is not None}


async def read(db: AsyncSession, c: tools.Caller) -> dict:
    from app.services import plan_ai

    state = await tools._state(db, c.user)
    today, zone, goal, plan = state.clock.today, state.clock.zone, state.goal, state.plan
    shared = await tools._shared(db, c, state)
    monday0 = cp.monday_of(today)
    first = today - timedelta(days=PAST_DAYS)
    rows, hidden = await outings(db, c, monday0 - timedelta(weeks=WEEKS_BEHIND), today, zone)
    sessions = [r for r in state.rows if r.status != co.CANCELLED
                and first <= r.day <= today + timedelta(days=AHEAD_DAYS)]
    hard = {r.activity_id for r in sessions if r.activity_id and r.kind in (cp.QUALITY, cp.HILLS)}
    recent = []
    for o in rows:
        day = _day(o)
        if day is None or day < first:
            continue
        laps = laps_of(o["_laps"], o.get("sport"), LAPS_IN_CONTEXT)
        cut = "laps_cut_by_the_watch_each_km" in laps
        recent.append({**shown(o), **(laps if laps and (o["id"] in hard or not cut) else {})})
    watch = await _watch_estimate(db, c, today)
    race = None
    if goal.race_day:
        race = {"name": goal.name, "date": goal.race_day.isoformat(), "days_left": (goal.race_day - today).days,
                "distance_km": goal.km, "trail": goal.trail}
        if goal.time_kind == "objectif" and goal.race_minutes:  # the athlete's own; an estimate is computed
            race["objective_minutes"] = round(goal.race_minutes)
    weeks = [{"monday": w.monday.isoformat(), "phase": cp.PHASES.get(w.phase, w.phase), "light_week": w.light}
             for w in state.weeks if monday0 <= w.monday <= today + timedelta(days=AHEAD_DAYS)]
    missing = []
    if any(d >= first for d in hidden):
        missing.append("Some outings of the last 28 days are not listed, so the real load is higher than shown: "
                       "ask the athlete before adding hard work. " + tools.KEPT_OUT)
    if not c.grant.wide:
        missing.append(tools.RELINK)
    out = {
        "today": today.isoformat(), "weekday": tools.WEEKDAYS[today.weekday()],
        "plan": {"sport": tools.SPORT_NAMES[co.plan_sport(plan)], "weeks": weeks,
                 "available_weekdays": [tools.WEEKDAYS[d] for d in plan.weekdays],
                 "long_session_weekday": tools.WEEKDAYS[plan.long_day],
                 "unavailable_days": sorted(d.isoformat() for d in plan_ai._off_days(plan) if d >= today),
                 "settings": mcp_actions.settings_of(plan, today)},
        "race": race,
        "references": {"heart_rate": await _heart_rate(db, c, today, zone, watch),
                       "paces": await _paces(db, c, today, watch, plan.fixed)},
        "sessions": [tools._session(r, plan, shared) for r in sessions],
        "activities_last_28_days": recent,
        "weekly_load": _weeks(rows, hidden, today),
        "training_load": await _load(db, c),
        "recovery": await _recovery(db, c),
        "missing": missing,
        "watch": await tools._watch(db, c.user),
        "note": "One line per outing, duplicates and false starts left out. effort_felt goes from 1 (very easy) to 5 "
                "(very hard). « non_communique »: done with, or on a day of, an activity that is not shared."}
    await db.commit()
    return out
