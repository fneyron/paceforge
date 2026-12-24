"""Gradient-adjusted pace prediction from athlete Strava data."""

import logging
import math
import statistics
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import Activity
from app.schemas.simulator import AthleteGradientProfile, CourseProfile
from app.services.plan_clock import PlanClock

logger = logging.getLogger(__name__)


def actual_passage_times(
    splits_metric: list,
    checkpoints: list[dict],
    route_total_km: float,
) -> tuple[list[dict], int]:
    """Reconstruct real cumulative times at each checkpoint from a Strava
    activity's per-km splits. Returns (per-checkpoint [{name, km, time_s}],
    total_moving_s).

    Checkpoints are mapped onto the activity by proportion of total distance
    (the matched activity may differ slightly in length from the planned route).
    Uses moving time — so it's comparable to the model's moving prediction
    (both exclude aid-station stops).
    """
    cum_d = 0.0
    cum_t = 0.0
    pts = [(0.0, 0.0)]  # (cumulative_distance_m, cumulative_moving_s)
    for s in splits_metric or []:
        d = s.get("distance", 0) or 0
        mt = s.get("moving_time", 0) or 0
        if d <= 0 or mt <= 0:
            continue
        cum_d += d
        cum_t += mt
        pts.append((cum_d, cum_t))

    total_d = pts[-1][0]
    total_t = int(pts[-1][1])
    if total_d <= 0:
        return [], 0

    def _time_at(dist_m: float) -> float:
        if dist_m <= 0:
            return 0.0
        if dist_m >= total_d:
            return pts[-1][1]
        for i in range(1, len(pts)):
            if pts[i][0] >= dist_m:
                d0, t0 = pts[i - 1]
                d1, t1 = pts[i]
                span = d1 - d0
                frac = (dist_m - d0) / span if span > 0 else 0
                return t0 + frac * (t1 - t0)
        return pts[-1][1]

    out = []
    for cp in checkpoints:
        km = cp.get("distance_km", 0)
        # position in the activity = same proportion of total distance
        frac = (km / route_total_km) if route_total_km else 0
        out.append({
            "name": cp.get("name", ""),
            "km": km,
            "time_s": round(_time_at(frac * total_d)),
        })
    return out, total_t


# Generic gradient → pace multipliers (relative to flat), used when the athlete
# has no personal split data, to fill gaps, and as the prior personal buckets
# are shrunk towards (GRADIENT_PRIOR_SPLITS). From -15 % up: fitted on 115 UTMB
# Live races (scripts/race_data/fitted_params.json, integer_table_20h; held-out
# events 21,6 min mean checkpoint gap vs 25,6 with the previous table, whose
# climbs cost ~15 % too much). Below -15 % the fit was not stable across
# subsets: the previous -20 % value is kept (vs the full fitted table: 1-4 min
# worse on Puerto Vallarta and Whistler, 2 min better on UTMB 2024, ~0 overall).
_DEFAULT_GRADIENT_FACTORS = {
    -20: 1.10,
    -15: 1.011, -14: 0.986, -13: 0.961, -12: 0.936, -11: 0.911, -10: 0.886, -9: 0.861, -8: 0.836,
    -7: 0.848, -6: 0.86, -5: 0.872, -4: 0.884, -3: 0.896, -2: 0.93, -1: 0.965, 0: 1.0,
    1: 1.048, 2: 1.097, 3: 1.145, 4: 1.219, 5: 1.293, 6: 1.367, 7: 1.442, 8: 1.516,
    9: 1.594, 10: 1.673, 11: 1.751, 12: 1.83, 13: 1.908, 14: 1.987, 15: 2.065, 16: 2.171,
    17: 2.277, 18: 2.383, 19: 2.488, 20: 2.594, 21: 2.7, 22: 2.806, 23: 2.912, 24: 3.017,
    25: 3.123, 26: 3.2, 27: 3.277, 28: 3.354, 29: 3.431, 30: 3.508,
}


# How many km splits of his own an athlete needs on a gradient for them to
# weigh as much as the generic curve (8 splits → 50 %, 40 → 83 %).
GRADIENT_PRIOR_SPLITS = 8
# The slowest km split read as running (s/km): 20 min/km, 40 min/km where the
# slope passes 15 % (up or down).
MAX_PACE_S, STEEP_MAX_PACE_S, STEEP_GRADIENT_PCT = 1200, 2400, 15


async def build_athlete_gradient_profile(
    db: AsyncSession,
    user_id: int,
    months: int = 6,
) -> AthleteGradientProfile:
    """Build a gradient-to-pace profile from the athlete's trail/run splits."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=months * 30)

    result = await db.execute(
        # Splits and duplicate-ranking fields are enough: GPS streams, raw
        # provider payloads and the eager analysis relationship are not used.
        select(Activity.id, Activity.start_date, Activity.sport_type,
               Activity.distance, Activity.moving_time, Activity.elapsed_time, Activity.average_heartrate,
               Activity.splits_metric)
        .where(
            Activity.user_id == user_id,
            Activity.sport_type.in_(["Run", "TrailRun", "VirtualRun"]),
            Activity.start_date >= cutoff,
            Activity.splits_metric.is_not(None),
        )
        .order_by(Activity.start_date.desc())
    )
    activities = result.all()

    # Double recordings (watch + phone) would count the same outing twice.
    from app.services.activity_dedupe import find_duplicate_ids

    duplicate_ids = find_duplicate_ids(activities)

    # Extract gradient-pace data points from splits
    data_points: list[tuple[float, float]] = []
    sport_types_used = set()

    for activity in activities:
        if activity.id in duplicate_ids:
            continue
        splits = activity.splits_metric
        if not splits or not isinstance(splits, list):
            continue

        sport_types_used.add(activity.sport_type)

        for split in splits:
            # Strava sends explicit nulls (a split with no altitude, e.g. a
            # treadmill or a watch without barometer): treat them as 0.
            distance = split.get("distance") or 0
            moving_time = split.get("moving_time") or 0
            elevation_diff = split.get("elevation_difference") or 0

            if not distance or distance < 500 or not moving_time:
                continue

            pace_s_per_km = moving_time / (distance / 1000)
            gradient_pct = (elevation_diff / distance) * 100

            # Filter unrealistic paces: 2 to 20 min/km, 40 min/km on slopes over 15 %
            # (a 25-30 % climb is hiked at 20-35 min/km: cut at 20, the steep buckets
            # kept only their fastest km and read the athlete faster than he climbs)
            slowest = STEEP_MAX_PACE_S if abs(gradient_pct) > STEEP_GRADIENT_PCT else MAX_PACE_S
            if pace_s_per_km < 120 or pace_s_per_km > slowest:
                continue

            data_points.append((gradient_pct, pace_s_per_km))

    if not data_points:
        # No split data — use a reasonable default based on avg speed
        flat_pace = await _estimate_flat_pace_from_activities(db, user_id, cutoff)
        profile = AthleteGradientProfile(
            flat_pace_s_per_km=flat_pace,
            gradient_factors=_DEFAULT_GRADIENT_FACTORS,
            data_points=0,
            sport_types_used=list(sport_types_used),
        )
        profile.race_model = await _race_model(db, user_id)
        return profile

    # Group by gradient bucket (integer-rounded)
    buckets: dict[int, list[float]] = {}
    for grad, pace in data_points:
        bucket = round(grad)
        bucket = max(-25, min(30, bucket))  # Clamp
        if bucket not in buckets:
            buckets[bucket] = []
        buckets[bucket].append(pace)

    # Flat reference pace: median of -1% to +1% range
    flat_paces = []
    for b in range(-1, 2):
        if b in buckets:
            flat_paces.extend(buckets[b])

    if flat_paces:
        flat_pace = statistics.median(flat_paces)
    else:
        flat_pace = statistics.median([p for _, p in data_points])

    # Each gradient's factor: the athlete's median, pulled towards the generic
    # curve in proportion to how little data backs it. Steep buckets hold a
    # handful of km splits, often hill reps run hard: taken as is (from 2 on)
    # they made a 150 km runner climb Hallasan faster than the race winner.
    gradient_factors: dict[int, float] = {}
    for bucket, paces in buckets.items():
        own = statistics.median(paces) / flat_pace
        w = len(paces) / (len(paces) + GRADIENT_PRIOR_SPLITS)
        gradient_factors[bucket] = round(w * own + (1 - w) * _get_default_factor(bucket), 3)

    # Fill gaps with default model
    for grad in range(-20, 31):
        if grad not in gradient_factors:
            gradient_factors[grad] = _get_default_factor(grad)
    # Climbing steeper is never cheaper.
    for grad in range(1, 31):
        gradient_factors[grad] = max(gradient_factors[grad], gradient_factors[grad - 1])

    profile = AthleteGradientProfile(
        flat_pace_s_per_km=round(flat_pace, 1),
        gradient_factors=gradient_factors,
        data_points=len(data_points),
        sport_types_used=list(sport_types_used),
    )
    profile.fatigue_tilt = await _personal_fatigue_tilt(db, user_id)
    profile.race_model = await _race_model(db, user_id)
    return profile


async def _race_model(db: AsyncSession, user_id: int) -> dict | None:
    """Effort-km/h model fitted on the athlete's races (never raises)."""
    try:
        from app.services.race_calibration import build_race_effort_model

        return await build_race_effort_model(db, user_id)
    except Exception:
        logger.exception("race effort model failed")
        return None


