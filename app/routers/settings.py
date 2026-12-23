import asyncio
import logging
import math
from functools import partial
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app.connectors import HEALTH_PROVIDERS, ready, visible_to
from app.connectors import base as official
from app.csrf import check_csrf, csrf
from app.dependencies import get_current_user, get_optional_user, get_db
from app.features import cycling_enabled, plan_ai_enabled
from app.models.activity import Activity
from app.models.official_connection import OfficialConnection
from app.models.user import User
from app.services import api_tokens
from app.services import coros as coros_service
from app.services import garmin as garmin_service
from app.services import health_consent, mcp_grants
from app.services.coros import coros_status
from app.services.strava import disconnect as strava_disconnect_link
from app.services.strava import strava_status

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="app/templates")
templates.env.globals["cycling_enabled"] = cycling_enabled
# the plan adjusted by an AI exists (features.plan_ai_enabled): the COROS notice and /privacy say so, never before
templates.env.globals["plan_ai_active"] = plan_ai_enabled

router = APIRouter(tags=["settings"])


@router.get("/connections/{provider}", response_class=HTMLResponse)
async def connection_page(provider: str, request: Request, user: User | None = Depends(get_optional_user),
                          db: AsyncSession = Depends(get_db)):
    names = {"coros": "COROS", "garmin": "Garmin Connect", "strava": "Strava"}  # Garmin's app in full (its guidelines)
    if provider not in names:
        return HTMLResponse("", status_code=404)
    if user is None:
        return RedirectResponse(f"/auth/login?next={provider}", status_code=303)
    state = (strava_status(user) if provider == "strava" else
             await coros_status(db, user.id) if provider == "coros" else {"connected": False})
    if provider != "strava" and ready(provider) and await official.connection_for(db, user.id, provider):
        state = await official.status(db, user.id, provider)  # the official link (app.connectors) wins
    closed = None
    if provider == "garmin" and not state["connected"] and not visible_to("garmin", user.id):
        # the former login is closed (4 Dec. 2026): one sentence, never a form (the phone app opens this page)
        closed = await garmin_service.closed_notice(db, user.id) or garmin_service.UNAVAILABLE
    return templates.TemplateResponse(request, "connection.html", context={
        "user": user, "provider": provider, "name": names[provider], "w": state, "closed": closed,
        # the official flow (app.connectors) says its outcome under its own key (routers/official_connectors._back)
        "ok": request.session.pop(f"{provider}_ok", None) or request.session.pop(f"official_{provider}_ok", None),
        "error": request.session.pop(f"{provider}_error", None) or request.session.pop(f"official_{provider}_error", None),
        "connection_next": "devices",
    }, headers={"Cache-Control": "no-store", "Referrer-Policy": "same-origin"})


