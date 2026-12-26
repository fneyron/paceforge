"""Coaching › Événements (docs/evenements.md): group runs, training camps and races done together.

Under /coaching so that the app's Coaching tab stays lit on these pages (mobile/src/navigation.ts reads the path).
Every page is a member's: anyone else gets a 404, whatever the event's number. The invitation link is the one way
in for someone who is not on the list yet; signed out, its page says only that there is an invitation and asks to
sign in (the token waits in a cookie of this path through the sign-in, auth.AFTER_LOGIN « evenement »).
"""
import logging
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app import features
from app.config import settings
from app.csrf import check_csrf, csrf
from app.dependencies import get_current_user, get_db, get_optional_user
from app.models.event import Event, EventMember
from app.models.route import Route
from app.models.user import User
from app.services import events as ev
from app.services import notifications
from app.services.timezones import athlete_zone

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/coaching/evenements", tags=["evenements"])
templates = Jinja2Templates(directory="app/templates")

BASE = "/coaching/evenements"
INVITE_COOKIE = "pf_event_invite"
INVITE_COOKIE_AGE = 24 * 60 * 60
NO_STORE = {"Cache-Control": "no-store"}


async def events_user(user: User = Depends(get_current_user)) -> User:
    """Événements live inside Coaching: the accounts that have Coaching (every account by default)."""
    if not features.coaching_for(user):
        raise HTTPException(status_code=404)
    return user


def _now() -> datetime:
    return datetime.now(UTC)


def _today(user: User):
    return _now().astimezone(athlete_zone(user)).date()


async def _form(request: Request):
    form = await request.form(max_fields=140, max_files=0, max_part_size=4096)
    check_csrf(request, str(form.get("csrf_token", "")))
    return form


async def _member_event(db: AsyncSession, event_id: int, user: User) -> tuple[Event, EventMember]:
    event = await db.get(Event, event_id)
    member = await ev.member_of(db, event_id, user.id) if event is not None else None
    if event is None or member is None:
        raise HTTPException(status_code=404)
    return event, member


async def _organiser_event(db: AsyncSession, event_id: int, user: User) -> tuple[Event, EventMember]:
    event, member = await _member_event(db, event_id, user)
    if member.role != ev.ORGANISER:
        raise HTTPException(status_code=404)
    return event, member


def _link(event: Event) -> str | None:
    if not event.invite_token:
        return None
    return f"{settings.BASE_URL.rstrip('/')}{BASE}/invitation/{event.invite_token}"


def _ctx(request: Request, user: User, **more) -> dict:
    return {"user": user, "csrf": csrf(request), "kinds": ev.KINDS, "answers": ev.ANSWERS, "base": BASE, **more}


# ── the list ────────────────────────────────────────────────────────────────

@router.get("", response_class=HTMLResponse)
async def index(request: Request, user: User = Depends(events_user), db: AsyncSession = Depends(get_db)):
    today = _today(user)
    return templates.TemplateResponse(request, "events.html", context=_ctx(
        request, user, lists=await ev.lists(db, user, today), today=today), headers=NO_STORE)


# ── make, edit ──────────────────────────────────────────────────────────────

async def _form_page(request: Request, db: AsyncSession, user: User, event: Event | None = None, form=None,
                     error: str | None = None) -> Response:
    routes = await ev.routes_of(db, user.id)
    if event is not None and event.route_id and event.route_id not in routes:  # another organiser's plan
        route = await db.get(Route, event.route_id)
        if route is not None:
            routes = {route.id: route, **routes}
    return templates.TemplateResponse(request, "event_form.html", status_code=400 if error else 200,
                                      context=_ctx(request, user, event=event, values=ev.form_values(event, form),
                                                   routes=list(routes.values()), error=error,
                                                   today=_today(user)), headers=NO_STORE)


@router.get("/nouveau", response_class=HTMLResponse)
async def new(request: Request, user: User = Depends(events_user), db: AsyncSession = Depends(get_db)):
    # ?jour=: the day open in Coaching (its « + » › « Un événement »), the event's date filled in when to come
    try:
        day = date.fromisoformat(request.query_params.get("jour") or "")
    except ValueError:
        day = None
    if day is not None and day >= _today(user):
        return await _form_page(request, db, user, form={**ev.form_values(), "starts_on": day.isoformat()})
    return await _form_page(request, db, user)