async def _personal_fatigue_tilt(db: AsyncSession, user_id: int) -> float:
    """Personal fresh→fade tilt, calibrated when a matched race result exists.

    Each matched race stores its own tilt (Route.result_json, see
    race_calibration.measure_fatigue_tilt and raw_tilt); here the mean of the
    most recent ones (up to PERSONAL_TILT_RACES, by race date), shrunk toward
    the neutral tilt by m / (m + 2), m = those races: one race moves it a third
    of the way, three races 60 % (race_calibration.tilt_weight). Clamped. Only
    tilts measured against the hours-on-course fatigue count
    (``fatigue_model``): older ones measured the gap to the distance-scaled
    curve, which the fitted one already corrects. Tilts fitted on every
    checkpoint (``fatigue_tilt_cps``) replace the ones read on the first
    checkpoint alone as soon as one exists: matching a race again re-measures it.
    """
    from app.models.route import Route
    from app.services.race_calibration import TILT_MAX, TILT_MIN, raw_tilt, tilt_weight

    try:
        result = await db.execute(
            select(Route.id, Route.result_json)
            .where(Route.user_id == user_id, Route.result_json.is_not(None))
            .order_by(Route.id.desc())
            .limit(30)
        )
        measured = []
        seen: set = set()  # a race saved twice links the same activity: it counts once
        for route_id, rj in result.all():
            rj = rj or {}
            raw = raw_tilt(rj)
            aid = rj.get("activity_id")
            if raw is None or rj.get("fatigue_model") != FATIGUE_MODEL or (aid is not None and aid in seen):
                continue
            if aid is not None:  # results stored without an activity id are different races
                seen.add(aid)
            try:
                day = datetime.strptime(rj.get("activity_date") or "", "%d/%m/%Y")
            except ValueError:
                day = datetime.min
            measured.append((day, route_id, raw, rj.get("fatigue_tilt_cps") is not None))
        measured = [m for m in measured if m[3]] or measured
        if measured:
            measured.sort(reverse=True)  # most recent race first (then most recent match)
            used = [m[2] for m in measured[:PERSONAL_TILT_RACES]]
            tilt = DEFAULT_FATIGUE_TILT + tilt_weight(len(used)) * (statistics.fmean(used) - DEFAULT_FATIGUE_TILT)
            return round(max(TILT_MIN, min(tilt, TILT_MAX)), 3)
    except Exception:
        logger.exception("personal fatigue tilt lookup failed")
    return DEFAULT_FATIGUE_TILT


PERSONAL_TILT_RACES = 3


async def _estimate_flat_pace_from_activities(
    db: AsyncSession, user_id: int, cutoff: datetime
) -> float:
    """Fallback: estimate flat pace from average speed of recent runs."""
    from sqlalchemy import func

    result = await db.execute(
        select(func.avg(Activity.average_speed))
        .where(
            Activity.user_id == user_id,
            Activity.sport_type.in_(["Run", "TrailRun"]),
            Activity.start_date >= cutoff,
            Activity.average_speed.is_not(None),
            Activity.average_speed > 0,
        )
    )
    avg_speed = result.scalar()
    if avg_speed and avg_speed > 0:
        return round(1000 / avg_speed, 1)
    return 330.0  # Default 5:30/km


def _get_default_factor(gradient: int) -> float:
    """Get the default pace factor for a gradient from the empirical model."""
    if gradient in _DEFAULT_GRADIENT_FACTORS:
        return _DEFAULT_GRADIENT_FACTORS[gradient]

    # Interpolate between nearest known values
    known = sorted(_DEFAULT_GRADIENT_FACTORS.keys())
    if gradient < known[0]:
        return _DEFAULT_GRADIENT_FACTORS[known[0]]
    if gradient > known[-1]:
        return _DEFAULT_GRADIENT_FACTORS[known[-1]]

    for i in range(len(known) - 1):
        if known[i] <= gradient <= known[i + 1]:
            t = (gradient - known[i]) / (known[i + 1] - known[i])
            return round(
                _DEFAULT_GRADIENT_FACTORS[known[i]] * (1 - t)
                + _DEFAULT_GRADIENT_FACTORS[known[i + 1]] * t,
                3,
            )

    return 1.0


def _get_factor(profile: AthleteGradientProfile, gradient_pct: float) -> float:
    """Get interpolated pace factor for a specific gradient."""
    g = round(gradient_pct)
    g = max(-20, min(30, g))

    if g in profile.gradient_factors:
        return profile.gradient_factors[g]

    # Interpolate
    keys = sorted(profile.gradient_factors.keys())
    for i in range(len(keys) - 1):
        if keys[i] <= g <= keys[i + 1]:
            t = (g - keys[i]) / (keys[i + 1] - keys[i])
            return (
                profile.gradient_factors[keys[i]] * (1 - t)
                + profile.gradient_factors[keys[i + 1]] * t
            )

    return 1.0


# Fatigue by HOURS on course: f(h) = 1 + C·(h/10)^Q − FRESH·max(0, 1 − h/3),
# fitted on 115 UTMB Live races (scripts/race_data/fit_model.py, form "hours").
# On the 6 held-out events it beat the previous progress × distance form on
# 40 of 44 races; on the 2025 Transjeju 100M finishers at 16-21 h the mean
# checkpoint gap is 8,2 min (10,4 before). The fit levels every runner on his
# own finish: h must be read on the clock of the level planned (see
# predict_course), and the curve only says how the pace changes, not its level.
FATIGUE_C = 0.6347
FATIGUE_Q = 0.5007
FATIGUE_FRESH = 0.0146
# Level anchor: the training flat pace is taken as the race pace after 1,5 h on
# course, which keeps predictions from training paces where the previous model
# put them (Transjeju 2026 at 5:00/km flat: 18h34 before, 18h28 now; the curve
# unanchored said 23h51 — the fit sets no level, see above). On 41 dataset
# courses at 5:30/km: 140-180 km +1 %, 20-60 km −7 %.
FATIGUE_REF_H = 1.5
# The fit's races start at 40 km. From 20 km (no fatigue below, as before) the
# curve blends in over the next 20 km: switched on whole at 20 km, its sub-1
# start took ~6 min off a 20,1 km course vs a 19,9 km one.
FATIGUE_BLEND_KM = (20.0, 40.0)
# Tag stored with a personal tilt (Route.result_json) measured against this curve.
FATIGUE_MODEL = "hours"
# Neutral personal tilt: an athlete without a matched race of his own gets
# exactly the fitted curve; a matched race moves his tilt around this value.
DEFAULT_FATIGUE_TILT = 0.22


def _population_fatigue(hours: float) -> float:
    """The fitted fatigue f(h), h = moving hours on course (1 at the start, less the fresh-legs bonus)."""
    return 1 + FATIGUE_C * (hours / 10) ** FATIGUE_Q - FATIGUE_FRESH * max(0.0, 1 - hours / 3)


def _fatigue_factor(
    hours: float,
    progress: float,
    total_distance_km: float,
    tilt: float = None,
) -> float:
    """Pace multiplier after ``hours`` of moving time, relative to the training flat pace.

    ``progress`` (share of the distance) carries the personal reshape: a runner
    who faded more than the population on his matched race (tilt above
    DEFAULT_FATIGUE_TILT) runs the start faster and the finish slower, ~total-
    neutral like the tilt of the previous model it replaces.
    """
    if tilt is None:
        tilt = DEFAULT_FATIGUE_TILT
    # Below 20 km (out of the fit's 40-180 km), the training pace stands as is.
    lo_km, hi_km = FATIGUE_BLEND_KM
    if total_distance_km < lo_km:
        return 1.0
    f = _population_fatigue(max(0.0, hours)) / _population_fatigue(FATIGUE_REF_H)
    f += (tilt - DEFAULT_FATIGUE_TILT) * (progress - 0.45)
    w = min(1.0, (total_distance_km - lo_km) / (hi_km - lo_km))
    return max(0.5, min(1 + w * (f - 1), 5.0))


def _altitude_factor(avg_elevation: float) -> float:
    """Performance loss at altitude. VO2max drops ~6.3% per 1000m above 1500m.

    Returns multiplier >= 1.0 (higher = slower).
    """
    if avg_elevation <= 1500:
        return 1.0
    return 1.0 + 0.063 * ((avg_elevation - 1500) / 1000)


def _terrain_difficulty_factor(gradient_pct: float, elevation_gain: float, elevation_loss: float, distance_m: float) -> float:
    """Technical terrain penalty based on gradient steepness and elevation variance.

    Steeper and more variable terrain = more technical = slower.
    Returns multiplier >= 1.0.
    """
    if distance_m <= 0:
        return 1.0
    # Total elevation change per km (both up and down)
    vert_intensity = (elevation_gain + elevation_loss) / (distance_m / 1000)
    abs_gradient = abs(gradient_pct)

    factor = 1.0
    # Very steep terrain (>15%) gets a technical penalty
    if abs_gradient > 20:
        factor += 0.08
    elif abs_gradient > 15:
        factor += 0.04

    # High vert intensity (lots of up AND down per km) = technical
    if vert_intensity > 150:  # >150m of vert per km = very technical
        factor += 0.05
    elif vert_intensity > 100:
        factor += 0.02

    return factor


FINE_STEP_KM = 0.025
FINE_WINDOW_KM = 0.1