async def _settings_context(request: Request, user: User, db: AsyncSession, **flags) -> dict:
    """Everything the settings page needs — shared by every handler that
    re-renders it."""
    total = (await db.execute(select(func.count(Activity.id)).where(Activity.user_id == user.id))).scalar() or 0
    ftp_est = None
    if cycling_enabled():  # the FTP field only shows with the bike planner
        from app.services.power_calculator import ftp_for_user

        try:
            ftp_est = await ftp_for_user(db, user)
        except Exception:
            logger.exception("FTP estimate failed on the settings page")

    flags.setdefault("ftp_est", ftp_est)
    flags.setdefault("coros", await coros_status(db, user.id))
    # the former Garmin link, closed: one sentence for an athlete it served, nothing for the others
    flags.setdefault("garmin_closed", await garmin_service.closed_notice(db, user.id))
    flags.setdefault("strava", strava_status(user))
    # the official connections (app.connectors): none while every connector is off
    flags.setdefault("official", await official.statuses(db, user.id, request.session))
    given = health_consent.given(user)
    flags.setdefault("health_consent_on", health_consent.given_on(user) if given else None)
    # without the consent, an account holding health data may refuse and erase it (« Refuser et effacer »)
    flags.setdefault("health_held", not given and await health_consent.holds_health_data(db, user.id))
    flags.setdefault("consent_kept", health_consent.KEPT)
    flags.setdefault("api_tokens", await _api_rows(db, user))
    flags.setdefault("api_max", api_tokens.MAX_ACTIVE)
    flags.setdefault("assistants", await _assistant_rows(db, user))
    flags.setdefault("mcp_url", mcp_grants.mcp_url())
    flags.setdefault("csrf_token", csrf(request))
    # the plan adjusted by an AI (services/plan_ai): the switch, only while the feature is on and offered to the account
    from app.services import plan_ai

    flags.setdefault("plan_ai", await plan_ai.offer(db, user))
    # the plan's sessions on the Garmin watch (services/watch_targets): None while it is off or without a link
    from app.services import watch_targets

    flags.setdefault("watch", await watch_targets.block(db, user))
    flags.setdefault("watch_wahoo", await watch_targets.block(db, user, "wahoo"))
    # today's session on the COROS watch (services/coros_watch): its switch, with a usable COROS link and a plan
    from app.services import coros_watch

    flags.setdefault("coros_watch", await coros_watch.offer(db, user))
    # Réglages › Connexions › Apple Santé: the phones linked (the same rows /mobile/devices lists)
    if "phones_linked" not in flags:
        flags["phones_linked"], flags["phones_last_sync"] = await _phones_linked(db, user.id)
    # Profil › « FC maximale » left empty: the one every page uses, said instead of a bare « auto »
    if "hr_auto" not in flags:
        flags["hr_auto"] = None if user.max_heart_rate else await _hr_auto(db, user)
    # Profil › « Source prioritaire »: only with two sources or more to choose from
    flags.setdefault("health_sources", await _health_sources(db, user.id, flags))
    # Entraînement and Partage: the plan's settings (once Coaching's « Options du plan »), while Coaching exists
    from app import features

    flags.setdefault("coaching_on", features.coaching_for(user))
    if "tools" not in flags:
        flags["tools"] = await _plan_tools(db, user) if flags["coaching_on"] else None

    from app.services.heart_rate_reference import birth_date_bounds

    flags["birth_date_min"], flags["birth_date_max"] = birth_date_bounds(datetime.now(timezone.utc).date())
    return {"request": request, "user": user, "activity_count": total, **flags}


async def _plan_tools(db: AsyncSession, user: User) -> dict | None:
    """Réglages › Entraînement and Partage (routers.coaching._tools): None without a plan of the athlete's own."""
    from app.routers import coaching as rc
    from app.services import coaching as co

    plan = await co.get_plan(db, user.id)
    if plan is None:
        return None
    state = await co.sync(db, plan, user, watch=False)  # reading Réglages sends nothing to a watch
    await db.commit()
    return await rc._tools(db, rc.Scope(user, user, False), state.plan, runs=state.runs, state=state)


# ?outil=… (the plan's forms come back with it, and the app's agenda sign-in): the row of Réglages that opens
TOOL_ROWS = {"agenda": "agenda", "agenda-lu": "agenda", "forme": "form", "fixe": None, "calendrier": "feed",
             "partage": "share", "methode": "how", "suivre": "follow", "montre": None, "options": None}
# where each row is, for a form's redirect: /settings?outil=<key>#<anchor>
TOOL_ANCHORS = {"agenda": "agenda", "agenda-lu": "agenda", "forme": "entrainement", "fixe": "entrainement",
                "calendrier": "calendrier", "partage": "partage", "methode": "methode", "suivre": "suivre",
                "montre": "entrainement", "options": "entrainement"}


def tool_url(outil: str, **query: str) -> str:
    """Réglages on one of the plan's rows, open: where its forms come back."""
    from urllib.parse import urlencode

    return f"/settings?{urlencode({'outil': outil, **query})}#{TOOL_ANCHORS[outil]}"


