"""Santé: one visual page from measured nights and recorded activities.

Only a recorded activity can establish the after-race context. The manual feel (« Ressenti du jour ») is gone
(owner, 2026-10-31): no input, no display; its stored answers are only exported and erased (data_export,
health_consent.erase_health_data).

Opening the page syncs a stale watch in the background and reloads quietly
when something new arrived (sync-status); Réglages manage the links (status,
last sync, errors, « Réessayer », disconnect: app.routers.settings).
The old views' links (?vue=sommeil, entrainement, course, tendances) land on
the one page, at the section that holds what is left of them. An htmx call
from a page left open since an older version gets a full navigation
(HX-Redirect, HX-Refresh), never a page pasted inside the old one.
"""
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app.features import coaching_for, plan_ai_enabled
from app.dependencies import get_current_user, get_db
from app.models.lactate import LactateTest
from app.models.user import User
from app.routers.official_connectors import _queue_backfill
from app.services import (block_response, coaching, coros, d_prime, fatigue_decay, health_consent, lactate,
                          late_speed, runner_form, sante_first, sante_guide, sante_now)
from app.services.sante import health_page
from app.services.watch_sync_status import sync_notice
from app.services.viz import d_full
from app.routers.garmin import garmin_offered

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="app/templates")
templates.env.filters["d_full"] = d_full
templates.env.globals["garmin_offered"] = garmin_offered  # Garmin only through its official connection
# the plan adjusted by an AI exists (features.plan_ai_enabled): the COROS notice and /privacy say so, never before
templates.env.globals["plan_ai_active"] = plan_ai_enabled

router = APIRouter(tags=["sante"])

OLD_VIEWS = {"sommeil": "#sommeil"}  # the others land at the top (the Charge ring sums up the old Entraînement)
RANGES = ("14", "90")


def _landing(vue: str | None, r: str | None) -> str:
    """/sante (with the sleep range kept) and the section an old view's link meant."""
    return "/sante" + (f"?r={r}" if r in RANGES else "") + OLD_VIEWS.get(vue or "", "")


def _away(request: Request, url: str) -> Response:
    """A redirect, or for an htmx call (a v3 page left open: its range
    buttons) a full navigation: htmx would follow a 303 and paste the whole
    page inside the old one."""
    if request.headers.get("HX-Request"):
        return Response(status_code=204, headers={"HX-Redirect": url})
    return RedirectResponse(url, status_code=303)