def _fine_terrain(course: CourseProfile, profile: AthleteGradientProfile) -> list[float] | None:
    """One terrain multiplier per segment, from the full-resolution trace.

    The gradient is read every 25 m (over 100 m, to smooth the GPS) and the
    pace factor averaged over the segment: pace cost is convex in the
    gradient, so a km that is flat then a 25 % wall costs far more than a
    steady km of the same average — the average hid exactly the steep,
    up-and-down stretches. The OpenStreetMap surface (road / track / trail),
    when stored, multiplies it, normalised over the course so it reshapes the
    plan without moving the calibrated total.

    Returns None when the course has no usable trace (the km averages apply).
    """
    coords = course.route_coords or []
    if len(coords) < 50 or len(coords[0]) < 4 or not course.segments:
        return None
    # resample every 25 m
    xs: list[float] = []
    es: list[float] = []
    j, x, end = 0, float(coords[0][2]), float(coords[-1][2])
    while x <= end:
        while j < len(coords) - 2 and coords[j + 1][2] < x:
            j += 1
        p, n = coords[j], coords[j + 1]
        if p[3] is None or n[3] is None:
            return None
        span = n[2] - p[2]
        t = (x - p[2]) / span if span > 0 else 0.0
        xs.append(x)
        es.append(p[3] + t * (n[3] - p[3]))
        x += FINE_STEP_KM
    if len(xs) < 8:
        return None

    from app.services.surface import km_multiplier

    surface = course.surface_km or None
    half = max(1, round(FINE_WINDOW_KM / FINE_STEP_KM / 2))
    point_factor: list[float] = []
    point_surface: list[float] = []
    for i in range(len(xs)):
        a, b = max(0, i - half), min(len(xs) - 1, i + half)
        dist_m = (xs[b] - xs[a]) * 1000
        grade = (es[b] - es[a]) / dist_m * 100 if dist_m > 0 else 0.0
        point_factor.append(_get_factor(profile, grade))
        if surface:
            k = min(int(xs[i]), len(surface) - 1)
            point_surface.append(km_multiplier(surface[k]))
    if surface:
        mean_s = sum(point_surface) / len(point_surface)
        point_factor = [f * s / mean_s for f, s in zip(point_factor, point_surface)]

    out: list[float] = []
    i = 0
    for seg in course.segments:
        acc, n = 0.0, 0
        while i < len(xs) and xs[i] < seg.end_km:
            if xs[i] >= seg.start_km:
                acc += point_factor[i]
                n += 1
            i += 1
        out.append(acc / n if n else _get_factor(profile, seg.avg_gradient_pct))
    return out


# Fitted with the fatigue above (fit_model.py): once fatigue follows the hours
# on course, the night itself costs ~3 %, not the 8 % it used to carry.
NIGHT_FACTOR = 1.0325
DUSK_DAWN_FACTOR = 1.0122


def _night_penalty(cumulative_time_s: float, start_hour: float = 6) -> float:
    """Penalty for running at night, without a race date (or a place): the
    fixed window. Assumes race starts at start_hour.

    ``start_hour`` may be fractional (e.g. 6.5 for 06:30).
    Night = between 21:00 and 06:00. Returns multiplier >= 1.0.
    """
    elapsed_hours = cumulative_time_s / 3600
    current_hour = (start_hour + elapsed_hours) % 24

    if 21 <= current_hour or current_hour < 6:
        return NIGHT_FACTOR
    if 20 <= current_hour < 21 or 6 <= current_hour < 7:
        return DUSK_DAWN_FACTOR
    return 1.0


# Night by the sun: dark when the sun is more than 6° below the horizon (civil
# twilight over), dusk / dawn while it is within 6° of it, at the segment's own
# place and time (the race date and its clock's UTC offset known). The fixed
# 21:00-06:00 window mislabelled 4.5 % of the median finisher's time (> 20 %
# on 12 of 174 races: Whistler at 05:00, Kullamannen in November, Chiang Mai
# at night). Same fitted factors (NIGHT_FACTOR, DUSK_DAWN_FACTOR). Held-out
# events: mean |ln(plan / actual)| 4.475 → 4.449 % (−0.026, event-bootstrap
# 95 % CI [−0.046, −0.003]), mean |gap| 18.61 → 18.52 min; on the 14 train
# events, where the factor was fitted with the window, +0.035 [+0.002, +0.074]:
# a small effect either way. The factor refitted with the sun on train (1.0225)
# did not help the held-out events (18.62 min): not taken.
NIGHT_SUN_DEG = -6.0
TWILIGHT_SUN_DEG = 6.0


def sun_elevation_deg(lat: float, lon: float, t_utc: datetime) -> float:
    """The sun's elevation (degrees) at a place and a UTC instant: NOAA's
    general solar position equations (fractional year; ~0.5° accuracy)."""
    doy = t_utc.timetuple().tm_yday
    hr = t_utc.hour + t_utc.minute / 60 + t_utc.second / 3600
    g = 2 * math.pi / 365 * (doy - 1 + (hr - 12) / 24)
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g)
                    - 0.040849 * math.sin(2 * g))
    ha = math.radians((hr * 60 + eqt + 4 * lon) / 4 - 180)
    la = math.radians(lat)
    cz = math.sin(la) * math.sin(decl) + math.cos(la) * math.cos(decl) * math.cos(ha)
    return 90 - math.degrees(math.acos(max(-1.0, min(1.0, cz))))


def sun_night_factor(lat: float, lon: float, t_utc: datetime) -> float:
    """NIGHT_FACTOR in the dark, DUSK_DAWN_FACTOR at twilight, else 1."""
    e = sun_elevation_deg(lat, lon, t_utc)
    if e < NIGHT_SUN_DEG:
        return NIGHT_FACTOR
    if e < TWILIGHT_SUN_DEG:
        return DUSK_DAWN_FACTOR
    return 1.0


def segment_positions(course: CourseProfile) -> list[tuple[float, float]] | None:
    """(lat, lon) where each segment starts, on the full-resolution trace; None without one."""
    coords = course.route_coords or []
    if len(coords) < 2 or len(coords[0]) < 3 or not course.segments:
        return None
    out, j = [], 0
    for seg in course.segments:
        km = seg.start_km
        while j < len(coords) - 2 and coords[j + 1][2] < km:
            j += 1
        p, n = coords[j], coords[j + 1]
        span = n[2] - p[2]
        t = min(1.0, max(0.0, (km - p[2]) / span)) if span > 0 else 0.0
        out.append((p[0] + t * (n[0] - p[0]), p[1] + t * (n[1] - p[1])))
    return out


class SunClock:
    """What night-by-the-sun needs for one prediction: the race start in UTC
    and each segment's place. Built by sun_clock(); None falls back to the
    fixed window."""

    def __init__(self, start_utc: datetime, positions: list[tuple[float, float]], kms: list[float] | None = None):
        self.start_utc = start_utc
        self.positions = positions
        self.kms = kms or []

    def factor(self, idx: int, clock_s: float) -> float:
        lat, lon = self.positions[idx]
        return sun_night_factor(lat, lon, self.start_utc + timedelta(seconds=clock_s))

    def is_dark(self, elapsed_s: float, km: float) -> bool:
        """The sun more than 6° below the horizon at ``km``, ``elapsed_s`` after the start (the
        profile's night bands, plan_view)."""
        import bisect

        i = max(0, min(len(self.positions) - 1, bisect.bisect_right(self.kms, km) - 1)) if self.kms else 0
        lat, lon = self.positions[i]
        return sun_elevation_deg(lat, lon, self.start_utc + timedelta(seconds=elapsed_s)) < NIGHT_SUN_DEG


def sun_clock(course: CourseProfile, race_date, start_hour: int, start_minute: int,
              utc_offset_s: int | None) -> SunClock | None:
    """The race start on the UTC clock (race date at start_hour:start_minute on
    the race's own clock, minus its UTC offset) and the segments' places; None
    without a date, an offset or a trace."""
    from datetime import date as _date

    if race_date is None or utc_offset_s is None:
        return None
    if isinstance(race_date, str):
        try:
            race_date = _date.fromisoformat(race_date[:10])
        except ValueError:
            return None
    pos = segment_positions(course)
    if not pos:
        return None
    local = datetime(race_date.year, race_date.month, race_date.day, int(start_hour), int(start_minute or 0),
                     tzinfo=timezone.utc)
    return SunClock(local - timedelta(seconds=int(utc_offset_s)), pos, [seg.start_km for seg in course.segments])


ZONE_BAND_H = 2.0  # the athlete's zone serves a course whose lon / 15 lies within this of its standard offset


