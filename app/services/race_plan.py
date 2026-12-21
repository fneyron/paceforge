"""The race plan's numbers, apart from the page that shows them: the stops at the aid stations, the estimate (the
finish time with its heat and stops, a fixed point), the objective he set (and how a time saved by the page before
2026-10-14 is told from its own estimate), the Optimiste / Sécurité scenarios, the race's clock and whether he has
raced the course before. routers.simulator builds every plan on these (its _plan_bundle, race_times, the passage
table, the race list)."""
import logging
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.route import Route

logger = logging.getLogger(__name__)


def _aid_kms_from_checkpoints(cps: list[dict]) -> set:
    """Checkpoints typed as an aid station (water / full / base) are stops."""
    return {round(float(cp.get("distance_km") or 0), 1) for cp in cps if (cp.get("kind") or "none") != "none"}


def _stop_progress(cp: dict, total_km: float | None) -> float:
    return float(cp.get("distance_km") or 0) / float(total_km) if total_km else 0.5


def _aid_stops(cps: list[dict], override_min: int | None = None, finish_s: float | None = None,
               total_km: float | None = None) -> dict:
    """{km: stop seconds} for every aid station: its own value when set on the point (wins, even 0), else one value
    everywhere when set (> 0), else the stop model's median stop for its kind, at the runner's finish
    ``finish_s`` and the station's share of the distance (race_simulator.default_stop_s)."""
    from app.services.race_simulator import default_stop_s

    forced = int(override_min) * 60 if override_min else None
    out: dict = {}
    for cp in cps:
        kind = cp.get("kind") or "none"
        own = cp.get("stop_s")
        if own is not None:  # set on the point itself: wins, even 0
            if int(own) > 0:
                out[round(float(cp.get("distance_km") or 0), 1)] = int(own)
            continue
        if kind == "none":
            continue
        stop = forced if forced is not None else default_stop_s(kind, finish_s, _stop_progress(cp, total_km))
        if stop:
            out[round(float(cp.get("distance_km") or 0), 1)] = stop
    return out


ESTIMATE_PASSES = 4  # the estimate's fixed point: stops a few % of the finish, settled to the second in 2-3


def _estimate(course, profile, start_hour: int, start_minute: int, clock: dict, cps: list[dict],
              override_min: int | None, total_km: float | None, own_weather: bool = False, heat_factor: float = 1.0,
              hourly: dict | None = None, aid_kms: set | None = None, fine: list | None = None):
    """Without an objective: (course, estimate, stops). The estimate is a finish time: the moving time at his
    level, each section at its heat, plus the planned stops, which the stop model reads at that very finish (a
    fixed point). The night is read on the clock those stops make; the terrain once (``fine``). The page shows
    it as « Estimation » (to the minute) and every plan without an objective runs on it: the page's, the
    printed one, the phone's copy, the exports and the débrief."""
    from app.services.race_simulator import _fine_terrain, compute_passage_times, predict_course

    fine = fine if fine is not None else _fine_terrain(course, profile)
    course = predict_course(course, profile, start_hour=start_hour, start_minute=start_minute, fine_terrain=fine,
                            own_weather=own_weather, **clock)
    finish = float(course.predicted_total_time_s)
    stops: dict[float, int] = {}
    for _ in range(ESTIMATE_PASSES):
        now = _aid_stops(cps, override_min, finish, total_km)
        if now != stops:
            stops = now
            course = predict_course(course, profile, start_hour=start_hour, start_minute=start_minute,
                                    fine_terrain=fine, aid_stops=stops or None, own_weather=own_weather, **clock)
        secs = compute_passage_times(course, cps, None, heat_factor, start_hour, start_minute, hourly,
                                     stop_s_per_aid=(override_min or 0) * 60, aid_kms=aid_kms, aid_stops=stops)
        new = float(secs[-1]["elapsed_s"]) if secs else finish
        settled, finish = abs(new - finish) < 1.0, new
        if settled:
            break
    return course, finish, stops