@router.post("")
async def create(request: Request, user: User = Depends(events_user), db: AsyncSession = Depends(get_db)):
    from app.services.auth import over_quota

    form = await _form(request)
    if await over_quota("event_write", user=user.id):
        return await _form_page(request, db, user, form=form, error="Trop d’envois. Réessaie dans une heure.")
    try:
        values = ev.parse(form, _today(user), await ev.routes_of(db, user.id))
    except ev.Invalid as e:
        return await _form_page(request, db, user, form=form, error=str(e))
    event = await ev.create(db, user, values, _now())
    await db.commit()  # the event's page is the next request
    logger.info("Events: user %d made event %d", user.id, event.id)
    return RedirectResponse(f"{BASE}/{event.id}?nouveau=1", status_code=303)


@router.get("/{event_id:int}/modifier", response_class=HTMLResponse)
async def edit(event_id: int, request: Request, user: User = Depends(events_user), db: AsyncSession = Depends(get_db)):
    event, _ = await _organiser_event(db, event_id, user)
    return await _form_page(request, db, user, event=event)


@router.post("/{event_id:int}")
async def save(event_id: int, request: Request, user: User = Depends(events_user), db: AsyncSession = Depends(get_db)):
    event, _ = await _organiser_event(db, event_id, user)
    form = await _form(request)
    routes = await ev.routes_of(db, user.id)
    if event.route_id and event.route_id not in routes:  # kept as it is when another organiser chose it
        route = await db.get(Route, event.route_id)
        if route is not None:
            routes[route.id] = route
    try:
        values = ev.parse(form, _today(user), routes, editing=event)
    except ev.Invalid as e:
        return await _form_page(request, db, user, event=event, form=form, error=str(e))
    before = notifications.where_when(event)
    ev.update(event, values, _now())
    await notifications.event_changed(db, event, user, before, _now())
    await db.commit()
    return RedirectResponse(f"{BASE}/{event.id}", status_code=303)


# ── one event ───────────────────────────────────────────────────────────────

async def _page(request: Request, db: AsyncSession, user: User, event: Event, member: EventMember,
                error: str | None = None, note: str | None = None) -> Response:
    rows = await ev.members(db, event.id)
    groups: dict[str | None, list[dict]] = {key: [] for key in ("oui", "peutetre", None, "non")}
    for m, u in rows:
        groups.setdefault(m.answer, []).append({"m": m, "name": ev.person(u), "initials": ev.initials(u),
                                                "me": u.id == user.id})
    organiser = member.role == ev.ORGANISER
    route = await db.get(Route, event.route_id) if event.route_id else None
    today = _today(user)
    return templates.TemplateResponse(request, "event.html", status_code=400 if error else 200, context=_ctx(
        request, user, event=event, member=member, organiser=organiser, groups=groups, count=len(rows),
        when=ev.when_label(event, today), facts=ev.facts(event, route), route=route,
        route_mine=route is not None and route.user_id == user.id, past=event.last_day < today,
        full=bool(event.capacity) and len(groups["oui"]) >= (event.capacity or 0),
        link=_link(event) if organiser else None,
        share_text=ev.share_text(event),
        people=[{"id": u.id, "name": ev.person(u), "initials": ev.initials(u)}
                for u in await ev.known_people(db, user, event)] if organiser else [],
        error=error, note=note or _note(request)), headers=NO_STORE)


def _note(request: Request) -> str | None:
    """What was just done, said once at the top."""
    if request.query_params.get("nouveau"):
        return "Événement créé. Il reste à inviter."
    sent = request.query_params.get("invites", "")
    if sent.isdigit() and 0 < int(sent) <= ev.MAX_MEMBERS:
        return "Invitation envoyée." if int(sent) == 1 else f"{int(sent)} invitations envoyées."
    return None


@router.get("/{event_id:int}", response_class=HTMLResponse)
async def detail(event_id: int, request: Request, user: User = Depends(events_user),
                 db: AsyncSession = Depends(get_db)):
    event, member = await _member_event(db, event_id, user)
    return await _page(request, db, user, event, member)


@router.post("/{event_id:int}/reponse")
async def reply(event_id: int, request: Request, user: User = Depends(events_user), db: AsyncSession = Depends(get_db)):
    event, member = await _member_event(db, event_id, user)
    form = await _form(request)
    before = member.answer
    try:
        await ev.answer(db, event, member, str(form.get("answer", "")), _now())
    except ev.Invalid as e:
        return await _page(request, db, user, event, member, error=str(e))
    if member.answer != before:
        await notifications.event_answered(db, event, user, member.answer, _now())
    await db.commit()
    return RedirectResponse(f"{BASE}/{event.id}#reponse", status_code=303)