def race_clock_at(race_date, lon: float | None, weather_offset_s=None, zone=None, start_zone: str | None = None,
                  start_hour: int | None = None, start_minute: int = 0) -> tuple[int | None, str | None]:
    """(The UTC offset of the race's clock at its start, the IANA name of its
    zone when that clock is a zone's): the start point's own time zone when
    known (``start_zone``, its IANA name: daylight saving read on the race
    date, at the start's local time), else the forecast's offset (the same
    zone, read on the forecast's day; no name), else the athlete's zone when
    the course lies in its band (its standard offset within 2 h of lon / 15:
    the west of France and Spain run 1.1-1.4 h ahead of the sun, Réunion is
    2.7 h off Paris), else lon / 15 to the hour (no name). (None, None)
    without a date or a place. The name serves the plan's clock across a
    daylight-saving change (plan_clock.PlanClock)."""
    if race_date is None or lon is None:
        return None, None
    from datetime import date as _date

    try:
        d = _date.fromisoformat(str(race_date)[:10])
    except (ValueError, TypeError):
        return None, None
    local = datetime(d.year, d.month, d.day, int(start_hour) if start_hour is not None else 12, int(start_minute or 0))
    if start_zone:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            off = local.replace(tzinfo=ZoneInfo(start_zone)).utcoffset()
            if off is not None:
                return int(off.total_seconds()), start_zone
        except (ZoneInfoNotFoundError, ValueError):
            pass
    if weather_offset_s is not None:
        try:
            return int(weather_offset_s), None
        except (TypeError, ValueError):
            pass
    solar_h = float(lon) / 15
    if zone is not None:
        at = local.replace(tzinfo=zone)
        off, dst = at.utcoffset(), at.dst()
        if off is not None and abs((off - (dst or timedelta(0))).total_seconds() / 3600 - solar_h) <= ZONE_BAND_H:
            return int(off.total_seconds()), getattr(zone, "key", None)
    return int(round(solar_h)) * 3600, None


def race_utc_offset_s(race_date, lon: float | None, weather_offset_s=None, zone=None, start_zone: str | None = None,
                      start_hour: int | None = None, start_minute: int = 0) -> int | None:
    """The UTC offset of the race's clock at its start (race_clock_at). None without a date or a place."""
    return race_clock_at(race_date, lon, weather_offset_s, zone, start_zone, start_hour, start_minute)[0]


def _segment_times(
    course: CourseProfile,
    profile: AthleteGradientProfile,
    fine: list[float] | None,
    heat_factor: float,
    start_hour_frac: float,
    tilt: float,
    clock_scale: float = 1.0,
    sun: "SunClock | None" = None,
    stops_before: list[float] | None = None,
) -> list[tuple[float, float]]:
    """(pace s/km, moving time s) of every segment at the profile's flat pace (heat included).

    Fatigue and night read the clock of the pace actually planned: the running
    total times ``clock_scale`` (planned level / the level simulated here). At
    1.0 it is the training level itself. Night: by the sun at the segment's
    place and time when ``sun`` is known (race date and clock), else the fixed
    window, on the clock the plan draws: the moving time plus the planned stops
    made before the segment (``stops_before``, s per segment). Fatigue keeps the
    hours on the move (as fitted).
    """
    total_distance = course.total_distance_km
    cumulative_time = 0.0
    out: list[tuple[float, float]] = []
    for idx, segment in enumerate(course.segments):
        # Altitude correction (>1500m)
        avg_elev = (segment.min_elevation + segment.max_elevation) / 2
        alt = _altitude_factor(avg_elev)

        if fine is not None:
            # gradient every 25 m + surface: the steepness and the up-and-down
            # the km thresholds below approximated are measured directly
            grade_factor, terrain = fine[idx], 1.0
        else:
            grade_factor = _get_factor(profile, segment.avg_gradient_pct)
            terrain = _terrain_difficulty_factor(
                segment.avg_gradient_pct, segment.elevation_gain,
                segment.elevation_loss, segment.distance_m,
            )

        # Fatigue at the hours already run when the segment starts (as fitted);
        # the personal tilt reads the share of the distance at its end.
        clock_s = cumulative_time * clock_scale
        progress = segment.end_km / total_distance if total_distance > 0 else 0
        factor = grade_factor * alt * terrain
        factor *= _fatigue_factor(clock_s / 3600, progress, total_distance, tilt)
        factor *= heat_factor
        night_s = clock_s + (stops_before[idx] if stops_before else 0.0)
        factor *= sun.factor(idx, night_s) if sun is not None else _night_penalty(night_s, start_hour_frac)

        predicted_pace = profile.flat_pace_s_per_km * factor
        predicted_time = predicted_pace * (segment.distance_m / 1000)
        out.append((predicted_pace, predicted_time))
        cumulative_time += predicted_time
    return out


# Re-simulations to put fatigue and night on the clock of another level (race
# model, objective), until the total moves by less than a second: 6-8 passes
# on Transjeju for a level 0,3× to 3× the first run (3 left 1 min at 2×).
LEVEL_PASSES = 12


def _times_at_level(
    course, profile, fine, heat_factor, start_hour_frac, tilt, first: list, total_s: float, sun=None, stops_before=None,
) -> list:
    """Segment (pace, time) whose clock, once re-levelled to ``total_s``, is the
    one fatigue and night were read on: scale = total_s / (total of the run at
    that scale), iterated from a previous run ``first``."""
    rows = first
    prev = sum(t for _, t in rows)
    for _ in range(LEVEL_PASSES):
        rows = _segment_times(course, profile, fine, heat_factor, start_hour_frac, tilt, total_s / (prev or 1.0), sun,
                              stops_before)
        total = sum(t for _, t in rows)
        if abs(total - prev) < 1.0:
            break
        prev = total
    return rows


def predict_course(
    course: CourseProfile,
    profile: AthleteGradientProfile,
    heat_factor: float = 1.0,
    start_hour: int = 6,
    start_minute: int = 0,
    plan_moving_s: float | None = None,
    fine_terrain: list[float] | None = None,
    race_date=None,
    utc_offset_s: int | None = None,
    tz: str | None = None,
    aid_stops: dict | None = None,
    own_weather: bool = False,
) -> CourseProfile:
    """Apply gradient-adjusted pace prediction with fatigue, heat, altitude, terrain, night.

    Fatigue and night follow the clock: when the race model re-levels the total
    (training 20h27 → races 18h00), the segments are re-simulated with the
    hours of the race level, not the training one. ``plan_moving_s`` (an
    objective's moving time, stops out) does the same for the plan basis
    ``base_time_s`` only: the shape of an 18h30 plan is the one of an 18h30
    race, as the fatigue was fitted (hours at the runner's own finish).

    ``fine_terrain``: ``_fine_terrain(course, profile)`` already computed, for
    repeated runs on the same course and gradient profile.

    ``race_date`` and ``utc_offset_s`` (the race's clock, see
    race_utc_offset_s): night by the sun at each segment's place and time;
    without them, the fixed 21:00-06:00 window; ``tz`` (the zone's name,
    race_clock's third value) is accepted for the plan's clock (plan_clock),
    the sun needs the offset alone. ``aid_stops`` ({km: s}, the plan's): night
    read on the clock with the stops made before each segment, as the plan's
    night bands are drawn.

    ``own_weather``: the course has its race day's weather (forecast or season
    normals, applied by compute_passage_times), and the race level is read
    heat-free, as fitted. Without it (no date, nothing fetched) the level is
    read at the heat his races were run in (the race model's heat_mean), so
    such a course is not 1-4 % faster than his races say.
    """
    start_hour_frac = start_hour + (start_minute or 0) / 60
    tilt = getattr(profile, "fatigue_tilt", None) or DEFAULT_FATIGUE_TILT
    fine = fine_terrain if fine_terrain is not None else _fine_terrain(course, profile)
    sun = sun_clock(course, race_date, start_hour, start_minute, utc_offset_s)
    stops = _stops_before(course, aid_stops)

    rows = _segment_times(course, profile, fine, heat_factor, start_hour_frac, tilt, sun=sun, stops_before=stops)
    training_total = sum(t for _, t in rows)

    # Races, not training, set the level of the prediction (see race_calibration).
    race_model = getattr(profile, "race_model", None)
    race_total = None
    level_heat = 1.0 if own_weather else float((race_model or {}).get("heat_mean") or 1.0)
    if race_model:
        from app.services.race_calibration import race_level_total_s

        race_total = race_level_total_s(course, race_model, training_total, level_heat)
        if race_total:
            rows = _times_at_level(course, profile, fine, heat_factor, start_hour_frac, tilt, rows, race_total, sun, stops)

    # The basis used to split a TARGET into passage times: terrain, fatigue
    # and night, not heat (applied per section with the forecast). A plan
    # on terrain alone asked for the last 30 km faster than the start —
    # faster than the 2025 Transjeju winner ran them.
    basis = rows
    if plan_moving_s and plan_moving_s > 0:
        basis = _times_at_level(course, profile, fine, heat_factor, start_hour_frac, tilt, rows, plan_moving_s, sun, stops)

    cumulative_time = 0.0
    for segment, (predicted_pace, predicted_time), (_, base) in zip(course.segments, rows, basis, strict=True):
        segment.base_time_s = round(base / (heat_factor or 1.0), 1)
        segment.predicted_pace_s_per_km = round(predicted_pace, 1)
        segment.predicted_time_s = round(predicted_time, 1)
        cumulative_time += predicted_time
        segment.cumulative_time_s = round(cumulative_time, 1)
        segment.cumulative_distance_km = segment.end_km

    course.predicted_total_time_s = int(cumulative_time)
    course.predicted_total_time_formatted = format_time(int(cumulative_time))

    if race_model:
        from app.services.race_calibration import apply_race_calibration

        profile.race_calibration = (
            apply_race_calibration(course, race_model, training_total, level_heat) if race_total else None
        )

    return course


def _stops_before(course: CourseProfile, aid_stops: dict | None) -> list[float] | None:
    """Seconds of planned stops made before each segment starts (a station at km X delays every segment from X)."""
    if not aid_stops:
        return None
    marks = sorted((float(k), float(v)) for k, v in aid_stops.items() if v)
    out, acc, i = [], 0.0, 0
    for seg in course.segments:
        while i < len(marks) and marks[i][0] <= seg.start_km + 1e-6:
            acc += marks[i][1]
            i += 1
        out.append(acc)
    return out