async def render(request: Request, user: User, db: AsyncSession, status_code: int = 200, **flags):
    """Réglages drawn again with a message on one of its rows (a form refused: answered 200 or its own status)."""
    ctx = await _settings_context(request, user, db, **flags)
    return templates.TemplateResponse(request, "settings.html", context=ctx, status_code=status_code)


async def _hr_auto(db: AsyncSession, user: User) -> int | None:
    """The maximum heart rate read from the runs, else from the age (heart_rate_reference.resolve); None: neither."""
    from app.services import heart_rate_reference
    from app.services.sante_training import athlete_today

    try:
        peak = (await heart_rate_reference.for_athlete(db, user.id, await athlete_today(db, user.id)))["reference"]
    except Exception:
        logger.exception("The maximum heart rate failed on the settings page")
        return None
    return round(peak) if peak else None


async def _phones_linked(db: AsyncSession, user_id: int) -> tuple[int, str | None]:
    """The phones linked to the account, and when the last of them sent something (« il y a 2 h »)."""
    from app.models.mobile import MobileDevice
    from app.services.health import _ago

    count, latest = (await db.execute(select(func.count(), func.max(MobileDevice.last_sync_at)).where(
        MobileDevice.user_id == user_id, MobileDevice.token_hash.is_not(None)))).one()
    return count or 0, _ago(latest) if latest else None


SOURCES_DAYS = 60  # a source that wrote a health value within this many days still competes for a day


async def _health_sources(db: AsyncSession, user_id: int, flags: dict) -> list[str]:
    """The health sources « Source prioritaire » chooses between (health_sources.WATCH_PRIORITY): those linked now (COROS,
    the official Garmin, Oura, WHOOP and Withings links, a phone) and those that wrote a value in the last SOURCES_DAYS days (a closed link's
    data still competes). One DISTINCT over the account's recent rows (ix_health_metrics_user_metric_date)."""
    from datetime import timedelta

    from app.models.health import HealthMetric
    from app.services.health_sources import WATCH_PRIORITY, family

    found = set()
    if (flags.get("coros") or {}).get("connected"):
        found.add("COROS")
    linked = {o.get("provider") for o in flags.get("official") or [] if o.get("connected")}
    found.update(name for provider, name in (("garmin", "Garmin"), ("oura", "Oura"), ("whoop", "WHOOP"),
                                             ("withings", "Withings"))
                 if provider in linked)
    if flags.get("phones_linked"):
        found.add("Apple Santé")
    since = datetime.now(timezone.utc).date() - timedelta(days=SOURCES_DAYS)
    rows = await db.scalars(select(HealthMetric.source).where(HealthMetric.user_id == user_id,
                                                              HealthMetric.date >= since).distinct())
    found.update(family(src) for src in rows if src)
    return [src for src in WATCH_PRIORITY if src in found]