@router.get("/sante", response_class=HTMLResponse)
async def sante_page(
    request: Request,
    vue: str | None = None,
    r: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if vue is not None:  # an old view's link: the one page, at its section
        return RedirectResponse(_landing(vue, r), status_code=302)
    context = await _health_context(db, user, r)
    return templates.TemplateResponse(request, "sante.html", context=context)


# Santé's computed page, kept per worker (owner, 2026-12-19: « améliorer les performances »): reading 400 nights and
# two years of sessions and computing every card took most of a load, on every opening, every tab change back to
# Santé and every quiet refresh, although the data change only when a sync brings something. A page is reused while
# its athlete's data (data_version), the profile fields it reads and its sleep range are the same, for 10 minutes at
# most (the clock's own effects: the night still awaited, a new day). One page per athlete and range; a copy of its
# top level goes out, so a caller's own keys (the follower's view drops the trends) never reach the kept one.
PAGE_TTL_S = 600
PAGE_CACHE_SIZE = 256
_PROFILE = ("timezone", "max_heart_rate", "sex", "birth_date", "birth_year", "weight_kg",
            "ftp_watts", "preferred_sports", "race_name", "race_date", "race_distance_km")
_pages: dict[tuple, tuple[tuple, dict]] = {}


def forget_pages() -> None:
    _pages.clear()


async def cached_health_page(db: AsyncSession, user: User, r: str | None = None, version: str | None = None) -> dict:
    """health_page(db, user.id, r=r), reused while nothing it reads has changed (above). `version`: the caller's
    data_version, when it has read it already."""
    version = version or await data_version(db, user.id)
    now = datetime.now(timezone.utc)
    stamp = (version, tuple(getattr(user, name, None) for name in _PROFILE), int(now.timestamp()) // PAGE_TTL_S)
    slot = (user.id, r)
    kept = _pages.get(slot)
    if kept is not None and kept[0] == stamp:
        return dict(kept[1])
    page = await health_page(db, user.id, r=r, now=now)
    _pages.pop(slot, None)
    while len(_pages) >= PAGE_CACHE_SIZE:  # the oldest first (a dict keeps its insertion order)
        _pages.pop(next(iter(_pages)))
    _pages[slot] = (stamp, page)
    return dict(page)


async def _health_context(db: AsyncSession, user: User, r: str | None = None) -> dict:
    status = await link_state(db, user.id)
    version = await data_version(db, user.id)
    try:
        page = await cached_health_page(db, user, r=r, version=version)
    except Exception:  # shown as an error, never as "connect your watch"
        logger.exception("Santé page failed for user %d", user.id)
        page = None
    # Retry sooner while last night, or COROS's separately published HRV, is pending.
    states = (page or {}).get("night_state") or {}
    night_missing = status.get("connected") and (states.get("COROS", {}).get("state") == "pending"
                                                 or states.get("COROS", {}).get("hrv_pending"))
    auto_sync = _sync_stale(user.id, ((coros, status),), STALE_NIGHT if night_missing else STALE_AFTER)
    # the consent to health data not given yet (an account from before it was asked): asked above the rings
    consent_card = not health_consent.given(user) and await health_consent.holds_health_data(db, user.id)
    # what the current text adds (the skin temperature), asked once of an athlete whose device sends it
    more_card = not consent_card and await health_consent.asks_more(db, user)
    # the latest lactate test's two thresholds (its own page, /sante/lactate): the athlete's page only
    last = await db.scalar(select(LactateTest).where(LactateTest.user_id == user.id)
                           .order_by(LactateTest.tested_on.desc(), LactateTest.id.desc()).limit(1))
    levels = lactate.thresholds(last) if last else None
    # its curve, small, with its two marks (owner, 2026-12-18: « plus de graphiques visuels moins de texte »)
    lactate_card = dict(test=last, levels=levels,
                        chart=lactate.chart(last, levels=levels) if last and levels and "lt1" in levels else None)
    # what the day holds, as tiles under the rings (owner, 2026-12-25: a reel of a one-screen dashboard; the session of
    # the day was one line since 2026-12-20): the session and the next race (services/sante_now)
    try:  # the session only for an account that has Coaching: its tile must not lead to a 404
        now_tiles = await sante_now.tiles(db, user, (await coaching.clock(db, user)).today, coaching_for(user))
    except Exception:  # never the page's failure
        logger.exception("Santé's tiles of the day failed for user %d", user.id)
        now_tiles = []
    # Forme de coureur: the critical speed week after week and the race times it gives (owner, 2026-12-20)
    try:
        runner = await runner_form.runner_form(db, user.id, (await coaching.clock(db, user)).today, version)
    except Exception:
        logger.exception("Santé's runner card failed for user %d", user.id)
        runner = None
    # Fin de sortie longue: the speed held hard after 90 min, against the critical speed (owner, 2026-12-21)
    try:
        late = await late_speed.for_athlete(db, user, (await coaching.clock(db, user)).today, version) if runner else None
    except Exception:
        logger.exception("Santé's late speed card failed for user %d", user.id)
        late = None
    # Réserve D′: how much of the reserve above critical speed the last hard run emptied (owner, 2026-12-22)
    try:
        day = (await coaching.clock(db, user)).today
        reserve = await d_prime.for_athlete(db, user, day, version) if runner else None
    except Exception:
        logger.exception("Santé's D′ reserve card failed for user %d", user.id)
        reserve = None
    # Progression par bloc: the heart rate at one same easy pace, block after block of the plan (owner, 2026-12-22:
    # moved from under Coaching's calendar, « C’est normal d’avoir progression par bloc ici ? »)
    try:
        blocks = (await block_response.for_athlete(db, user, await coaching.clock(db, user), version)
                  if page and coaching_for(user) else None)
    except Exception:
        logger.exception("Santé's blocks card failed for user %d", user.id)
        blocks = None
    # Récupération après l'effort: how long a load shows in this athlete's own nights (owner, 2026-12-21)
    try:
        decay = await fatigue_decay.for_athlete(db, user, (await coaching.clock(db, user)).today, version) if page else None
    except Exception:
        logger.exception("Santé's decay card failed for user %d", user.id)
        decay = None
    # the explanations of these cards, with their own numbers
    guide = (page or {}).get("guide") or {}
    try:
        guide = sante_guide.own(guide, runner=runner, late=late, reserve=reserve, decay=decay, blocks=blocks)
    except Exception:
        logger.exception("Santé's own guide failed for user %d", user.id)
    # nothing yet: the example of the page over the way to link a source, or to wait for one just linked
    first = await sante_first.first_view(db, user, status) if page and not page["has_data"] else None
    try:  # the watch kept on at night, said while the first nights are missing (owner, 2026-12-25)
        nights_tip = await sante_first.nights_tip(db, user, page) if page and page["has_data"] else None
    except Exception:
        logger.exception("Santé's first nights failed for user %d", user.id)
        nights_tip = None
    waiting = bool(first and first["link"] == "arriving")
    return {"user": user, "first": first, "nights_tip": nights_tip, "sync_first": waiting, "plan_offered": bool(first and coaching_for(user)), "coros": status, "page": page, "auto_sync": auto_sync, "lactate_card": lactate_card,
            "now_tiles": now_tiles, "runner": runner, "late": late, "reserve": reserve, "decay": decay,
            "guide_own": guide,
            "blocks": blocks,
            "consent_card": health_consent.texts() if consent_card else None,
            "more_card": health_consent.more() if more_card else None,
            "sync_v": version if auto_sync or waiting else None, "sync_n": 0}


def _flags(conn, service) -> tuple[bool, str | None]:
    """(needs_reauth, last_error) of a watch link as its service says them: COROS's coros.link_flags, the rule its
    coros_status reads too (a link whose tokens no configured key decrypts must be reconnected, computed when read,
    never stored; its stored error in today's wording), without its measurement counts."""
    if service is coros:
        return coros.link_flags(conn)
    return conn.needs_reauth, conn.last_error


def _link(conn, service, retryable=()) -> dict:
    """What Santé reads of a watch link (the page's sync issue line, the opening sync): connected, needs_reauth,
    last_sync_at, syncing (claimed within the service's CLAIM_TTL), last_error, retryable_partial (a transient
    partial import with a recorded sync: retried on opening, as coros_status says)."""
    if conn is None:
        return {"connected": False}
    claimed = conn.sync_claimed_at
    needs_reauth, error = _flags(conn, service)
    partial = coros._has_partial(error, *retryable) if service is coros else error in retryable
    return {"connected": True, "needs_reauth": needs_reauth, "last_sync_at": conn.last_sync_at,
            "syncing": bool(claimed and datetime.now(timezone.utc) - _utc(claimed) < service.CLAIM_TTL),
            "last_error": error,
            "sync_notice": sync_notice("COROS", error, needs_reauth),
            "retryable_partial": partial and conn.last_sync_at is not None}


async def link_state(db: AsyncSession, user_id: int) -> dict:
    """COROS's link state from the link row alone (the full coros_status counts every stored measurement:
    Réglages', never needed here, on every load and every 3-s poll). The former Garmin link is closed (4 Dec. 2026):
    Santé neither syncs nor waits for it; what it brought stays and shows as any stored data."""
    retryable = (coros.PARTIAL, coros.HRV_PARTIAL, coros.SLEEP_PARTIAL, coros.PHASES_PARTIAL,
                 coros.ACTIVITIES_PARTIAL)
    return _link(await coros.connection_for(db, user_id), coros, retryable)


@router.get("/sante/consentement", response_class=HTMLResponse)
async def health_consent_page(request: Request, next: str = "", user: User = Depends(get_current_user)):
    """The consent to health data (GDPR art. 9.2.a), asked before a new health source starts: its question, one
    tap, then back to `next` (one of the allowed targets only, services/health_consent.safe_next)."""
    target = health_consent.safe_next(next)
    if health_consent.current(user):
        return RedirectResponse(target, status_code=303)
    return templates.TemplateResponse(request, "health_consent.html", context={
        "user": user, "next": target, "not_now": health_consent.not_now_url(target), **health_consent.texts()})


@router.post("/sante/consentement", response_class=HTMLResponse)
async def health_consent_give(
    request: Request,
    next: str = Form(default=""),
    accept: str | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """« J'accepte »: the consent is dated and versioned, then `next`. From Réglages, a
    line there says so."""
    target = health_consent.safe_next(next)
    if accept == "0" and health_consent.given(user):  # « Non merci »: the previous consent stands
        health_consent.decline_added(user)
        await db.commit()
        return RedirectResponse(target, status_code=303)
    if accept != "1":
        return templates.TemplateResponse(request, "health_consent.html", status_code=400, context={
            "user": user, "next": target, "not_now": health_consent.not_now_url(target),
            "error": health_consent.MISSING, **health_consent.texts()})
    added = health_consent.given(user) and not health_consent.current(user)
    health_consent.record(user)
    await db.commit()  # before the redirect: the next request (a COROS connect) reads it
    if added:  # the nights already read are read again, for the measure just accepted
        for provider, conn_id in await health_consent.added_links(db, user.id):
            _queue_backfill(provider, conn_id)
    logger.info("Health data consent given by user %d", user.id)
    if target == "/settings#donnees":  # Réglages' « Donner mon accord »: said there, as a withdrawal is
        request.session["health_ok"] = "Consentement enregistré."
    if health_consent.leaves_site(target):
        return templates.TemplateResponse(request, "health_consent_next.html", context={"next": target},
                                          headers={"Cache-Control": "no-store"})
    return RedirectResponse(target, status_code=303)


@router.get("/accueil")
async def legacy_home(user: User = Depends(get_current_user)):
    """Keep bookmarks and older installed apps working after merging the home into Santé."""
    return RedirectResponse("/sante", status_code=302)


@router.get("/sante/sources", response_class=HTMLResponse)
async def sante_sources(request: Request, user: User = Depends(get_current_user)):
    """The references of Santé's « Comment je calcule » fold (v4.3: the fold keeps a few plain bullets, their
    sources are here): « Récupération » then « Sommeil », each the official texts first, then the studies, as links."""
    from app.services import sante_score, sante_sleep

    sections = [("Récupération", "recuperation", sante_score.linked(sante_score.REFS)),
                ("Sommeil", "sommeil", sante_score.linked(sante_sleep.REFS))]
    return templates.TemplateResponse(request, "sante_sources.html", context={"user": user, "sections": sections})


@router.get("/sante/aide", response_class=HTMLResponse)
async def sante_help(request: Request, user: User = Depends(get_current_user)):
    from app.services import sante_score

    return templates.TemplateResponse(request, "sante_help.html",
                                      context={"user": user, "method": sante_score.typo(sante_score.METHOD)})


@router.get("/sante/sommeil")
async def sante_sleep_range(request: Request, r: str | None = None, user: User = Depends(get_current_user)):
    """The old Sommeil range swap: the one page, its Sommeil section, the range kept."""
    return _away(request, _landing("sommeil", r))


async def data_version(db: AsyncSession, user_id: int) -> str:
    """Version of Santé: its rows, the phone's, the activities (activity-only syncs too; integer sums, so the hash
    is stable on PostgreSQL, whose float sums may differ in their last digits from one run to the next) and each
    watch link's state (needs_reauth, an error or not: a sync that only failed reloads the page, which then says
    so; never its last sync time: a sync that brought nothing changes nothing). The athlete's HR reference and
    preferred health source also change the interpretation even when none of the measurements changed."""
    from hashlib import sha256

    from sqlalchemy import func

    from app.models.activity import Activity
    from app.models.health import HealthMetric
    from app.models.mobile import MobileDaily
    from app.services.activity_identity import revision_sum
    from app.services.sante_training import int_sum as whole  # a NaN or ±∞ (PostgreSQL cannot cast it) counts as 0

    profile = (await db.execute(select(User.max_heart_rate, User.sex, User.birth_date, User.birth_year).where(User.id == user_id))).one_or_none()
    n, last = (await db.execute(select(func.count(HealthMetric.id), func.max(HealthMetric.updated_at)).where(
        HealthMetric.user_id == user_id))).one()
    version = f"{tuple(profile) if profile else None}-{n}-{last.isoformat() if last else ''}"
    count, updated = (await db.execute(select(func.count(MobileDaily.id), func.max(MobileDaily.updated_at)).where(
        MobileDaily.user_id == user_id))).one()
    version += f"-{count}-{updated.isoformat() if updated else ''}"
    # Activity-only watch syncs must also refresh Santé; totals catch rewrites.
    counts = (await db.execute(select(func.count(Activity.id), func.max(Activity.id), whole(Activity.moving_time),
                                      whole(Activity.distance), whole(Activity.average_heartrate, 10),
                                      whole(Activity.max_heartrate), whole(Activity.total_elevation_gain),
                                      whole(Activity.elapsed_time), revision_sum(db)).where(Activity.user_id == user_id))).one()
    version += "-" + "-".join(str(int(v or 0)) for v in counts)
    for _, service in _WATCHES:
        conn = await service.connection_for(db, user_id)
        if conn is None:
            version += "-none"
            continue
        needs_reauth, error = _flags(conn, service)
        version += "-" + repr((bool(needs_reauth), error))
    return sha256(version.encode()).hexdigest()


_WATCHES = (("COROS", coros),)  # the former Garmin link is closed (4 Dec. 2026): never synced from here
STALE_AFTER = timedelta(hours=1)
STALE_NIGHT = timedelta(minutes=30)  # last night still missing: it may have been uploaded since
MAX_POLLS = 40  # 3 s apart: the page stops waiting after 2 min
FIRST_POLLS = 60  # 10 s apart: the first data of a source just linked, awaited 10 min
JUST_SYNCED = timedelta(minutes=3)


def _utc(at: datetime) -> datetime:
    return at.replace(tzinfo=timezone.utc) if at.tzinfo is None else at.astimezone(timezone.utc)


def _claimed(conn, service) -> bool:
    return bool(conn.sync_claimed_at and datetime.now(timezone.utc) - _utc(conn.sync_claimed_at) < service.CLAIM_TTL)


def _fresh_at(link: dict, within: timedelta) -> bool:
    at = link.get("last_sync_at")
    if at is None:
        return False
    at = at.replace(tzinfo=timezone.utc) if at.tzinfo is None else at
    return datetime.now(timezone.utc) - at < within


def _sync_stale(user_id: int, links, stale_after: timedelta) -> bool:
    """Opening Santé syncs, in the background, every watch not synced within
    `stale_after`. Only a transient partial import with a recorded attempt time
    retries after a failure; auth and unreadable responses need attention in
    Réglages. True when a sync is running, so the page waits for it."""
    running = False
    for service, link in links:
        if not link.get("connected") or link.get("needs_reauth"):
            continue
        if link.get("syncing"):
            running = True
        elif (not link.get("last_error") or link.get("retryable_partial")) and not _fresh_at(link, stale_after):
            running = service.schedule_sync(user_id) or running
    return running


@router.get("/sante/sync-status", response_class=HTMLResponse)
async def sante_sync_status(
    request: Request,
    v: str = "",
    n: int = 0,
    first: bool = False,
    since: datetime | None = None,
    watches: str = "",
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Polled, quietly, while the opening sync runs: the page reloads only when
    the sync brought something new; it stops waiting after 2 min. `first`: no data yet, any source just linked
    (Strava, a phone…): the page waits for its first data, 10 min at most, asking less often."""
    if request.headers.get("accept") == "application/json":
        pending, errors, warnings = [], [], []
        for name, service in _WATCHES:
            if name not in watches.split(','):
                continue
            conn = await service.connection_for(db, user.id)
            if conn is None:
                continue
            needs_reauth, error = _flags(conn, service)
            if needs_reauth:
                errors.append(f"Reconnecte {name} dans Réglages.")
            elif _claimed(conn, service):
                pending.append(name)
            elif error:
                notice = sync_notice(name, error)
                (warnings if notice["level"] == "warning" else errors).append(notice["message"])
            elif since and (conn.last_sync_at is None or _utc(conn.last_sync_at) < _utc(since)):
                pending.append(name)  # queued but not yet claimed/completed
        state = {"pending": pending, "errors": errors}
        if warnings:
            state["warnings"] = warnings
        return JSONResponse(state, headers={"Cache-Control": "no-store"})
    try:
        link = await link_state(db, user.id)
        if link.get("syncing") and n < MAX_POLLS and not first:
            return templates.TemplateResponse(request, "partials/sante_sync.html", context={
                "request": request, "auto_sync": True, "sync_v": v, "sync_n": n + 1})
        if v and await data_version(db, user.id) != v:
            return HTMLResponse("", headers={"HX-Refresh": "true"})
        if first and v and n < FIRST_POLLS:
            return templates.TemplateResponse(request, "partials/sante_sync.html", context={
                "request": request, "sync_first": True, "sync_v": v, "sync_n": n + 1})
    except Exception:  # never leave the page waiting on an error
        logger.exception("Santé sync status failed for user %d", user.id)
    return templates.TemplateResponse(request, "partials/sante_sync.html", context={"request": request})


@router.post("/sante/sync", response_class=HTMLResponse)
async def sante_sync(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """The phone app's refresh (JSON: each linked watch queued, its progress polled on /sante/sync-status), and the
    sync button of a Santé page left open since v4 (Santé has none any more: « Réessayer » is in
    Réglages, per watch): that page just reloads — opening Santé syncs a stale watch in the background (the
    durable worker), never inline in this request (it ran Garmin's whole sync in it)."""
    if request.headers.get("accept") == "application/json":
        if request.headers.get("x-paceforge-refresh") != "1":
            raise HTTPException(403)
        started, errors = [], []
        since = datetime.now(timezone.utc).isoformat()
        for name, service in _WATCHES:
            conn = await service.connection_for(db, user.id)
            if conn is None:
                continue
            if _flags(conn, service)[0]:
                errors.append(f"Reconnecte {name} dans Réglages.")
            elif _claimed(conn, service):
                started.append(name)
            else:
                queued = await service.queue_sync(db, conn)
                if not queued:
                    await db.refresh(conn)  # another request may have reserved it meanwhile
                if queued or _claimed(conn, service):
                    started.append(name)
                else:
                    errors.append(f"{name} : synchronisation indisponible. Réessaie depuis Réglages.")
        return JSONResponse({"watches": started, "since": since, "errors": errors}, headers={"Cache-Control": "no-store"})
    return HTMLResponse("", headers={"HX-Refresh": "true"})