def format_time(seconds: int) -> str:
    """Format seconds into Xh XX' XX\" format."""
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours > 0:
        return f"{hours}h{minutes:02d}'{secs:02d}\""
    return f"{minutes}'{secs:02d}\""


def _elevation_at_km(course: CourseProfile, km: float) -> float | None:
    """Interpolate elevation (m) at a given distance: on the full-resolution
    trace when stored ([lat, lon, km, ele] rows), else on the coarse profile
    (one point every few hundred metres, tens of metres off on a summit)."""
    coords = course.route_coords or []
    if len(coords) >= 50 and len(coords[0]) > 3 and coords[0][3] is not None:
        lo, hi = 0, len(coords) - 1
        if km <= coords[0][2]:
            return round(coords[0][3])
        if km >= coords[hi][2]:
            return round(coords[hi][3])
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if coords[mid][2] < km:
                lo = mid
            else:
                hi = mid
        p, n = coords[lo], coords[hi]
        if p[3] is not None and n[3] is not None:
            span = n[2] - p[2]
            t = (km - p[2]) / span if span > 0 else 0
            return round(p[3] + t * (n[3] - p[3]))
    pts = course.elevation_points or []
    if not pts:
        return None
    if km <= pts[0]["distance_km"]:
        return round(pts[0]["elevation"])
    for i in range(1, len(pts)):
        if pts[i]["distance_km"] >= km:
            p, n = pts[i - 1], pts[i]
            span = n["distance_km"] - p["distance_km"]
            t = (km - p["distance_km"]) / span if span > 0 else 0
            return round(p["elevation"] + t * (n["elevation"] - p["elevation"]))
    return round(pts[-1]["elevation"])


# Standard atmospheric lapse rate: temperature drops ~6.5°C per 1000m of altitude.
_LAPSE_RATE_C_PER_M = 0.0065