@router.post("/{event_id:int}/inviter")
async def invite(event_id: int, request: Request, user: User = Depends(events_user),
                 db: AsyncSession = Depends(get_db)):
    from app.services.auth import over_quota

    event, member = await _organiser_event(db, event_id, user)
    form = await _form(request)
    chosen = [int(raw) for raw in map(str, form.getlist("user_id")) if raw.isdigit() and len(raw) < 10]
    if await over_quota("event_write", user=user.id):
        return await _page(request, db, user, event, member, error="Trop d’envois. Réessaie dans une heure.")
    try:
        if event.cancelled_at is not None:
            raise ev.Invalid("Cet événement est annulé.")
        invited = await ev.invite(db, event, user, chosen, _now())
    except ev.Invalid as e:
        return await _page(request, db, user, event, member, error=str(e))
    for person in invited:
        await notifications.event_invited(db, event, user, person, _now())
    await db.commit()
    logger.info("Events: user %d invited %d people to event %d", user.id, len(invited), event.id)
    return RedirectResponse(f"{BASE}/{event.id}?invites={len(invited)}", status_code=303)


async def _target(db: AsyncSession, event: Event, member_id: int) -> EventMember:
    target = await db.get(EventMember, member_id)
    if target is None or target.event_id != event.id:
        raise HTTPException(status_code=404)
    return target


@router.post("/{event_id:int}/membres/{member_id:int}/role")
async def role(event_id: int, member_id: int, request: Request, user: User = Depends(events_user),
               db: AsyncSession = Depends(get_db)):
    event, member = await _organiser_event(db, event_id, user)
    form = await _form(request)
    target = await _target(db, event, member_id)
    try:
        await ev.set_role(db, event, target, str(form.get("role", "")))
    except ev.Invalid as e:
        return await _page(request, db, user, event, member, error=str(e))
    await db.commit()
    if target.id == member.id and target.role != ev.ORGANISER:
        return RedirectResponse(f"{BASE}/{event.id}", status_code=303)
    return RedirectResponse(f"{BASE}/{event.id}#membres", status_code=303)


@router.post("/{event_id:int}/membres/{member_id:int}/retirer")
async def take_off(event_id: int, member_id: int, request: Request, user: User = Depends(events_user),
                   db: AsyncSession = Depends(get_db)):
    event, member = await _organiser_event(db, event_id, user)
    await _form(request)
    target = await _target(db, event, member_id)
    target_user = target.user_id
    try:
        gone = await ev.remove(db, event, target)
    except ev.Invalid as e:
        return await _page(request, db, user, event, member, error=str(e))
    await notifications.event_left(db, event_id, target_user)
    await db.commit()
    return RedirectResponse(BASE if gone or target.id == member.id else f"{BASE}/{event.id}#membres", status_code=303)


@router.post("/{event_id:int}/quitter")
async def leave(event_id: int, request: Request, user: User = Depends(events_user), db: AsyncSession = Depends(get_db)):
    event, member = await _member_event(db, event_id, user)
    await _form(request)
    try:
        await ev.remove(db, event, member)
    except ev.Invalid as e:
        return await _page(request, db, user, event, member, error=str(e))
    await notifications.event_left(db, event_id, user.id)
    await db.commit()
    return RedirectResponse(BASE, status_code=303)


@router.post("/{event_id:int}/annuler")
async def cancel(event_id: int, request: Request, user: User = Depends(events_user),
                 db: AsyncSession = Depends(get_db)):
    """« Annuler l’événement », or « Rétablir » it: the members keep seeing it, marked."""
    event, _ = await _organiser_event(db, event_id, user)
    await _form(request)
    event.cancelled_at = None if event.cancelled_at else _now()
    await (notifications.event_cancelled if event.cancelled_at else notifications.event_restored)(
        db, event, user, _now())
    await db.commit()
    return RedirectResponse(f"{BASE}/{event.id}", status_code=303)


@router.post("/{event_id:int}/supprimer")
async def erase(event_id: int, request: Request, user: User = Depends(events_user), db: AsyncSession = Depends(get_db)):
    event, _ = await _organiser_event(db, event_id, user)
    await _form(request)
    if event.cancelled_at is None:
        await notifications.event_cancelled(db, event, user, _now(), erased=True)
    else:
        await notifications.event_erased(db, event_id)
    await ev.erase(db, event)
    await db.commit()
    logger.info("Events: user %d deleted event %d", user.id, event_id)
    return RedirectResponse(BASE, status_code=303)


