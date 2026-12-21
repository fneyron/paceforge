"""The simulator's bike and triathlon plans (cycling_enabled): a bike course from its GPX, its power plan and its
checkpoints, and a triathlon (a bike course and a run course from two GPX) with its own plan. The run plan and the
race list are routers.simulator's."""
import asyncio
import json
import logging

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_current_user, get_db
from app.features import require_cycling
from app.models.route import Route, RouteCheckpoint
from app.models.user import User
from app.routers.simulator_shared import (
    _clock_to_s,
    _commit,
    _file_title,
    _get_owned_route,
    _gpx_error,
    _imported,
    _iso_date,
    _read_gpx_upload,
    _room_for_a_route,
    _route_sample_points,
    _too_many_imports,
    templates,
)
from app.services.auth import over_quota
from app.services.gpx import GpxError, import_course
from app.services.race_plan import _aid_kms_from_checkpoints, _race_clock

logger = logging.getLogger(__name__)
router = APIRouter(tags=["simulator"])


@router.post("/partials/simulator/bike-gpx-upload", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def bike_gpx_upload(
    request: Request,
    gpx_file: UploadFile,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.cycling_simulator import estimate_cda, predict_cycling_course
    from app.services.power_calculator import ftp_for_user

    if await over_quota("gpx", user=user.id):
        return _too_many_imports()
    try:
        await _room_for_a_route(db, user)
        content = await _read_gpx_upload(gpx_file)
        course, snapped_wpts, parsed = await asyncio.to_thread(
            import_course, content, None, _file_title(gpx_file.filename, "Parcours vélo"))

        ftp = await ftp_for_user(db, user)
        rider_weight = await _rider_weight(db, user)
        cda_est = await estimate_cda(db, user.id, rider_weight)
        cda_default = cda_est.estimated_cda if cda_est else 0.32
        # Default target power: 75% of FTP (endurance) if known, else 200W
        default_target = round(ftp.estimated_ftp * 0.75) if ftp else 200

        predict_cycling_course(
            course,
            target_power_watts=default_target,
            rider_weight_kg=rider_weight,
            cda=cda_default,
            ftp_watts=ftp.estimated_ftp if ftp else None,
        )

        # Persist like trail uploads: bike routes get their own detail page.
        course_data = json.loads(course.model_dump_json())
        route = Route(
            user_id=user.id,
            name=course.name,
            total_distance_km=course.total_distance_km,
            total_elevation_gain=course.total_elevation_gain,
            total_elevation_loss=course.total_elevation_loss,
            course_json=course_data,
            sport_type="bike",
        )
        db.add(route)
        await db.flush()
        for wpt in snapped_wpts:
            db.add(RouteCheckpoint(route_id=route.id, name=wpt.get("name", ""), distance_km=wpt.get("distance_km", 0), elevation=wpt.get("elevation")))
        await db.flush()
        await _commit(db)
        logger.info("Bike route %d created from GPX for user %d", route.id, user.id)
        return _imported(route, parsed.notice)
    except GpxError as exc:
        return _gpx_error(str(exc))
    except Exception:
        logger.exception("Bike GPX upload failed")
        return _gpx_error("Erreur lors de l'analyse du fichier GPX velo.")


async def _rider_weight(db: AsyncSession, user: User) -> float:
    """The athlete's weight by the one rule (services.athlete_weight: the most recent dated value among the
    weigh-ins and the typed one), else 75 kg."""
    from app.services.athlete_weight import athlete_weight

    w = await athlete_weight(db, user)
    return float(w.kg) if w else 75.0


def _bike_leg_stats(cycling, a: float, b: float) -> dict:
    """Time-weighted wind and power over a leg of the course, plus its mean speed."""
    from app.services.cycling_simulator import wind_label

    parts = [sg for sg in cycling.segments if sg.end_km > a and sg.start_km < b]
    t = sum(sg.predicted_time_s for sg in parts) or 1.0
    power = sum(sg.predicted_power_watts * sg.predicted_time_s for sg in parts) / t
    hw = sum(sg.headwind_ms * sg.predicted_time_s for sg in parts) / t * 3.6
    wk = sum(sg.wind_kmh * sg.predicted_time_s for sg in parts) / t
    speed = (b - a) / (t / 3600) if parts and t > 0 else 0.0
    return {"power_watts": round(power), "headwind_kmh": round(hw, 1), "wind_kmh": round(wk), "wind_label": wind_label(hw, wk), "speed_kmh": round(speed, 1)}


async def _bike_plan_context(request: Request, route: Route, db: AsyncSession, user: User, start_offset_override: int | None = None) -> dict:
    """Everything the bike plan page needs: prediction at the saved parameters,
    wind taken from the saved forecast at each segment's time of passage, and
    the road-book sections."""
    from app.schemas.simulator import CourseProfile
    from app.services.cycling_simulator import (
        build_bike_sections,
        estimate_cda,
        predict_cycling_course,
    )
    from app.services.power_calculator import ftp_for_user

    course = CourseProfile(**(route.course_json or {}))
    ftp = await ftp_for_user(db, user)
    p = route.params_json or {}
    rider_weight = float(p.get("rider_weight_kg") or await _rider_weight(db, user))
    bike_weight = float(p.get("bike_weight_kg") or 9.0)
    crr = float(p.get("crr") or 0.005)
    cda_est = await estimate_cda(db, user.id, rider_weight, bike_weight, crr=crr)
    cda = float(p.get("cda") or (cda_est.estimated_cda if cda_est else 0.32))
    target = float(p.get("target_power_watts") or (round(ftp.estimated_ftp * 0.75) if ftp else 200))
    weather = route.weather_json or {}
    wind_mode = p.get("wind_mode") or ("auto" if weather else "none")
    start_hour = route.start_hour if route.start_hour is not None else 8
    start_minute = route.start_minute or 0
    start_offset = start_hour * 3600 + start_minute * 60
    if start_offset_override is not None:  # e.g. triathlon: bike starts after swim + T1
        start_offset = int(start_offset_override) % 86400
        start_hour, start_minute = start_offset // 3600, (start_offset % 3600) // 60

    hourly_wind = None
    wind_speed, wind_dir, wind_source = 0.0, None, None
    if wind_mode == "auto" and weather:
        hw = weather.get("hourly") or {}
        if hw.get("wind"):
            hourly_wind = {"speed": hw["wind"], "dir": hw.get("wind_dir") or [], "points": hw.get("points") or [],
                           # the air density at each segment's time of passage
                           "temps": hw.get("temps") or [], "elevation": hw.get("elevation")}
        else:
            wind_speed = float(weather.get("wind_speed_kmh") or 0)
            wind_dir = weather.get("wind_direction_deg")
        wind_source = weather.get("source")
    elif wind_mode == "manual":
        wind_speed = float(p.get("wind_speed_kmh") or 0)
        wind_dir = p.get("wind_direction_deg")

    def _predict(watts: float):
        return predict_cycling_course(
            course, target_power_watts=watts, rider_weight_kg=rider_weight, bike_weight_kg=bike_weight,
            cda=cda, crr=crr, wind_speed_kmh=wind_speed, wind_direction_deg=wind_dir, wind_source=wind_source,
            ftp_watts=ftp.estimated_ftp if ftp else None, hourly_wind=hourly_wind, start_offset_s=start_offset,
        )

    cycling = _predict(target)
    sections = build_bike_sections(cycling, start_offset)

    # Objective → the constant power it takes (the bike's "even effort").
    required_power = None
    if route.target_time_s and start_offset_override is None:
        from app.services.cycling_simulator import solve_power_for_time

        stop_total = (route.stop_minutes or 0) * 60 * len(_aid_kms_from_checkpoints(
            [cp.as_dict() for cp in (await db.execute(
                select(RouteCheckpoint).where(RouteCheckpoint.route_id == route.id))).scalars().all()]))
        required_power = solve_power_for_time(_predict, max(1, route.target_time_s - stop_total))

    # Checkpoints (aid stations) with passage times, cutoffs and autonomy — the
    # same table as the trail plan, fed by the power model.
    cps: list[dict] = []
    cp_ids: list[int] = []
    passages: list[dict] = []
    autonomy: list[dict] = []
    if start_offset_override is None:
        from app.services.checkpoints import annotate_cutoffs, autonomy_legs
        from app.services.cycling_simulator import build_bike_passage_sections

        cp_res = await db.execute(select(RouteCheckpoint).where(RouteCheckpoint.route_id == route.id).order_by(RouteCheckpoint.distance_km))
        cp_rows = cp_res.scalars().all()
        cps = [cp.as_dict() for cp in cp_rows]
        cp_ids = [cp.id for cp in cp_rows]
        aid = _aid_kms_from_checkpoints(cps)
        passages = build_bike_passage_sections(
            cycling, cps, start_offset, route.target_time_s, stop_s_per_aid=(route.stop_minutes or 0) * 60, aid_kms=aid,
        )
        passages = annotate_cutoffs(passages, cps, start_offset)
        autonomy = autonomy_legs(cps, cycling.total_distance_km, passages)
        for ps in passages:
            ps.update(_bike_leg_stats(cycling, float(ps.get("start_km") or 0), float(ps.get("end_km") or 0)))
    return {
        "request": request, "user": user, "route": route,
        "cycling": cycling, "cycling_json": cycling.model_dump_json(), "sections": sections,
        "checkpoints": cps, "cp_ids": cp_ids, "passages": passages, "autonomy": autonomy, "required_power": required_power,
        "kinds": __import__("app.services.checkpoints", fromlist=["KINDS"]).KINDS,
        "ftp": ftp, "cda_est": cda_est,
        "params": {
            "target_power_watts": int(round(target)), "rider_weight_kg": rider_weight, "bike_weight_kg": bike_weight,
            "cda": cda, "crr": crr, "wind_mode": wind_mode,
            "wind_speed_kmh": float(p.get("wind_speed_kmh") or weather.get("wind_speed_kmh") or 0),
            "wind_direction_deg": p.get("wind_direction_deg") if p.get("wind_direction_deg") is not None else weather.get("wind_direction_deg"),
        },
        "weather": weather, "start_hour": start_hour, "start_minute": start_minute, "start_offset_s": start_offset,
    }


@router.post("/api/simulator/routes/{route_id}/bike", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def save_bike_plan(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    target_power_watts: float = Form(...),
    rider_weight_kg: float = Form(...),
    bike_weight_kg: float = Form(default=9.0),
    cda: float = Form(default=0.32),
    crr: float = Form(default=0.005),
    race_date: str = Form(default=""),
    start_time: str = Form(default="08:00"),
    wind_mode: str = Form(default="auto"),
    wind_speed_kmh: float = Form(default=0.0),
    wind_direction_deg: float | None = Form(default=None),
    refresh_weather: str = Form(default=""),
    target_h: str = Form(default=""),
    target_m: str = Form(default=""),
    stop_minutes: str = Form(default=""),
):
    """Save the bike plan parameters (+ date/start/objective), refresh the
    forecast when needed, and re-render the plan."""
    route = await _get_owned_route(route_id, user, db)
    if not route or route.sport_type != "bike":
        return HTMLResponse("", status_code=404)
    try:
        th, tm = int(target_h or 0), int(target_m or 0)
        route.target_time_s = th * 3600 + tm * 60 if (th or tm) else None
    except ValueError:
        pass
    try:
        route.stop_minutes = int(stop_minutes) if stop_minutes.strip() else None
    except ValueError:
        pass

    route.params_json = {  # over the dict: the activities set aside by the débrief live there too
        **(route.params_json or {}),
        "target_power_watts": max(30.0, target_power_watts), "rider_weight_kg": rider_weight_kg,
        "bike_weight_kg": bike_weight_kg, "cda": cda, "crr": crr,
        "wind_mode": wind_mode if wind_mode in ("auto", "manual", "none") else "auto",
        "wind_speed_kmh": wind_speed_kmh, "wind_direction_deg": wind_direction_deg,
    }
    route.race_date = _iso_date(race_date)
    st = _clock_to_s(start_time)
    if st is not None:
        route.start_hour, route.start_minute = st // 3600, (st % 3600) // 60

    saved = route.weather_json or {}
    if route.race_date and (refresh_weather or not saved or saved.get("date") != route.race_date):
        coords = (route.course_json or {}).get("route_coords") or []
        if coords:
            from app.services.weather import get_weather_forecast

            cp_res = await db.execute(select(RouteCheckpoint).where(RouteCheckpoint.route_id == route.id).order_by(RouteCheckpoint.distance_km))
            w = await get_weather_forecast(coords[0][0], coords[0][1], route.race_date, points=_route_sample_points(route, [cp.as_dict() for cp in cp_res.scalars().all()]))
            if w:
                w["date"] = route.race_date
                route.weather_json = w
    await db.flush()

    ctx = await _bike_plan_context(request, route, db, user)
    return templates.TemplateResponse(
        request, "partials/bike_plan.html", context=ctx, headers={"Cache-Control": "no-store"},
    )


async def _create_run_route_from_gpx(content: bytes, filename: str, user: User, db: AsyncSession) -> tuple[Route, str | None]:
    """The route, and the import's notice when the file held several tracks."""
    from app.services.race_simulator import build_athlete_gradient_profile, predict_course

    course, snapped, parsed = await asyncio.to_thread(import_course, content, None, _file_title(filename, "Course"))
    profile = await build_athlete_gradient_profile(db, user.id)
    course = predict_course(course, profile)
    route = Route(
        user_id=user.id, name=course.name, total_distance_km=course.total_distance_km,
        total_elevation_gain=course.total_elevation_gain, total_elevation_loss=course.total_elevation_loss,
        course_json=json.loads(course.model_dump_json()), sport_type="trail",
    )
    db.add(route)
    await db.flush()
    for wpt in snapped:
        db.add(RouteCheckpoint(route_id=route.id, name=wpt.get("name", ""), distance_km=wpt.get("distance_km", 0), elevation=wpt.get("elevation")))
    await db.flush()
    return route, parsed.notice


async def _create_bike_route_from_gpx(content: bytes, filename: str, user: User, db: AsyncSession) -> tuple[Route, str | None]:
    course, _, parsed = await asyncio.to_thread(import_course, content, None, _file_title(filename, "Parcours vélo"))
    route = Route(
        user_id=user.id, name=course.name, total_distance_km=course.total_distance_km,
        total_elevation_gain=course.total_elevation_gain, total_elevation_loss=course.total_elevation_loss,
        course_json=json.loads(course.model_dump_json()), sport_type="bike",
    )
    db.add(route)
    await db.flush()
    return route, parsed.notice


_TRI_IF_BY_FORMAT = {"S": (0.90, 1.00), "M": (0.80, 0.90), "half": (0.75, 0.85), "full": (0.65, 0.75)}


_POWER_ZONES = [("Z1 Récupération", 0.0, 0.55), ("Z2 Endurance", 0.56, 0.75), ("Z3 Tempo", 0.76, 0.90),
                ("Z4 Seuil", 0.91, 1.05), ("Z5 VO2max", 1.06, 1.20), ("Z6 Anaérobie", 1.21, 1.50)]


@router.post("/api/simulator/triathlon", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def create_triathlon(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    name: str = Form(default="Triathlon"),
    tri_format: str = Form(default="half"),
    swim_distance_m: float = Form(default=1500),
    swim_pace: str = Form(default="2:00"),
    t1_min: float = Form(default=3),
    t2_min: float = Form(default=2),
    race_date: str = Form(default=""),
    start_time: str = Form(default="07:00"),
    bike_route_id: str = Form(default=""),
    run_route_id: str = Form(default=""),
    bike_gpx: UploadFile | None = File(default=None),
    run_gpx: UploadFile | None = File(default=None),
):
    """Create a triathlon from two legs (existing routes or fresh GPX uploads)."""
    from app.services.triathlon import DEFAULT_T1_S, DEFAULT_T2_S, parse_pace_100m

    def err(msg: str) -> HTMLResponse:
        return HTMLResponse(f'<div class="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-600">{msg}</div>')

    if (bike_gpx or run_gpx) and await over_quota("gpx", user=user.id):
        return _too_many_imports()
    try:
        bike = run = bike_note = run_note = None
        await _room_for_a_route(db, user)
        if bike_gpx is not None and bike_gpx.filename:
            bike, bike_note = await _create_bike_route_from_gpx(await _read_gpx_upload(bike_gpx), bike_gpx.filename, user, db)
        elif bike_route_id.strip():
            bike = await _get_owned_route(int(bike_route_id), user, db)
        if run_gpx is not None and run_gpx.filename:
            run, run_note = await _create_run_route_from_gpx(await _read_gpx_upload(run_gpx), run_gpx.filename, user, db)
        elif run_route_id.strip():
            run = await _get_owned_route(int(run_route_id), user, db)
        if not bike or bike.sport_type != "bike":
            return err("Il manque le parcours vélo : choisis-en un ou importe son GPX.")
        if not run or run.sport_type == "bike":
            return err("Il manque le parcours à pied : choisis-en un ou importe son GPX.")

        pace_s = parse_pace_100m(swim_pace) or 120.0
        st = _clock_to_s(start_time)
        tri = Route(
            user_id=user.id, name=(name or "Triathlon").strip()[:255],
            total_distance_km=round(swim_distance_m / 1000 + bike.total_distance_km + run.total_distance_km, 2),
            total_elevation_gain=(bike.total_elevation_gain or 0) + (run.total_elevation_gain or 0),
            total_elevation_loss=(bike.total_elevation_loss or 0) + (run.total_elevation_loss or 0),
            course_json=None, sport_type="triathlon",
            race_date=race_date.strip() or None,
            start_hour=(st // 3600) if st is not None else 7,
            start_minute=((st % 3600) // 60) if st is not None else 0,
            params_json={
                "format": tri_format if tri_format in _TRI_IF_BY_FORMAT else "half",
                "swim_distance_m": float(swim_distance_m), "swim_pace_s_100m": float(pace_s),
                "t1_s": int(t1_min * 60) if t1_min is not None else DEFAULT_T1_S,
                "t2_s": int(t2_min * 60) if t2_min is not None else DEFAULT_T2_S,
                "bike_route_id": bike.id, "run_route_id": run.id,
            },
        )
        db.add(tri)
        await db.flush()
        await _commit(db)
        logger.info("Triathlon %d created for user %d (bike %d, run %d)", tri.id, user.id, bike.id, run.id)
        return _imported(tri, " ".join(n for n in (bike_note, run_note) if n), "p-3")
    except ValueError as e:
        return err(str(e))
    except Exception:
        logger.exception("Triathlon creation failed")
        return err("Erreur lors de la création du triathlon. Vérifie les fichiers GPX.")


async def _tri_plan_context(request: Request, route: Route, db: AsyncSession, user: User) -> dict:
    from app.schemas.simulator import CourseProfile
    from app.services.power_calculator import ftp_for_user
    from app.services.race_simulator import build_athlete_gradient_profile, predict_course
    from app.services.triathlon import (
        DEFAULT_T1_S,
        DEFAULT_T2_S,
        FORMATS,
        build_timeline,
        fmt_pace_100m,
    )

    p = route.params_json or {}
    bike = await _get_owned_route(int(p["bike_route_id"]), user, db) if p.get("bike_route_id") else None
    run = await _get_owned_route(int(p["run_route_id"]), user, db) if p.get("run_route_id") else None
    if bike and (bike.sport_type != "bike" or not bike.course_json):
        bike = None
    if run and (run.sport_type == "bike" or not run.course_json):
        run = None

    swim_m = float(p.get("swim_distance_m") or 1500)
    pace_s = float(p.get("swim_pace_s_100m") or 120)
    swim_s = int(round(swim_m / 100.0 * pace_s))
    t1_s = int(p["t1_s"]) if p.get("t1_s") is not None else DEFAULT_T1_S
    t2_s = int(p["t2_s"]) if p.get("t2_s") is not None else DEFAULT_T2_S
    start_hour = route.start_hour if route.start_hour is not None else 7
    start_minute = route.start_minute or 0
    start_offset = start_hour * 3600 + start_minute * 60

    bike_s, bike_ctx = 0, None
    if bike:
        bike_ctx = await _bike_plan_context(request, bike, db, user, start_offset_override=start_offset + swim_s + t1_s)
        bike_s = int(bike_ctx["cycling"].predicted_total_time_s)

    run_s, run_pred_s = 0, None
    if run:
        profile = await build_athlete_gradient_profile(db, user.id)
        run_start = start_offset + swim_s + t1_s + bike_s + t2_s
        run_course = CourseProfile(**(run.course_json or {}))
        course = predict_course(
            run_course, profile,
            start_hour=int(run_start // 3600) % 24, start_minute=int((run_start % 3600) // 60),
            **await _race_clock(db, user.id, route, run_course),
        )
        run_pred_s = int(course.predicted_total_time_s)
        run_s = int(run.target_time_s or run_pred_s)

    timeline = build_timeline(start_offset, swim_s, t1_s, bike_s, t2_s, run_s)
    total_s = swim_s + t1_s + bike_s + t2_s + run_s

    ftp = await ftp_for_user(db, user)
    fmt = raw if isinstance(raw := p.get("format"), str) and raw in _TRI_IF_BY_FORMAT else "half"
    power = None
    if ftp:
        lo, hi = _TRI_IF_BY_FORMAT[fmt]
        power = {
            "ftp": int(round(ftp.estimated_ftp)), "if_lo": lo, "if_hi": hi,
            "lo": int(round(ftp.estimated_ftp * lo)), "hi": int(round(ftp.estimated_ftp * hi)),
            "zones": [{"name": n, "lo": int(round(ftp.estimated_ftp * a)), "hi": int(round(ftp.estimated_ftp * b))} for n, a, b in _POWER_ZONES],
            "bike_target": bike_ctx["params"]["target_power_watts"] if bike_ctx else None,
            "bike_if": round(bike_ctx["params"]["target_power_watts"] / ftp.estimated_ftp, 2) if bike_ctx and ftp.estimated_ftp else None,
        }

    return {
        "request": request, "user": user, "route": route, "params": p, "fmt": fmt, "formats": FORMATS,
        "bike": bike, "run": run, "bike_ctx": bike_ctx, "run_pred_s": run_pred_s,
        "swim_m": swim_m, "swim_pace": fmt_pace_100m(pace_s), "swim_s": swim_s, "t1_s": t1_s, "t2_s": t2_s,
        "bike_s": bike_s, "run_s": run_s, "total_s": total_s, "timeline": timeline,
        "power": power, "ftp": ftp,
        "start_hour": start_hour, "start_minute": start_minute, "start_offset_s": start_offset,
    }


@router.post("/api/simulator/routes/{route_id}/tri", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def save_tri_plan(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    tri_format: str = Form(default="half"),
    swim_distance_m: float = Form(default=1500),
    swim_pace: str = Form(default="2:00"),
    t1_min: float = Form(default=3),
    t2_min: float = Form(default=2),
    race_date: str = Form(default=""),
    start_time: str = Form(default="07:00"),
):
    from app.services.triathlon import parse_pace_100m

    route = await _get_owned_route(route_id, user, db)
    if not route or route.sport_type != "triathlon":
        return HTMLResponse("", status_code=404)
    p = dict(route.params_json or {})
    p.update({
        "format": tri_format if tri_format in _TRI_IF_BY_FORMAT else p.get("format", "half"),
        "swim_distance_m": float(swim_distance_m), "swim_pace_s_100m": float(parse_pace_100m(swim_pace) or p.get("swim_pace_s_100m") or 120),
        "t1_s": int(max(0.0, t1_min) * 60), "t2_s": int(max(0.0, t2_min) * 60),
    })
    route.params_json = p
    route.race_date = _iso_date(race_date)
    st = _clock_to_s(start_time)
    if st is not None:
        route.start_hour, route.start_minute = st // 3600, (st % 3600) // 60
    await db.flush()
    ctx = await _tri_plan_context(request, route, db, user)
    return templates.TemplateResponse(request, "partials/tri_plan.html", context=ctx, headers={"Cache-Control": "no-store"})


async def _render_bike_plan(request: Request, route: Route, db: AsyncSession, user: User) -> HTMLResponse:
    ctx = await _bike_plan_context(request, route, db, user)
    return templates.TemplateResponse(request, "partials/bike_plan.html", context=ctx, headers={"Cache-Control": "no-store"})


@router.post("/api/simulator/routes/{route_id}/checkpoints", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def add_checkpoint(
    route_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    name: str = Form(default=""),
    distance_km: float = Form(...),
):
    from app.services.race_simulator import _elevation_at_km

    route = await _get_owned_route(route_id, user, db)
    if not route or not route.course_json:
        return HTMLResponse("", status_code=404)
    if name.strip() and 0 < distance_km < (route.total_distance_km or 0):
        from app.schemas.simulator import CourseProfile

        elev = _elevation_at_km(CourseProfile(**route.course_json), float(distance_km))
        db.add(RouteCheckpoint(route_id=route.id, name=name.strip()[:100], distance_km=round(float(distance_km), 1), elevation=elev))
        await db.flush()
    return await _render_bike_plan(request, route, db, user)


@router.post("/api/simulator/routes/{route_id}/checkpoints/{cp_id}", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def update_checkpoint(
    route_id: int,
    cp_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.checkpoints import normalize_checkpoint

    route = await _get_owned_route(route_id, user, db)
    if not route:
        return HTMLResponse("", status_code=404)
    cp = (await db.execute(select(RouteCheckpoint).where(RouteCheckpoint.id == cp_id, RouteCheckpoint.route_id == route.id))).scalar_one_or_none()
    if cp:
        form = await request.form()
        data = cp.as_dict()
        for key in ("name", "distance_km", "kind", "cutoff_clock", "target_s"):
            if key in form:
                data[key] = form.get(key)
        for key in ("crew", "drop_bag"):
            if key in form:
                data[key] = str(form.get(key)).lower() in ("1", "true", "on")
        n = normalize_checkpoint(data)
        if n["name"] and 0 < n["distance_km"] < (route.total_distance_km or 0):
            cp.name, cp.distance_km = n["name"], n["distance_km"]
        cp.kind, cp.crew, cp.drop_bag, cp.cutoff_clock = n["kind"], n["crew"], n["drop_bag"], n["cutoff_clock"]
        cp.target_s = n["target_s"]
        await db.flush()
    return await _render_bike_plan(request, route, db, user)


@router.post("/api/simulator/routes/{route_id}/checkpoints/{cp_id}/delete", response_class=HTMLResponse, dependencies=[Depends(require_cycling)])
async def delete_checkpoint(
    route_id: int,
    cp_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    route = await _get_owned_route(route_id, user, db)
    if not route:
        return HTMLResponse("", status_code=404)
    cp = (await db.execute(select(RouteCheckpoint).where(RouteCheckpoint.id == cp_id, RouteCheckpoint.route_id == route.id))).scalar_one_or_none()
    if cp:
        await db.delete(cp)
        await db.flush()
    return await _render_bike_plan(request, route, db, user)