def compute_passage_times(
    course: CourseProfile,
    checkpoints: list[dict],
    target_time_s: int | None = None,
    heat_factor: float = 1.0,
    start_hour: int = 6,
    start_minute: int = 0,
    hourly_weather: dict | None = None,
    stop_s_per_aid: int = 0,
    aid_kms: set | None = None,
    aid_stops: dict | None = None,
    objective: bool | None = None,
    clock: PlanClock | None = None,
) -> list[dict]:
    """Compute passage times between checkpoints.

    ``aid_stops`` maps a checkpoint km to its stop in seconds (one value per
    station); without it every km of ``aid_kms`` gets ``stop_s_per_aid``.

    Checkpoints are [{name, distance_km}]. Start (0km) and finish are added
    automatically. Clock passage times are derived from the race start time of
    day (``start_hour``:``start_minute``) on the race's clock (``clock``,
    plan_clock.PlanClock: the wall clock across a daylight-saving change;
    without it the start's offset plus the elapsed seconds); each section also
    carries its seconds after the start, stops included (``elapsed_s`` /
    ``adjusted_elapsed_s``). Returns PassageTimeSection dicts.

    When ``hourly_weather`` ({"temps": [24], "humidity": [24]}) is provided, a
    per-section heat factor is computed from each section's estimated time of day
    (which hour it is run) and its mean altitude (lapse-rate corrected from the
    start). This overrides the scalar ``heat_factor``.

    ``stop_s_per_aid`` adds a stop at each checkpoint whose km is in ``aid_kms``
    (aid stations). Stops shift the CLOCK times (and the target distribution's
    moving budget) — predictions themselves stay moving-time.

    The target plan ("adjusted_*") is distributed by segment.base_time_s
    (terrain, fatigue and night) times each section's heat (computed here,
    per section with the forecast): the prediction's own shape. A plan on
    terrain alone asked for the second half faster than the first, which
    nobody runs on a 100-miler; one without the heat, for the hot afternoon
    as fast as the cool morning.

    A checkpoint with ``target_s`` (seconds after the start) is PINNED: the plan
    arrives there at exactly that time. Between two anchors (start, pins, the
    finish at the objective) the time is split on the same basis; after the
    last pin without an objective the model's own pace carries on. A pin that
    would need a leg faster than MIN_PIN_RATIO of the model is moved later and
    flagged (``pin_clamped``). Sections of a pinned plan carry ``pinned``,
    ``pin_target_s``, ``pin_clock_s`` (that time on the plan's clock),
    ``pin_clamped`` and ``auto_clock_s`` (the clock the plan would give there
    without that pin); the finish carries ``objective_s``.
    Without pins the output is unchanged (no extra keys). ``objective``: the
    target is his objective (True) or the estimate the plan runs on (False);
    None (unsaid): an objective when more than a minute from the estimate.
    """
    from app.schemas.simulator import PassageTimeSection
    from app.services.weather import compute_heat_factor

    start_offset_s = start_hour * 3600 + (start_minute or 0) * 60
    clock = clock or PlanClock(start_offset_s)

    # Build full checkpoint list with start and finish. Track the original index
    # of each checkpoint so the UI can map a row back to its checkpoint.
    all_cps = [{"name": "Depart", "distance_km": 0.0, "cp_index": None}]
    sorted_cps = sorted(
        enumerate(checkpoints), key=lambda pair: pair[1]["distance_km"]
    )
    for orig_idx, cp in sorted_cps:
        if cp["distance_km"] > 0 and cp["distance_km"] < course.total_distance_km:
            all_cps.append({**cp, "cp_index": orig_idx})
    all_cps.append(
        {"name": "Arrivée", "distance_km": course.total_distance_km, "cp_index": None}
    )

    stops = _stops_by_km(stop_s_per_aid, aid_kms, aid_stops)
    total_stops_s = planned_stops_s(course.total_distance_km, checkpoints, stop_s_per_aid, aid_kms, aid_stops)

    use_hourly = bool(hourly_weather and hourly_weather.get("temps"))
    base_elev = _elevation_at_km(course, 0.0) or 0.0

    # Pass 1: aggregate baseline section times (no heat) so we can estimate the
    # clock time at which each section is run before applying weather.
    raw = []
    baseline_cum = 0.0
    for i in range(len(all_cps) - 1):
        start_km = all_cps[i]["distance_km"]
        end_km = all_cps[i + 1]["distance_km"]
        section_dist = end_km - start_km

        section_time = 0.0
        section_base = 0.0
        section_gain = 0.0
        section_loss = 0.0
        for seg in course.segments:
            if seg.end_km <= start_km or seg.start_km >= end_km:
                continue
            overlap_start = max(seg.start_km, start_km)
            overlap_end = min(seg.end_km, end_km)
            seg_length = seg.end_km - seg.start_km
            if seg_length <= 0:
                continue
            fraction = (overlap_end - overlap_start) / seg_length
            section_time += seg.predicted_time_s * fraction
            # plan basis: terrain + fatigue + night (falls back to predicted for old cached courses)
            section_base += (seg.base_time_s or seg.predicted_time_s) * fraction
            section_gain += seg.elevation_gain * fraction
            section_loss += seg.elevation_loss * fraction

        mid_cum = baseline_cum + section_time / 2
        baseline_cum += section_time
        raw.append({
            "start_km": start_km, "end_km": end_km, "dist": section_dist,
            "time": section_time, "base": section_base,
            "gain": section_gain, "loss": section_loss,
            "mid_cum": mid_cum, "cum": baseline_cum, "cp_index": all_cps[i + 1]["cp_index"],
            "end_cp_elevation": all_cps[i + 1].get("elevation"),
            "start_name": all_cps[i]["name"], "end_name": all_cps[i + 1]["name"],
        })

    # Target distribution: the plan's moving budget is the target minus the
    # planned aid-station stops, split in proportion to each section's basis
    # (terrain, fatigue, night) times its heat (pass 2): the finish is slower
    # than the start, a 32 °C section slower than the same section at 10 °C.
    moving_target_s = None
    if target_time_s:
        moving_target_s = max(target_time_s - total_stops_s, 1)

    # Pinned checkpoints: {section index: seconds after the start at its end}.
    pins = {
        i: int(all_cps[i + 1]["target_s"])
        for i in range(len(raw) - 1)
        if all_cps[i + 1].get("target_s") is not None
    }

    # Pass 2: apply per-section (or global) heat (the forecast hour is read on
    # the prediction's clock, pins or not).
    stops_acc = 0
    for r in raw:
        temperature_c = None
        weather_code = None
        wind_kmh = None
        humidity_pct = None
        if use_hourly:
            from app.services.weather import hourly_at

            hour = int((start_offset_s + r["mid_cum"] + stops_acc) // 3600)
            mid_km = (r["start_km"] + r["end_km"]) / 2
            w = hourly_at(hourly_weather, hour, mid_km)
            base_temp = w["temp"] if w["temp"] is not None else 15.0
            humidity = w["humidity"] if w["humidity"] is not None else 60
            if w["code"] is not None:
                weather_code = int(w["code"])
            wind_kmh = round(float(w["wind"]), 1) if w["wind"] is not None else None
            humidity_pct = round(float(humidity))
            # The forecast point has its own elevation (model grid): correct the
            # section's temperature from THAT elevation, not from the start's.
            mid_elev = _elevation_at_km(course, mid_km) or base_elev
            ref_elev = float(w["elevation"]) if w["elevation"] is not None else base_elev
            temperature_c = round(base_temp - _LAPSE_RATE_C_PER_M * (mid_elev - ref_elev), 1)
            sec_heat = compute_heat_factor(temperature_c, humidity)
            # What the table shows is the forecast AT the arrival point, at the
            # arrival hour (the mid-leg sample above only drives the heat factor).
            end_hour = int((start_offset_s + r["cum"] + stops_acc) // 3600)
            w_end = hourly_at(hourly_weather, end_hour, r["end_km"])
            if w_end["temp"] is not None:
                end_elev = _elevation_at_km(course, r["end_km"]) or base_elev
                end_ref = float(w_end["elevation"]) if w_end["elevation"] is not None else base_elev
                temperature_c = round(float(w_end["temp"]) - _LAPSE_RATE_C_PER_M * (end_elev - end_ref), 1)
                if w_end["code"] is not None:
                    weather_code = int(w_end["code"])
                wind_kmh = round(float(w_end["wind"]), 1) if w_end["wind"] is not None else wind_kmh
                humidity_pct = round(float(w_end["humidity"])) if w_end["humidity"] is not None else humidity_pct
        else:
            sec_heat = heat_factor

        r["heat"] = sec_heat
        r["wx"] = (temperature_c, weather_code, wind_kmh, humidity_pct)
        r["model"] = r["time"] * sec_heat
        # the plan's share of this section: its basis (heat-free) times its heat, as the prediction
        # (the plan put 0 % on a 32 °C section the prediction slowed by 15 %)
        r["plan_w"] = r["base"] * sec_heat
        # Stop at this arrival checkpoint? (intermediate aid stations only)
        r["stop"] = stops.get(round(float(r["end_km"]), 1), 0) if r["cp_index"] is not None else 0
        stops_acc += r["stop"]

    total_base = sum(r["plan_w"] for r in raw) or 1.0

    # Pinned plan: an objective the athlete chose anchors the finish; the
    # estimate the page sends when he has not moved it does not. The estimate
    # is the model's finish: each section at its heat, with the planned stops.
    pin_plan = None
    if pins:
        if objective is None:
            estimate_s = sum(r["model"] for r in raw) + sum(r["stop"] for r in raw)
            objective = has_objective(target_time_s, estimate_s)
        pin_plan = _pinned_plan(raw, pins, target_time_s if objective and target_time_s else None)

    # Pass 3: accumulate final times.
    sections = []
    cumulative = 0.0
    adj_cumulative = 0.0
    stops_acc = 0
    plan_on = bool(target_time_s) or pin_plan is not None
    for idx, r in enumerate(raw):
        temperature_c, weather_code, wind_kmh, humidity_pct = r["wx"]
        sec_heat = r["heat"]
        section_time = r["model"]
        cumulative += section_time
        pace = section_time / r["dist"] if r["dist"] > 0 else 0

        if pin_plan is not None:
            adjusted_time = pin_plan["times"][idx]
            adj_cumulative = pin_plan["cums"][idx]  # exact at the pins (no float drift past the minute)
        else:
            # Plan (target): the moving budget split by the basis share.
            adjusted_time = (moving_target_s * (r["plan_w"] / total_base)) if moving_target_s else 0.0
            adj_cumulative += adjusted_time

        arrival_stop = r["stop"]
        # seconds after the start, stops included, cut to the second as the clocks always were
        elapsed = int(start_offset_s + cumulative + stops_acc) - start_offset_s
        adj_elapsed = int(start_offset_s + adj_cumulative + stops_acc) - start_offset_s

        sections.append(PassageTimeSection(
            start_name=r["start_name"],
            end_name=r["end_name"],
            start_km=round(r["start_km"], 1),
            end_km=round(r["end_km"], 1),
            distance_km=round(r["dist"], 1),
            elevation_gain=round(r["gain"], 0),
            elevation_loss=round(r["loss"], 0),
            predicted_time_s=round(section_time, 0),
            cumulative_time_s=round(cumulative, 0),
            predicted_pace_s_per_km=round(pace, 0),
            adjusted_time_s=round(adjusted_time, 0) if plan_on else None,
            adjusted_cumulative_time_s=round(adj_cumulative, 0) if plan_on else None,
            # the checkpoint's own altitude (the roadbook's) when it has one
            end_elevation=round(float(r["end_cp_elevation"])) if r.get("end_cp_elevation") is not None else _elevation_at_km(course, r["end_km"]),
            clock_time_s=clock.clock_s(elapsed),
            adjusted_clock_time_s=clock.clock_s(adj_elapsed) if plan_on else None,
            elapsed_s=elapsed,
            adjusted_elapsed_s=adj_elapsed if plan_on else None,
            end_checkpoint_index=r["cp_index"],
            temperature_c=temperature_c,
            heat_factor=round(sec_heat, 3) if use_hourly else None,
            weather_code=weather_code,
            wind_kmh=wind_kmh,
            humidity_pct=humidity_pct,
            stop_s=int(arrival_stop),
        ).model_dump())
        if pin_plan is not None:
            s = sections[-1]
            s["pinned"] = idx in pins
            s["pin_target_s"] = pins.get(idx)
            s["pin_clamped"] = idx in pin_plan["clamped"]
            auto = pin_plan["auto"].get(idx)
            s["auto_clock_s"] = clock.clock_s(int(start_offset_s + auto) - start_offset_s) if auto is not None else None
            s["pin_clock_s"] = clock.clock_s(pins[idx]) if idx in pins else None  # the time he fixed, on the plan's clock

        stops_acc += arrival_stop

    if pin_plan is not None:
        sections[-1]["objective_s"] = pin_plan["objective_s"]
    return sections


# A pinned passage time may ask for a leg down to this share of the model's own
# time for it (heat included), not faster: past it the pin is moved later and
# flagged. Held-out finishers (UTMB Live, 152 702 legs of 10 min or more):
# leg time / plan at the runner's own finish 0.70 at the 1st percentile, 0.79
# at the 5th; below 0.70: 0.9 % of the legs (3 % against the plan of the
# runner's level group). The former 0.5 (3 legs in 10 000) let a pin twice
# too fast pass as « feasible ».
MIN_PIN_RATIO = 0.7


def has_objective(target_time_s: int | None, estimate_s: float | None) -> bool:
    """An objective the athlete chose: set, and more than a minute away from the
    estimate, the finish with its planned stops (the page sends the estimate
    itself until he moves the objective — the same rule as the hero's « ton
    objectif »)."""
    if not target_time_s:
        return False
    return not estimate_s or abs(int(target_time_s) - int(round(estimate_s))) > 60


def is_pinned(sections: list[dict] | None) -> bool:
    return any(s.get("pinned") for s in (sections or []))


def plan_total_s(sections: list[dict], start_offset_s: int, target_time_s: int | None,
                 clock: PlanClock | None = None) -> int | None:
    """The plan's finish in seconds after the start, stops included: where the
    pinned plan arrives once a checkpoint is pinned, else the objective."""
    if is_pinned(sections):
        end = (clock or PlanClock(start_offset_s)).elapsed_of(sections[-1], plan=True)
        if end is not None:
            return end
    return target_time_s


def _distribute(raw: list[dict], anchors: list[tuple[int, int]]) -> dict:
    """Moving time per section between anchors [(section index, seconds after
    the start at its end)]: each gap minus the stops inside it, split by the
    plan basis; after the last anchor, the model's own time.

    Returns {"times", "cums" (moving time up to the end of each section, exact
    at the anchors), "arrive" (seconds after the start at the end of each
    section), "clamped" {index: time actually planned}}.
    """
    n = len(raw)
    times, cums, arrive = [0.0] * n, [0.0] * n, [0.0] * n
    clamped: dict[int, int] = {}
    prev_i, prev_e, prev_cum = -1, 0, 0.0
    stops_before = [0] * n  # stops made before arriving at the end of section i
    acc = 0
    for i, r in enumerate(raw):
        stops_before[i] = acc
        acc += r["stop"]

    def fill(lo: int, hi: int, budget: float, weights: list[float]) -> None:
        tot = sum(weights)
        cum = cums[lo - 1] if lo > 0 else 0.0
        for k, w in zip(range(lo, hi + 1), weights, strict=True):
            times[k] = budget * (w / tot) if tot > 0 else budget / len(weights)
            cum += times[k]
            cums[k] = cum
            arrive[k] = cum + stops_before[k]

    for i, e in anchors:
        # stops at the previous anchor and at every point before this one
        stops_between = stops_before[i] - (stops_before[prev_i] if prev_i >= 0 else 0)
        budget = e - prev_e - stops_between
        floor = MIN_PIN_RATIO * sum(raw[k]["model"] for k in range(prev_i + 1, i + 1))
        if budget < floor:
            # too early (or before the previous anchor): the earliest whole minute it can hold
            e = int(math.ceil((prev_e + stops_between + floor) / 60.0) * 60)
            budget = e - prev_e - stops_between
            clamped[i] = e
        fill(prev_i + 1, i, budget, [raw[k].get("plan_w", raw[k]["base"]) for k in range(prev_i + 1, i + 1)])
        cums[i] = prev_cum + budget  # snap: the anchor is hit to the second
        arrive[i] = float(e)
        prev_i, prev_e, prev_cum = i, e, cums[i]
    if prev_i < n - 1:
        cum = prev_cum
        for k in range(prev_i + 1, n):
            times[k] = raw[k]["model"]
            cum += times[k]
            cums[k] = cum
            arrive[k] = cum + stops_before[k]
    return {"times": times, "cums": cums, "arrive": arrive, "clamped": clamped}


def _pinned_plan(raw: list[dict], pins: dict[int, int], objective_s: int | None) -> dict:
    """The plan through the pinned checkpoints (and the objective at the finish,
    when there is one). Also, for every pin, where the plan would pass without
    it (``auto``: seconds after the start), for the « Automatique » hint."""
    last = len(raw) - 1

    def anchors(skip: int | None = None) -> list[tuple[int, int]]:
        a = [(i, e) for i, e in sorted(pins.items()) if i != skip]
        if objective_s is not None:
            a.append((last, int(objective_s)))
        return a

    plan = _distribute(raw, anchors())
    plan["auto"] = {i: _distribute(raw, anchors(skip=i))["arrive"][i] for i in pins}
    plan["objective_s"] = int(objective_s) if objective_s is not None else None
    return plan


def planned_stops_s(
    total_distance_km: float, checkpoints: list[dict], stop_s_per_aid: int = 0,
    aid_kms: set | None = None, aid_stops: dict | None = None,
) -> int:
    """The aid-station stops a plan makes: at intermediate checkpoints only (not the finish)."""
    stops = _stops_by_km(stop_s_per_aid, aid_kms, aid_stops)
    return sum(
        stops.get(round(float(cp["distance_km"]), 1), 0)
        for cp in checkpoints if 0 < cp["distance_km"] < total_distance_km
    )


def objective_moving_s(
    target_time_s: int | None, total_distance_km: float, checkpoints: list[dict], stop_s_per_aid: int = 0,
    aid_kms: set | None = None, aid_stops: dict | None = None,
) -> int | None:
    """The moving time an objective leaves once the planned stops are out: the
    plan's moving budget in compute_passage_times, and the clock its basis is
    shaped on (predict_course ``plan_moving_s``)."""
    if not target_time_s:
        return None
    stops_s = planned_stops_s(total_distance_km, checkpoints, stop_s_per_aid, aid_kms, aid_stops)
    return max(int(target_time_s) - stops_s, 1)


def _stops_by_km(stop_s_per_aid: int, aid_kms: set | None, aid_stops: dict | None) -> dict:
    """{km: stop seconds}: the per-station map when given, else one value for every aid km."""
    if aid_stops:
        return {round(float(k), 1): int(v) for k, v in aid_stops.items() if v}
    if stop_s_per_aid:
        return {round(float(k), 1): int(stop_s_per_aid) for k in (aid_kms or set())}
    return {}


# ── aid-station stops: how long, by station and by runner ──
# Fitted on 126 840 stops timed in and out on UTMB Live (≥ 20 s, < 4 h):
#   ln(minutes) = 1.149 + 0.953·ln(T / 18 h) + 0.441·progress + 0.263·FOOD + 0.605·HOT_FOOD
# (T = the runner's finish time, progress = share of the distance at the
# station, DRINK the reference; residual SD 1.14 in ln). The plan takes the
# MEDIAN stop. Scored on the held-out events with the model fitted on the
# others (5 655 runners of the 5 events with stations timed in and out; 95 %
# CI from 4 000 resamples of the events): the clock after each station off by
# 15.2 min on average against 18.9 with the former 2 / 5 / 15 min (−3.7
# [−6.0, −0.3]), the total of the stops by 26.1 min against 33.6 (−7.5
# [−10.6, −1.1]). The log-normal mean (1.81 × the median) read the clock
# worse (19.3 min); the mean times the share of runners who stop at all,
# nearly unbiased on the total (+4 min; the median −15, the former −20), was
# not better beyond the noise (16.6 min: −2.3 [−4.9, +1.9]). The Optimiste
# and Sécurité columns scale the elapsed time, these stops included (see
# build_scenarios). Kinds: eau → DRINK, ravito → FOOD, base vie → HOT_FOOD.
STOP_LOG_COEF = (1.149, 0.953, 0.441)  # intercept (DRINK, 18 h, start), ln(T / 18 h), progress
STOP_KIND_LOG = {"water": 0.0, "full": 0.263, "base": 0.605}
STOP_REF_S = 18 * 3600


def stop_median_s(kind: str, finish_s: float | None, progress: float) -> float:
    """The median stop (seconds) of a runner finishing in ``finish_s`` at a station of ``kind``."""
    if kind not in STOP_KIND_LOG:
        return 0.0
    t = float(finish_s) if finish_s and finish_s > 0 else STOP_REF_S
    b0, b_t, b_p = STOP_LOG_COEF
    p = max(0.0, min(1.0, float(progress)))
    return 60.0 * math.exp(b0 + b_t * math.log(t / STOP_REF_S) + b_p * p + STOP_KIND_LOG[kind])


def default_stop_s(kind: str, finish_s: float | None, progress: float) -> int:
    """The planned stop: the median one (see above). No personal factor: the one his Strava races could give
    (elapsed − moving) is not what was checked (stations timed in and out), and one race with a forgotten
    pause pushed it to its cap."""
    return int(round(stop_median_s(kind, finish_s, progress)))


def replan_from_passage(
    sections: list[dict],
    start_offset_s: int,
    target_time_s: int | None,
    anchor_km: float,
    anchor_clock_s: int,
    stop_s_per_aid: int = 0,
    aid_kms: set | None = None,
    min_feasible_ratio: float = 0.85,
    aid_stops: dict | None = None,
    clock: PlanClock | None = None,
) -> tuple[list[dict], dict | None]:
    """Race-day re-plan: "I'm at <checkpoint> at <clock>, now what?"

    Given the plan's sections and the REAL arrival clock at one checkpoint,
    rewrite the remaining sections at even effort so the plan stays usable:

    - if the objective is still within reach (the remainder needs at most
      ``1 - min_feasible_ratio`` faster than predicted), the remaining time
      budget is (objective - elapsed - remaining stops), distributed by the
      same effort shares as the plan;
    - otherwise the plan falls back to the athlete's ACTUAL rhythm so far
      (elapsed / predicted at the anchor) and announces the projected finish.

    Pinned checkpoints (see compute_passage_times): the real passage replaces
    the pins up to it. When the next pin after it is still within reach
    (same ``min_feasible_ratio``), only the legs up to that pin are rewritten
    — the plan after it is the pinned plan, unchanged (mode "pin"). A pin out
    of reach is dropped with the rest of the pins: objective, else rhythm.
    Pins without an objective leave the finish free (no "target" mode).

    Rows up to the anchor are flagged ``passed``; the anchor row shows the
    real clock. ``clock`` (plan_clock.PlanClock): the race's clock, the typed
    passage read on it (its first occurrence on the repeated autumn hour).
    Returns (new_sections, replan_summary) or (sections, None) when the
    anchor doesn't match a checkpoint.
    """
    idx = next(
        (i for i, s in enumerate(sections)
         if s.get("end_checkpoint_index") is not None and abs(float(s["end_km"]) - float(anchor_km)) < 0.15),
        None,
    )
    if idx is None:
        return sections, None

    clock = clock or PlanClock(start_offset_s)
    a = sections[idx]
    pinned_plan = any(s.get("pinned") for s in sections)
    if pinned_plan and sections[-1].get("objective_s") is None:
        target_time_s = None  # the estimate the page sends is not an objective
    use_plan = (bool(target_time_s) or pinned_plan) and a.get("adjusted_clock_time_s") is not None
    # The plan's time floored to the minute, as the table prints its clock, so
    # the delta the athlete reads matches the two clocks he compares.
    plan_elapsed = clock.elapsed_of(a, plan=use_plan) // 60 * 60
    # A clock alone does not say which day, and reads twice on the repeated autumn
    # hour: the occurrence after the start closest to the plan (a 100-miler crosses
    # midnight twice), on the race's clock.
    anchor_elapsed = None
    for day in range(8):
        for e in clock.occurrences(day * 86400 + int(anchor_clock_s)):
            if e >= 0 and (anchor_elapsed is None or abs(e - plan_elapsed) < abs(anchor_elapsed - plan_elapsed)):
                anchor_elapsed = e
    delta_s = anchor_elapsed - plan_elapsed
    # Rhythm is measured against the PLAN (even effort is deliberately slower
    # than the prediction early on): 1.05 = 5 % slower than planned so far.
    rhythm = (anchor_elapsed / plan_elapsed) if plan_elapsed > 0 else 1.0

    stops = _stops_by_km(stop_s_per_aid, aid_kms, aid_stops)

    def stop_of(s: dict) -> int:
        return stops.get(round(float(s["end_km"]), 1), 0) if s.get("end_checkpoint_index") is not None else 0

    remaining = sections[idx + 1:]
    anchor_stop = stop_of(a)
    stops_remaining = anchor_stop + sum(stop_of(s) for s in remaining)
    shares = [
        float(s["adjusted_time_s"]) if (use_plan and s.get("adjusted_time_s")) else float(s["predicted_time_s"])
        for s in remaining
    ]
    total_share = sum(shares) or 1.0  # = the plan's remaining moving time

    projected_moving = total_share * rhythm
    projected_finish = clock.clock_s(int(start_offset_s + anchor_elapsed + projected_moving + stops_remaining) - int(start_offset_s))

    mode, feasible, required_ratio, budget = "rhythm", None, None, projected_moving
    # the next pin ahead, if it can still be held
    nxt = next((j for j, s in enumerate(remaining) if s.get("pinned")), None) if use_plan else None
    pin_budget = pin_share = None
    if nxt is not None:
        pin_elapsed = clock.elapsed_of(remaining[nxt], plan=True)
        pin_budget = pin_elapsed - anchor_elapsed - anchor_stop - sum(stop_of(s) for s in remaining[:nxt])
        pin_share = sum(shares[:nxt + 1]) or 1.0
        required_ratio = pin_budget / pin_share
        feasible = pin_budget > 0 and required_ratio >= min_feasible_ratio
        if feasible:
            mode = "pin"
    if mode != "pin" and target_time_s and total_share > 0:
        budget_target = target_time_s - anchor_elapsed - stops_remaining
        required_ratio = budget_target / total_share  # vs what the plan intended
        feasible = budget_target > 0 and required_ratio >= min_feasible_ratio
        if feasible:
            mode, budget = "target", budget_target

    out = [dict(s) for s in sections]
    for i in range(idx + 1):
        out[i]["passed"] = True
    out[idx]["is_anchor"] = True
    # stored with its day so day separators, cutoffs and the profile agree
    out[idx]["adjusted_clock_time_s"] = clock.clock_s(anchor_elapsed)
    out[idx]["adjusted_elapsed_s"] = int(anchor_elapsed)
    out[idx]["adjusted_cumulative_time_s"] = int(anchor_elapsed)
    if pinned_plan:  # the real passage wins over a pin there
        out[idx]["pinned"] = False
        out[idx]["pin_clamped"] = False

    cum = 0.0
    stops_acc = anchor_stop
    if mode == "pin":
        # legs up to the pin share its budget; the pinned plan after it stands
        for j in range(nxt + 1):
            s = remaining[j]
            t = pin_budget * shares[j] / pin_share
            cum = cum + t if j < nxt else float(pin_budget)  # the pin, to the second
            o = out[idx + 1 + j]
            o["adjusted_time_s"] = round(t)
            o["adjusted_cumulative_time_s"] = round(anchor_elapsed + cum)
            o["adjusted_elapsed_s"] = int(start_offset_s + anchor_elapsed + cum + stops_acc) - int(start_offset_s)
            o["adjusted_clock_time_s"] = clock.clock_s(o["adjusted_elapsed_s"])
            stops_acc += stop_of(s)
        # same convention as above (elapsed at the anchor + moving since) for the rows after
        shift = out[idx + 1 + nxt]["adjusted_cumulative_time_s"] - float(remaining[nxt]["adjusted_cumulative_time_s"])
        for o in out[idx + 2 + nxt:]:
            o["adjusted_cumulative_time_s"] = round(float(o["adjusted_cumulative_time_s"]) + shift)
    else:
        for j, s in enumerate(remaining):
            t = budget * shares[j] / total_share
            cum += t
            o = out[idx + 1 + j]
            o["adjusted_time_s"] = round(t)
            o["adjusted_cumulative_time_s"] = round(anchor_elapsed + cum)
            o["adjusted_elapsed_s"] = int(start_offset_s + anchor_elapsed + cum + stops_acc) - int(start_offset_s)
            o["adjusted_clock_time_s"] = clock.clock_s(o["adjusted_elapsed_s"])
            if stop_of(s) and j < len(remaining) - 1:
                stops_acc += stop_of(s)
            if pinned_plan:  # the pins ahead are no longer held
                o["pinned"] = False
                o["pin_clamped"] = False
    if mode == "pin":
        projected_finish = out[-1]["adjusted_clock_time_s"]

    replan = {
        "anchor_name": a["end_name"],
        "anchor_km": a["end_km"],
        "anchor_clock_s": int(anchor_clock_s),
        "delta_s": int(delta_s),
        "mode": mode,
        "feasible": feasible,
        "required_ratio": round(required_ratio, 3) if required_ratio is not None else None,
        "rhythm": round(rhythm, 3),
        "projected_finish_clock_s": int(projected_finish),
        "finish_clock_s": out[-1]["adjusted_clock_time_s"] if out else None,
        "target_time_s": target_time_s,
        "target_clock_s": clock.clock_s(int(target_time_s)) if target_time_s else None,  # the objective's finish, on the plan's clock
    }
    if mode == "pin":
        replan["pin_name"] = remaining[nxt]["end_name"]
        replan["pin_clock_s"] = int(remaining[nxt]["adjusted_clock_time_s"])
    return out, replan


# ── Three scenarios with an explicit switch rule ──

# The safety column takes over when the elapsed time at the switch point is
# this much over the plan's there: relative, so a 6 h race and a 40 h one are
# read alike. At ~60 % of the distance (UTMB Live held-out finishers, each on
# the plan of his level group), late by ≥ 5 % flagged 30 % of the runners
# against 40 % for a fixed 15 min, with a better precision for those who
# finished beyond the safety total (36 vs 28 %) and about the same recall (93
# vs 96 %); 15 min flagged 45 % of the 24 h+ plans (LiveTrail alike).
SWITCH_LATE_RATIO = 1.05


def build_scenarios(
    sections: list[dict],
    start_offset_s: int,
    target_time_s: int | None,
    fast_pct: float = 5.0,
    safe_pct: float = 10.0,
    switch_km: float | None = None,
    total_distance_km: float | None = None,
    clock: PlanClock | None = None,
) -> dict | None:
    """Target / optimistic / safety columns for every checkpoint, plus the
    rule that decides which column you are running (``clock``: the race's
    clock, plan_clock.PlanClock, for the columns' clock times).

    The three plans share the SAME shape (even effort): cible = the plan (or
    the prediction when no target is set), optimiste = its elapsed time (on
    the move and at the stops) × (1 − fast_pct), sécurité = × (1 + safe_pct),
    at every point. When cible is the prediction, the router passes the 20th /
    80th percentiles of the finish time (race_calibration.scenario_pcts, read
    on finish times, stops included) unless the athlete set his own: the two
    columns are then that finish's P20 / P80; around an objective he set, the
    same percentages around it. The switch checkpoint defaults to the one closest to 60 % of the
    distance — past the point where a fast start can still be paid for — and
    the safety column takes over at ≥ SWITCH_LATE_RATIO × the plan's elapsed
    time there (``switch_late_s``: that margin, to the minute).

    With pinned checkpoints the cible column IS the pinned plan (to the minute)
    and the two others scale its moving time around it: they deliberately do
    not hold the pins — they are the "faster / slower than planned" days.
    """
    if not sections:
        return None
    pinned = any(s.get("pinned") for s in sections)
    use_target = (bool(target_time_s) or pinned) and sections[0].get("adjusted_clock_time_s") is not None
    clock = clock or PlanClock(start_offset_s)
    so = clock.start_offset_s
    f_fast = max(0.0, fast_pct) / 100.0
    f_safe = max(0.0, safe_pct) / 100.0
    rows = []
    for s in sections:
        cum = float(s["adjusted_cumulative_time_s"] if use_target else s["cumulative_time_s"])
        stops = clock.elapsed_of(s, plan=use_target) - cum  # aid stops accumulated so far
        # the three plans in seconds after the start (to the second, as before), then on the race's clock
        target_e = int(round(so + cum + stops)) - so
        fast_e = int(round(so + (cum + stops) * (1 - f_fast))) - so
        safe_e = int(round(so + (cum + stops) * (1 + f_safe))) - so
        rows.append({
            "name": s["end_name"], "km": s["end_km"], "cp_index": s.get("end_checkpoint_index"),
            "target_s": clock.clock_s(target_e), "fast_s": clock.clock_s(fast_e), "safe_s": clock.clock_s(safe_e),
            "target_elapsed_s": target_e, "fast_elapsed_s": fast_e, "safe_elapsed_s": safe_e,
            "cutoff_elapsed_s": s.get("cutoff_elapsed_s"),
            "kind": s.get("kind"),
        })
        cut = s.get("cutoff_elapsed_s")
        if cut is not None:  # compared in seconds after the start: a wall clock may go back an hour mid-race
            rows[-1]["safe_ok"] = safe_e <= int(cut)
            rows[-1]["target_ok"] = target_e <= int(cut)
            rows[-1]["cutoff_clock_s"] = clock.clock_s(int(cut))

    total_km = float(total_distance_km or sections[-1]["end_km"] or 1)
    want = float(switch_km) if switch_km else total_km * 0.6
    cps = [r for r in rows if r["cp_index"] is not None]
    switch = min(cps, key=lambda r: abs(float(r["km"]) - want)) if cps else None
    # late by ≥ 5 % of the plan's elapsed time there → safety column (to the minute, at least 1)
    late_s = max(60, int(round(switch["target_elapsed_s"] * (SWITCH_LATE_RATIO - 1) / 60)) * 60) if switch else None

    total_target = rows[-1]["target_elapsed_s"]
    total_fast = rows[-1]["fast_elapsed_s"]
    total_safe = rows[-1]["safe_elapsed_s"]
    return {
        "rows": rows,
        "switch": switch,
        "switch_late_s": late_s,
        "switch_late_pct": round((SWITCH_LATE_RATIO - 1) * 100),
        "fast_pct": fast_pct, "safe_pct": safe_pct,
        "totals": {"target_s": int(total_target), "fast_s": int(total_fast), "safe_s": int(total_safe)},
        "basis": "target" if use_target else "prediction",
        "cutoff_breach": [r for r in rows if r.get("safe_ok") is False],
    }