def _when(moment: datetime | None, zone, with_time: bool = False) -> str | None:
    """« 15 novembre 2026 », « … à 14:32 », on the athlete's clock."""
    from app.services.model_stats import fmt_date

    if moment is None:
        return None
    local = (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone(zone)
    return fmt_date(local.date().isoformat()) + (f" à {local:%H:%M}" if with_time else "")


async def _api_rows(db: AsyncSession, user: User) -> list[dict]:
    """Réglages › Accès API: the account's live keys, the newest first (never the key, only its first characters)."""
    from app.services.timezones import athlete_zone

    zone = athlete_zone(user)
    return [{"id": t.id, "name": t.name, "prefix": t.prefix, "health": t.health, "created": _when(t.created_at, zone),
             "last_used": _when(t.last_used_at, zone, with_time=True)} for t in await api_tokens.active(db, user.id)]


async def _assistant_rows(db: AsyncSession, user: User) -> list[dict]:
    """Réglages › Connexions › Claude: the assistants linked to the account (services/mcp_grants)."""
    from app.services.timezones import athlete_zone

    zone = athlete_zone(user)
    return [{"id": g.id, "name": g.client_name, "health": g.health, "wide": g.wide, "created": _when(g.created_at, zone),
             "last_used": _when(g.last_used_at, zone, with_time=True)} for g in await mcp_grants.active(db, user.id)]


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(
    request: Request,
    outil: str | None = None,
    connexion: str | None = None,
    resultat: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """`outil`: the plan's row a form came back to (open); back from a Google Agenda or Outlook sign-in, its outcome
    in one line (two codes, never a message)."""
    from app.routers.coaching import AGENDA_ASKED
    from app.services import coaching_accounts as accounts

    said = accounts.result_line(connexion, resultat) if outil == "agenda" else None
    # one-time flashes from the COROS actions (Post/Redirect/Get)
    ctx = await _settings_context(
        request, user, db,
        open_row=TOOL_ROWS.get(outil or ""),
        agenda_error=said[0] if said and not said[1] else None,
        agenda_note=AGENDA_ASKED if outil == "agenda-lu" else said[0] if said and said[1] else None,
        coros_ok=request.session.pop("coros_ok", None),
        coros_error=request.session.pop("coros_error", None),
        strava_ok=request.session.pop("strava_ok", None),
        strava_error=request.session.pop("strava_error", None),
        health_ok=request.session.pop("health_ok", None),
        plan_ai_ok=request.session.pop("plan_ai_ok", None),
        # Accès API: the key made just before, shown on this page only (api_tokens.take_flash), and its messages
        api_new=api_tokens.take_flash(request.session),
        api_ok=request.session.pop("api_ok", None),
        api_error=request.session.pop("api_error", None),
        mcp_ok=request.session.pop("mcp_ok", None),
    )
    return templates.TemplateResponse(request, "settings.html", context=ctx)


# ── Accès API: personal keys (routers.api_v1), made and revoked here ──
API_TARGET = "/settings#api"


@router.post("/settings/api-tokens")
async def create_api_token(
    request: Request,
    name: str = Form(default="", max_length=200),
    health: str | None = Form(default=None),
    csrf_token: str = Form(default=""),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """« Créer la clé »: a confirmed email, a name, the health data only with the consent, MAX_ACTIVE live keys at
    most. The key goes to the next page through the session, encrypted, and is shown there once."""
    from app.services.auth import over_quota

    check_csrf(request, csrf_token)
    label, wants_health = api_tokens.clean_name(name), health == "1"
    error = None
    if not user.email or not user.email_verified:
        error = "Confirme ton adresse e-mail avant de créer une clé."
    elif not label:
        error = "Donne un nom à ta clé."
    elif wants_health and not health_consent.given(user):
        error = "Donne d’abord ton accord pour tes données de santé."
    elif await api_tokens.active_count(db, user.id) >= api_tokens.MAX_ACTIVE:
        error = f"{api_tokens.MAX_ACTIVE} clés au plus : révoque-en une pour en créer une autre."
    elif await over_quota("api_token", user=user.id):
        error = "Trop de clés créées pour l’instant. Réessaie dans une heure."
    if error:
        request.session["api_error"] = error
        return RedirectResponse(API_TARGET, status_code=303)
    row, token = await api_tokens.create(db, user.id, label, wants_health)
    await db.commit()  # before the page that shows it: get_db's own commit runs once the response is sent
    api_tokens.flash(request.session, label, token)
    logger.info("User %d created API key %d (%s)", user.id, row.id, row.scopes)
    return RedirectResponse(API_TARGET, status_code=303)


@router.post("/settings/api-tokens/{token_id}/revoke")
async def revoke_api_token(
    token_id: int,
    request: Request,
    csrf_token: str = Form(default=""),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """« Révoquer » (after the app's confirmation): refused by the API at once."""
    check_csrf(request, csrf_token)
    if await api_tokens.revoke(db, user.id, token_id):
        await db.commit()  # refused from now on, and gone from the list the redirect shows
        request.session["api_ok"] = "Clé révoquée : elle ne fonctionne plus."
        logger.info("User %d revoked API key %d", user.id, token_id)
    return RedirectResponse(API_TARGET, status_code=303)


@router.post("/settings/assistants/{grant_id}/disconnect")
async def disconnect_assistant(grant_id: int, request: Request, csrf_token: str = Form(default=""),
                               user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """« Déconnecter » an assistant: refused at its next call."""
    check_csrf(request, csrf_token)
    if await mcp_grants.disconnect(db, user.id, grant_id):
        await db.commit()
        request.session["mcp_ok"] = "Assistant déconnecté : il n’a plus accès à ton compte."
        logger.info("User %d disconnected assistant %d", user.id, grant_id)
    return RedirectResponse("/settings#assistants", status_code=303)


@router.post("/settings", response_class=HTMLResponse)
async def save_settings(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    weight_kg: str = Form(default=""),
    ftp_watts: str = Form(default=""),
    health_source: str | None = Form(default=None),
    max_heart_rate: str = Form(default=""),
):
    from app.services.health_sources import WATCH_PRIORITY

    if health_source is not None and health_source != "auto" and health_source not in WATCH_PRIORITY:
        ctx = await _settings_context(request, user, db, health_source_bad=True)
        return templates.TemplateResponse(request, "settings.html", context=ctx, status_code=422)
    weight = _to_float(weight_kg)
    if weight_kg.strip() and (weight is None or not math.isfinite(weight) or not 30 <= weight <= 200):
        ctx = await _settings_context(request, user, db, weight_bad=True)
        return templates.TemplateResponse(request, "settings.html", context=ctx, status_code=422)
    from app.services.heart_rate_zones import valid_max_hr

    max_hr_submitted = "max_heart_rate" in await request.form()
    max_hr = _to_float(max_heart_rate)
    if max_hr_submitted and max_heart_rate.strip() and not valid_max_hr(max_hr):
        ctx = await _settings_context(request, user, db, max_hr_bad=True)
        return templates.TemplateResponse(request, "settings.html", context=ctx, status_code=422)
    # sex and birth date: each only when the form sent it (a form without them leaves the saved values); read from the
    # form itself, as FastAPI turns an empty field (« Non précisé », a cleared date) into its default
    form = await request.form()
    sex = form.get("sex") if "sex" in form else None
    birth_date = form.get("birth_date") if "birth_date" in form else None
    sex = sex if isinstance(sex, str) else None
    birth_date = birth_date.strip() if isinstance(birth_date, str) else None
    if sex is not None and sex not in ("", "F", "M"):
        ctx = await _settings_context(request, user, db, sex_bad=True)
        return templates.TemplateResponse(request, "settings.html", context=ctx, status_code=422)
    from app.services.heart_rate_reference import read_birth_date, valid_birth_date

    born = read_birth_date(birth_date or "")
    if birth_date and not valid_birth_date(born, datetime.now(timezone.utc).date()):
        ctx = await _settings_context(request, user, db, birth_date_bad=True)
        return templates.TemplateResponse(request, "settings.html", context=ctx, status_code=422)
    if max_hr_submitted:
        user.max_heart_rate = int(max_hr) if max_hr is not None else None
    if sex is not None:
        user.sex = sex or None
    # an empty date with only a year known (typed before the whole date was asked) leaves that year: the form shows
    # the date missing, not a value the athlete cleared
    if birth_date is not None and (born is not None or user.birth_date is not None):
        user.birth_date, user.birth_year = born, None
    if weight != user.weight_kg:  # typed now: dated, so the most recent of it and the weigh-ins wins (athlete_weight)
        user.weight_kg = weight
        user.weight_set_at = datetime.now(timezone.utc) if weight is not None else None
    if health_source is not None:
        user.health_source = None if health_source == "auto" else health_source
    ftp_bad = False
    # Without the FTP field (cycling off) the form doesn't send it: keep the saved value.
    if cycling_enabled():
        ftp = _to_float(ftp_watts)
        ftp_bad = bool(ftp) and not (50 <= ftp <= 600)
        user.ftp_watts = ftp if ftp and 50 <= ftp <= 600 else None
    await db.flush()
    logger.info("Settings updated for user %d", user.id)

    ctx = await _settings_context(request, user, db, saved=not ftp_bad, ftp_bad=ftp_bad)
    return templates.TemplateResponse(request, "settings.html", context=ctx)


# « Synchroniser maintenant », per linked watch (Santé shows no sync status: owner, 2026-10-08). The request only
# queues the sync for the Celery worker; the state then refreshes itself while it runs (watch_sync_state.html).
_WATCHES = {"coros": (coros_service, coros_status)}
CLOSED_WATCHES = ("garmin",)  # the former Garmin link (closed 4 Dec. 2026): a page left open reloads, shows the sentence
_RUNNING = "Synchronisation en cours…"


def _coros_msg(w: dict) -> str | None:
    """While a COROS sync runs, under « Dernière synchro … » (a first sync says it on that line already)."""
    return _RUNNING if w.get("syncing") and w.get("last_sync_at") else None


@router.post("/settings/{watch}/sync", response_class=HTMLResponse)
async def watch_sync(
    watch: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Queue a sync of one linked watch now; the answer is the new content of
    its #{watch}-sync-state (partials/watch_sync_state.html): the last sync, how
    it went, and while the worker runs it, a state polling itself (GET below).
    A link that is gone or must be reconnected reloads the page (its block then
    shows how to reconnect)."""
    if watch in CLOSED_WATCHES:
        return HTMLResponse("", headers={"HX-Refresh": "true"})
    if watch not in _WATCHES:
        return HTMLResponse("", status_code=404)
    service, status_of = _WATCHES[watch]
    conn = await service.connection_for(db, user.id)
    if conn is None or conn.needs_reauth or (watch == "coros" and not coros_service.tokens_readable(conn)):
        return HTMLResponse("", headers={"HX-Refresh": "true"})
    # a press of the button: COROS reads an owed history now
    queued = await service.queue_sync(db, conn, pressed=True)
    w = await status_of(db, user.id)
    msg = (_coros_msg(w) if queued else "Une synchro est déjà en cours : réessaie dans une minute."
           if w["syncing"] else "La synchro n'a pas pu démarrer. Réessaie dans un instant.")
    return templates.TemplateResponse(request, "partials/watch_sync_state.html", context={
        "request": request, "w": w, "key": watch, "msg": msg})


@router.get("/settings/{watch}/sync", response_class=HTMLResponse)
async def watch_sync_state(watch: str, request: Request, user: User = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)):
    """The state a queued sync's block polls (every 3 s) until the worker is done."""
    if watch in CLOSED_WATCHES:
        return HTMLResponse("", headers={"HX-Refresh": "true"})
    if watch not in _WATCHES:
        return HTMLResponse("", status_code=404)
    status = await _WATCHES[watch][1](db, user.id)
    if not status["connected"] or status["needs_reauth"]:
        return HTMLResponse("", headers={"HX-Refresh": "true"})
    return templates.TemplateResponse(request, "partials/watch_sync_state.html", context={
        "request": request, "w": status, "key": watch, "msg": _coros_msg(status)})


def _to_float(raw: str) -> float | None:
    raw = (raw or "").strip().replace(",", ".")
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None



@router.post("/settings/strava/disconnect")
async def strava_disconnect(
    request: Request,
    next: str = Form(""),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if user.has_strava_linked:
        await strava_disconnect_link(db, user)
    request.session["strava_ok"] = "Strava déconnecté. Les activités déjà reçues restent."
    return RedirectResponse(url="/connections/strava" if next == "devices" else "/settings#strava", status_code=303)


REVOKE_TIMEOUT_S = 8  # per provider: a deletion never waits long on one that does not answer


async def _revoke_links(db: AsyncSession, user: User, strava: bool = True) -> None:
    """Before an account's rows go, best effort and time-bounded: PaceForge's
    access revoked at Strava (deauthorize, and the athlete's own app's webhook
    deleted) and at COROS, the Garmin link forgotten (Garmin has no
    revocation), the official links let go at their provider (app.connectors). A provider that fails or does not answer in time never stops
    the deletion: the session is then rolled back to a clean state (nothing is
    deleted yet), the explicit deletions follow. `strava=False`: the health
    sources only (the consent to health data withdrawn: the official Wahoo and Polar links, activities only, stay
    as Strava does)."""
    user_id = user.id
    steps = []
    if strava and (user.has_strava_linked or user.strava_webhook_subscription_id):
        steps.append(("Strava", lambda: strava_disconnect_link(db, user)))
    coros_conn = await coros_service.connection_for(db, user_id)
    if coros_conn is not None:
        steps.append(("COROS", lambda: coros_service.disconnect(db, coros_conn)))
    garmin_conn = await garmin_service.connection_for(db, user_id)
    if garmin_conn is not None:
        steps.append(("Garmin", lambda: garmin_service.disconnect(db, garmin_conn)))
    # the official links (app.connectors): COROS deauthorized, Garmin's registration deleted (its program requires it)
    links = select(OfficialConnection).where(OfficialConnection.user_id == user_id)
    if not strava:
        links = links.where(OfficialConnection.provider.in_(HEALTH_PROVIDERS))
    for link in (await db.execute(links)).scalars():
        steps.append((f"{link.provider} (official)", partial(official.disconnect, db, link)))
    if strava:  # the account deleted: a connected Google Agenda's access withdrawn at Google (Coaching › « Mon agenda »)
        from app.models.coaching import CoachingCalendar
        from app.services import coaching_accounts

        for cal in (await db.execute(select(CoachingCalendar).where(
                CoachingCalendar.user_id == user_id,
                CoachingCalendar.provider.in_(coaching_accounts.PROVIDERS)))).scalars():
            steps.append((f"{cal.provider} calendar", partial(coaching_accounts.let_go, cal)))
    clean = True
    for name, step in steps:
        try:
            await asyncio.wait_for(step(), REVOKE_TIMEOUT_S)
        except Exception:  # a timeout included
            clean = False
            logger.warning("Account deletion of user %d: %s link not revoked", user_id, name, exc_info=True)
    if not clean:
        await db.rollback()


@router.post("/settings/health-consent/withdraw")
async def withdraw_health_consent(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """« Retirer mon consentement » (GDPR art. 7.3), and « Refuser et effacer » for an account that holds health data
    without having consented (Santé's card, Réglages): COROS and Garmin disconnected as account deletion does it,
    the phones unpaired, the health data erased and the consent cleared. Activities, plans, Strava and the official
    Wahoo and Polar links (activities only) stay. Both
    pages confirm first (partials/_erase_confirm.html)."""
    from app.models.coros import CorosConnection
    from app.models.garmin import GarminConnection

    user_id, had_consented = user.id, health_consent.given(user)
    await _revoke_links(db, user, strava=False)
    # a link a provider did not let go of in time (rolled back) is forgotten all the same
    for model in (CorosConnection, GarminConnection):
        await db.execute(delete(model).where(model.user_id == user_id))
    await db.execute(delete(OfficialConnection).where(OfficialConnection.user_id == user_id,
                                                      OfficialConnection.provider.in_(HEALTH_PROVIDERS)))
    await health_consent.erase_health_data(db, user_id)
    from app.services import coros_data  # COROS let go: its activities go too (the COROS contract, art. 9.5)

    await coros_data.erase(db, user_id)
    await db.commit()
    request.session["health_ok"] = "Consentement retiré\u00a0: tes sources sont déconnectées et tes données de santé effacées."
    if not had_consented:  # « Refuser et effacer »: nothing to withdraw
        request.session["health_ok"] = "Données de santé effacées. Tes sources sont déconnectées."
    logger.warning("User %d %s the health data consent: health data erased", user_id,
                   "withdrew" if had_consented else "refused")
    return RedirectResponse(url="/settings#donnees", status_code=303)


@router.post("/settings/plan-ai")
async def plan_ai_switch(
    request: Request,
    value: str = Form(default=""),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """« Ajustement par une IA »: the athlete's explicit consent, off by default (GDPR art. 9.2.a).
    On: recorded with its date; off: withdrawn at once, in one tap. 404 while the feature is off or not offered."""
    from app import features
    from app.services import coaching as co
    from app.services import plan_ai

    if not features.plan_ai_for(user):
        return HTMLResponse("", status_code=404)
    try:
        await plan_ai.set_consent(db, user, value == "on")
        request.session["plan_ai_ok"] = ("Ajustement par une IA activé." if value == "on" else
                                         "Ajustement par une IA désactivé : plus rien n’est envoyé.")
    except co.Invalid as e:
        request.session["plan_ai_ok"] = str(e)
    await db.commit()
    logger.info("User %d turned the plan's AI adjustment %s", user.id, "on" if user.plan_ai_consent_at else "off")
    return RedirectResponse(url="/settings#plan-ia", status_code=303)


@router.get("/settings/export")
async def export_data(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """« Télécharger mes données »: the account's data as a ZIP of JSON files, streamed (services.data_export). Three
    an hour at most per account: each one reads every row again."""
    from app.services import data_export
    from app.services.auth import RETRY_AFTER, over_quota

    if await over_quota("data_export", user=user.id):
        return PlainTextResponse("Trop de téléchargements pour l’instant. Réessaie dans une heure.", status_code=429,
                                 headers={"Retry-After": RETRY_AFTER})
    logger.info("User %d downloads their data", user.id)
    return StreamingResponse(data_export.export_zip(db, user), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{data_export.filename()}"',
        "Cache-Control": "private, no-store",
    })


async def _delete_legacy_rows(db: AsyncSession, user_id: int) -> None:
    """The account's rows in the tables of the features switched off (services/legacy_tables), in each that exists:
    no model maps them, some have no key to users."""
    from app.services import legacy_tables

    for table in await legacy_tables.present(db):  # a name from its constant, never from the request
        await db.execute(text(f"DELETE FROM {table} WHERE {legacy_tables.of_account(table)}"), {"uid": user_id})


@router.post("/settings/delete-account")
async def delete_account(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    confirmation: str = Form(...),
):
    """Delete user account and all associated data."""
    if confirmation.strip().upper() != "SUPPRIMER":
        ctx = await _settings_context(
            request, user, db, delete_error="Tape SUPPRIMER pour confirmer."
        )
        return templates.TemplateResponse(request, "settings.html", context=ctx)

    user_id = user.id
    logger.warning("User %d requested account deletion", user_id)
    await _revoke_links(db, user)

    # Every row of the athlete goes with the user: each mapped table hangs on users.id by a foreign key ON DELETE
    # CASCADE (checkpoints through routes; migration h8e9f0a1b2c3 gave the last ones theirs), the legacy tables'
    # rows are deleted by name first; tests/test_account_deletion checks that none is missing.
    await _delete_legacy_rows(db, user_id)
    # Événements: an event hangs on its members, not on one account — the ones left with nobody go, the others
    # keep an organiser (services/events.leave_all)
    from app.services import events

    await events.leave_all(db, user_id)
    await db.execute(delete(User).where(User.id == user_id))
    # committed before the redirect: get_db's own commit runs only once the response is sent, so a failed commit
    # would follow a « Ton compte a été supprimé. » already shown, and the next request could still find the account
    await db.commit()

    request.session.clear()
    logger.warning("Account %d deleted successfully", user_id)

    return RedirectResponse(url="/?account_deleted=1", status_code=302)
