"""What leaves the simulator: the course as a GPX, the plan printed (a page, a band) or kept on the phone for
offline use, and the pacing strategy for the watch."""
import logging

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_current_user, get_db
from app.exceptions import RouteNotFoundError
from app.models.route import Route, RouteCheckpoint
from app.models.user import User
from app.routers.simulator import _pacing_guide_for, _plan_bundle, _plan_snapshot
from app.routers.simulator_shared import _attachment, _get_owned_route, _too_many_exports, _visible, templates
from app.services.auth import over_quota

logger = logging.getLogger(__name__)
router = APIRouter(tags=["simulator"])


@router.get("/api/simulator/routes/{route_id}/gpx")
async def export_route_gpx(
    route_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Export a saved route as a GPX file with checkpoints as waypoints."""
    import gpxpy
    import gpxpy.gpx

    if await over_quota("export", user=user.id):
        return _too_many_exports()
    result = await db.execute(
        select(Route).where(Route.id == route_id, Route.user_id == user.id)
    )
    route = _visible(result.scalar_one_or_none())
    if not route or not route.course_json:
        return JSONResponse({"error": "Parcours non trouvé"}, status_code=404)

    # route_coords entries are [lat, lon, cumulative_km, elevation]
    coords = route.course_json.get("route_coords", []) or []
    if not coords:
        return JSONResponse({"error": "Trace GPS indisponible"}, status_code=400)

    cp_result = await db.execute(
        select(RouteCheckpoint)
        .where(RouteCheckpoint.route_id == route_id)
        .order_by(RouteCheckpoint.distance_km)
    )
    checkpoints = cp_result.scalars().all()

    gpx = gpxpy.gpx.GPX()
    gpx.name = route.name
    gpx.creator = "PaceForge"

    track = gpxpy.gpx.GPXTrack(name=route.name)
    gpx.tracks.append(track)
    seg = gpxpy.gpx.GPXTrackSegment()
    track.segments.append(seg)
    for c in coords:
        lat, lon = c[0], c[1]
        elev = c[3] if len(c) > 3 else None
        seg.points.append(gpxpy.gpx.GPXTrackPoint(lat, lon, elevation=elev))

    def _coord_at_km(km: float):
        best, best_d = coords[0], float("inf")
        for c in coords:
            d = abs((c[2] if len(c) > 2 else 0) - km)
            if d < best_d:
                best_d, best = d, c
        return best

    for i, cp in enumerate(checkpoints, start=1):
        c = _coord_at_km(cp.distance_km)
        gpx.waypoints.append(gpxpy.gpx.GPXWaypoint(
            latitude=c[0],
            longitude=c[1],
            elevation=cp.elevation if cp.elevation is not None else (c[3] if len(c) > 3 else None),
            name=f"CP{i} — {cp.name}" if cp.name else f"CP{i}",
            description=f"km {cp.distance_km}",
        ))

    return Response(content=gpx.to_xml(), media_type="application/gpx+xml", headers=_attachment(route.name, ".gpx"))


@router.get("/simulator/routes/{route_id}/print", response_class=HTMLResponse)
async def print_route_plan(
    route_id: int, request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    route = await _get_owned_route(route_id, user, db)
    if not route or not route.course_json:
        raise RouteNotFoundError(route_id)
    return templates.TemplateResponse(request, "simulator_print.html", context=await _print_plan_context(route, db, user))


async def _print_plan_context(route: Route, db: AsyncSession, user: User) -> dict:
    """One saved plan calculation for print."""
    snap = await _plan_snapshot(route, db, user)
    b, sections, scenarios, live_applied = snap["bundle"], snap["sections"], snap["scenarios"], snap["live_applied"]
    course = b["course"]
    start_offset_s = b["start_offset_s"]

    guide = (await _pacing_guide_for(route, db, user, b)) if b["sport"] != "bike" else None
    legs_guide = None
    if guide:
        from app.services.pacing_guide import leg_instructions

        legs_guide = leg_instructions(guide, sections)
    est = int(b["estimate_s"])  # « Estimé »: the page's « Estimation », the finish with its stops
    total_fmt = f"{est // 3600}h{(est % 3600) // 60:02d}"
    # « Consignes »: per leg, the passage row's own words (cardio ceiling + what to do);
    # the pace is the cell's, so no second one here. Consecutive legs with the same
    # instruction print as one row (« → A, B, C »).
    from app.services.pacing_guide import effort_sentence

    walk_grade = int(round(float(((guide or {}).get("caps") or {}).get("walk_grade") or 18)))
    legs_rows: list[dict] = []
    for lg in legs_guide or []:
        bl = lg.get("block") or {}
        # the leg's own ceiling (the one the row and the watch show): legs merge only when it is equal
        key = (bl.get("cls"), lg.get("hr_cap"), bl.get("hr_free"), bool(lg.get("steep")))
        if legs_rows and legs_rows[-1]["key"] == key and not lg.get("steep"):
            legs_rows[-1]["to_names"].append(lg["to_name"])
        else:
            legs_rows.append({"key": key, "to_names": [lg["to_name"]], "block": lg.get("block"), "steep": lg.get("steep"), "hr_cap": lg.get("hr_cap"),
                              "effort": effort_sentence(bl.get("cls"), None, walk_grade) if bl else None})
    return {
        "day_labels": _day_labels(route.race_date),
        "legs_rows": legs_rows,
        "route": route,
        "course": course,
        "predicted_total_formatted": total_fmt,
        "sections": sections,
        # a plan he set (an objective, pinned times) or a race-day replan; the times are the plan's either way
        "has_target": b["has_objective"] or live_applied,
        "objective_s": b["objective_s"],
        "pinned": b["pinned"],
        "plan_total_s": b["plan_total_s"],
        "start_offset_s": start_offset_s,
        "scenarios": scenarios,
    }


def _day_labels(race_date: str | None, n: int = 5) -> list[str]:
    """Weekday names for day 0..n-1 of the race (« ven. », « sam. »…), or « jour 2 »… without a date."""
    from datetime import date as _d
    from datetime import timedelta

    names = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
    try:
        d0 = _d.fromisoformat((race_date or "")[:10])
        return [names[(d0 + timedelta(days=i)).weekday()] for i in range(n)]
    except ValueError:
        return [f"jour {i + 1}" for i in range(n)]


@router.get("/api/simulator/routes/{route_id}/pace-export")
async def export_pace_strategy(
    route_id: int,
    fmt: str = Query("gpx", alias="format"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Target passage times per waypoint, for the watch: timed GPX, TCX course
    (Garmin Virtual Partner) or CSV (COROS pace strategy / spreadsheet)."""
    from app.services.pace_export import build_pace_csv, build_pace_gpx, build_pace_tcx

    if await over_quota("export", user=user.id):
        return _too_many_exports()
    route = await _get_owned_route(route_id, user, db)
    if not route or not route.course_json:
        return JSONResponse({"error": "Parcours non trouvé"}, status_code=404)
    coords = route.course_json.get("route_coords") or []
    if not coords:
        return JSONResponse({"error": "Trace GPS indisponible"}, status_code=400)
    b = await _plan_bundle(route, db, user)
    segs = [g.model_dump() for g in (b["cycling"].segments if b["sport"] == "bike" else b["course"].segments)]
    leg_codes: list[str] = []
    if b["sport"] != "bike":
        from app.services.pacing_guide import leg_instructions

        leg_codes = [li["code"] for li in leg_instructions(await _pacing_guide_for(route, db, user, b), b["sections"])]
    fmt = (fmt or "gpx").lower()
    if fmt == "csv":
        body = build_pace_csv(route.name, b["sections"], b["use_target"], b["start_offset_s"], leg_codes=leg_codes, clock=b["clock"])
        # the BOM: Excel reads a CSV as UTF-8 only with it (« Départ », not « DÃ©part »)
        return Response(content="﻿" + body, media_type="text/csv; charset=utf-8",
                        headers=_attachment(route.name, "-plan.csv"))
    if fmt == "tcx":
        body = build_pace_tcx(route.name, coords, segs, b["sections"], b["use_target"], route.race_date, b["start_offset_s"], leg_codes=leg_codes,
                              clock=b["clock"])
        return Response(content=body, media_type="application/vnd.garmin.tcx+xml",
                        headers=_attachment(route.name, "-plan.tcx"))
    body = build_pace_gpx(route.name, coords, segs, b["sections"], b["use_target"], route.race_date, b["start_offset_s"], leg_codes=leg_codes,
                          clock=b["clock"])
    return Response(content=body, media_type="application/gpx+xml", headers=_attachment(route.name, "-plan.gpx"))