def _to_minute(seconds: float) -> int:
    """A time as the page shows and plans it: to the minute (fmtHM)."""
    return int((float(seconds) + 30) // 60) * 60


# Until 2026-10-14 the page saved its objective field at every save: his objective, or its own estimate when he
# had not moved it — the moving time at his level from the route's start, his level read with the law of the day.
# Today's page saves only a time he set and marks its saves (TARGET_VERSION, params_json): a marked time is his
# objective, always. An unmarked one is that older page's estimate when within LEGACY_TARGET_SHARE of it — read
# again with that law (race_legacy, frozen for this alone: this release's law moves the owner's estimates 4-10 %)
# or as stored with the course at its import — else his objective.
TARGET_VERSION = 2
LEGACY_TARGET_SHARE = 0.02
LEGACY_TTL_S = 15 * 60
_LEGACY: dict[tuple, tuple[float, float | None]] = {}
_LEGACY_MODELS: dict[int, tuple[float, dict | None]] = {}


def _marked(route: Route) -> bool:
    return (route.params_json or {}).get("target_v") == TARGET_VERSION


def _legacy_cached(route: Route) -> tuple[bool, float | None]:
    """(known, estimate) from the per-worker cache of _legacy_estimate_s, without reading the course."""
    hit = _LEGACY.get((route.id, route.user_id, route.start_hour, route.start_minute))
    return (True, hit[1]) if hit and time.monotonic() - hit[0] < LEGACY_TTL_S else (False, None)


async def _legacy_profile(db: AsyncSession, user_id: int, profile):
    """His profile with his race model as the law before 2026-10-14 read it (race_legacy), no heat in it; the
    model per worker for LEGACY_TTL_S."""
    from app.services import race_legacy

    now = time.monotonic()
    hit = _LEGACY_MODELS.get(user_id)
    if hit and now - hit[0] < LEGACY_TTL_S:
        model = hit[1]
    else:
        model = await race_legacy.legacy_model(db, user_id)
        for k in [k for k, (at, _) in _LEGACY_MODELS.items() if now - at >= LEGACY_TTL_S]:
            del _LEGACY_MODELS[k]
        _LEGACY_MODELS[user_id] = (now, model)
    return profile.model_copy(update={"race_model": model, "race_calibration": None})


def _legacy_estimate_s(route: Route, legacy_profile) -> float | None:
    """What a page before TARGET_VERSION showed, and saved, in the objective field: the moving time at his level
    (``legacy_profile``: _legacy_profile) from the route's own start, by today's prediction (that page's
    predict_course call, without the races' mean heat); per worker for LEGACY_TTL_S. None for a bike or
    triathlon route, or without a course or a profile."""
    from app.schemas.simulator import CourseProfile
    from app.services.race_simulator import predict_course

    known, m = _legacy_cached(route)
    if known:
        return m
    if legacy_profile is None or not route.course_json or (route.sport_type or "trail") in ("bike", "triathlon"):
        return None
    key, now = (route.id, route.user_id, route.start_hour, route.start_minute), time.monotonic()
    try:
        m = float(predict_course(CourseProfile(**route.course_json), legacy_profile.model_copy(),
                                 start_hour=route.start_hour if route.start_hour is not None else 6,
                                 start_minute=route.start_minute or 0).predicted_total_time_s) or None
    except Exception:
        logger.exception("legacy estimate failed for route %s", route.id)
        m = None
    for k in [k for k, (at, _) in _LEGACY.items() if now - at >= LEGACY_TTL_S]:
        del _LEGACY[k]
    _LEGACY[key] = (now, m)
    return m


def _objective_s(route: Route, legacy_s: float | None = None, imported_s: float | None = None) -> int | None:
    """The objective he set. Saved by today's page (TARGET_VERSION): typed by him, his objective whatever the
    estimate says. Saved before: the older page's own estimate when within LEGACY_TARGET_SHARE of it — read again
    (``legacy_s``: _legacy_estimate_s) or stored at the course's import (``imported_s``, else read from the
    course) — else his objective."""
    t = route.target_time_s
    if not t:
        return None
    if _marked(route):
        return int(t)
    if imported_s is None:
        imported_s = (route.course_json or {}).get("predicted_total_time_s")
    for ref in (legacy_s, imported_s):
        try:
            if ref and abs(int(t) - float(ref)) <= LEGACY_TARGET_SHARE * float(ref):
                return None
        except (TypeError, ValueError):
            continue
    return int(t)


async def _route_objective(db: AsyncSession, route: Route, profile) -> int | None:
    """_objective_s, the older page's estimate read again only when the import's does not settle it."""
    t = _objective_s(route)
    if t is None or _marked(route) or (route.sport_type or "trail") in ("bike", "triathlon"):
        return t
    known, m = _legacy_cached(route)
    if not known:
        m = _legacy_estimate_s(route, await _legacy_profile(db, route.user_id, profile))
    return _objective_s(route, legacy_s=m)


# The former fixed Optimiste / Sécurité defaults: saved with the form until 2026-10-14 (it posted both fields),
# they are read as « automatique » (the 20th / 80th percentiles of the finish time) on settings saved before
# then. Today's form sends SCENARIO_VERSION with them (a hidden field): on those, 5 or 10 is his own choice.
LEGACY_SCENARIO_PCTS = (5.0, 10.0)
SCENARIO_VERSION = 2


def _own_pct(value, legacy: float | None) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if legacy is not None and v == legacy else v


def _scenario_settings(params: dict, profile, course, known_course: bool = False, sport: str = "trail") -> dict:
    """Optimiste / Sécurité: the athlete's own percentages when he set them, else the 20th / 80th percentiles of
    his finish time on this course (race_calibration.scenario_pcts: his races' level, how many, how far this
    course is from them). The race model counts only where it set the level (profile.race_calibration). A bike
    plan keeps the former −5 / +10 % (no data on the bike's spread)."""
    from app.services.race_calibration import course_dplus, effort_km, scenario_pcts

    if sport == "bike":
        auto_fast, auto_safe = LEGACY_SCENARIO_PCTS
    else:
        model = getattr(profile, "race_model", None) if getattr(profile, "race_calibration", None) else None
        ekm = (effort_km(course.total_distance_km, course_dplus(course))
               if course is not None and course.total_distance_km else None)
        auto_fast, auto_safe = scenario_pcts(model, ekm, known_course)
    legacy = (None, None) if params.get("scenario_v") == SCENARIO_VERSION else LEGACY_SCENARIO_PCTS
    own_fast = _own_pct(params.get("scenario_fast_pct"), legacy[0])
    own_safe = _own_pct(params.get("scenario_safe_pct"), legacy[1])
    return {
        "fast_pct": own_fast if own_fast is not None else auto_fast,
        "safe_pct": own_safe if own_safe is not None else auto_safe,
        "fast_own": own_fast, "safe_own": own_safe, "fast_auto": auto_fast, "safe_auto": auto_safe,
        "switch_km": params.get("switch_km"),
    }


async def _race_clock(db: AsyncSession, user_id: int, route: Route | None, course, **page) -> dict:
    """race_match.race_clock on the course already parsed (``page``: the page's own date, weather and start)."""
    from app.services.race_match import race_clock

    return await race_clock(db, user_id, route, getattr(course, "route_coords", None) or [], **page)


async def _known_course(db: AsyncSession, user_id: int, route: Route | None) -> bool:
    """He has raced this course before: one of his routes with a linked result is within 3 % of its distance
    and 10 % of its D+ (100 m at least) — this route itself once its result is linked."""
    from sqlalchemy import String, cast

    if route is None or not route.total_distance_km:
        return False
    km, dp = float(route.total_distance_km), float(route.total_elevation_gain or 0)
    rows = (await db.execute(
        select(Route.total_distance_km, Route.total_elevation_gain)
        .where(Route.user_id == user_id, Route.result_json.is_not(None),
               cast(Route.result_json, String) != "null")  # a result set aside is stored as JSON null
    )).all()
    return any(abs(float(k or 0) - km) <= 0.03 * km and abs(float(d or 0) - dp) <= max(100.0, 0.10 * dp)
               for k, d in rows)