@router.post("/{event_id:int}/lien")
async def new_link(event_id: int, request: Request, user: User = Depends(events_user),
                   db: AsyncSession = Depends(get_db)):
    """« Nouveau lien »: the old one stops working (shared too widely)."""
    event, _ = await _organiser_event(db, event_id, user)
    await _form(request)
    ev.new_token(event)
    await db.commit()
    return RedirectResponse(f"{BASE}/{event.id}#inviter", status_code=303)


# ── the invitation link ─────────────────────────────────────────────────────

@router.get("/invitation", response_class=HTMLResponse)
async def invitation_back(request: Request, user: User = Depends(events_user)):
    """Where a sign-in made from an invitation lands (auth.AFTER_LOGIN « evenement »): the link kept in the cookie."""
    token = request.cookies.get(INVITE_COOKIE) or ""
    response = RedirectResponse(f"{BASE}/invitation/{token}" if token.replace("-", "").replace("_", "").isalnum()
                                else BASE, status_code=303)
    response.delete_cookie(INVITE_COOKIE, path=BASE)
    return response


@router.get("/invitation/{token}", response_class=HTMLResponse)
async def invitation(token: str, request: Request, user: User | None = Depends(get_optional_user),
                     db: AsyncSession = Depends(get_db)):
    from app.services.auth import client_ip, over_quota

    if await over_quota("event_link", ip=client_ip(request)):
        raise HTTPException(status_code=429)
    event = await ev.by_token(db, token)
    if event is None:
        # a friend's link opened by the app (« Ouvrir dans l’app »: the installed apps read paceforge://evenement/… and
        # nothing else, mobile/src/navigation.ts): the same page as from a browser
        from app.services import friends

        if await friends.by_token(db, token) is not None:
            return RedirectResponse(f"/coaching/amis/invitation/{token}", status_code=303)
    if event is None or (user is not None and not features.coaching_for(user)):
        return templates.TemplateResponse(request, "event_invitation.html", status_code=404, context={
            "user": user, "event": None, "base": BASE}, headers=NO_STORE)
    if user is None:
        response = templates.TemplateResponse(request, "event_invitation.html", context={
            "user": None, "event": event, "base": BASE, "kinds": ev.KINDS, "token": token,
            "when": ev.when_label(event)}, headers=NO_STORE)
        response.set_cookie(INVITE_COOKIE, token, max_age=INVITE_COOKIE_AGE, path=BASE, secure=not settings.DEBUG,
                            httponly=True, samesite="lax")
        return response
    member = await ev.member_of(db, event.id, user.id)
    if member is not None:
        return RedirectResponse(f"{BASE}/{event.id}", status_code=303)
    organiser = next((ev.person(u) for m, u in await ev.members(db, event.id) if m.role == ev.ORGANISER), None)
    return templates.TemplateResponse(request, "event_invitation.html", context=_ctx(
        request, user, event=event, token=token, when=ev.when_label(event, _today(user)), organiser=organiser,
        count=await ev.coming(db, event.id)), headers=NO_STORE)


@router.post("/invitation/{token}")
async def accept(token: str, request: Request, answer: str = Form(default=""), csrf_token: str = Form(default=""),
                 user: User = Depends(events_user), db: AsyncSession = Depends(get_db)):
    check_csrf(request, csrf_token)
    event = await ev.by_token(db, token)
    if event is None:
        raise HTTPException(status_code=404)
    try:
        async with db.begin_nested():  # refused (« Complet »): not on the list either, and the page still reads the event
            member = await ev.join(db, event, user, _now())
            if answer in ev.ANSWERS and event.cancelled_at is None:
                await ev.answer(db, event, member, answer, _now())
                await notifications.event_answered(db, event, user, answer, _now())
    except ev.Invalid as e:
        return templates.TemplateResponse(request, "event_invitation.html", status_code=400, context=_ctx(
            request, user, event=event, token=token, when=ev.when_label(event, _today(user)), error=str(e),
            count=await ev.coming(db, event.id)), headers=NO_STORE)
    await db.commit()
    logger.info("Events: user %d joined event %d by its link", user.id, event.id)
    return RedirectResponse(f"{BASE}/{event.id}", status_code=303)
