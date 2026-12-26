"""Coaching › Classement entre amis (docs/classement.md): the week's ranking, whom to invite, the invitation link.

Under /coaching so that the app's Coaching tab stays lit on these pages (mobile/src/navigation.ts reads the path).
A person sees only themselves and the people who agreed with them. The link is a person's own: signed out, its page
says only who invites and asks to sign in (the token waits in a cookie of this path through the sign-in,
auth.AFTER_LOGIN « ami »).
"""
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app import features
from app.config import settings
from app.csrf import check_csrf, csrf
from app.dependencies import get_current_user, get_db, get_optional_user
from app.models.user import User
from app.services import events as ev
from app.services import friends as fr
from app.services import notifications

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/coaching/amis", tags=["amis"])
templates = Jinja2Templates(directory="app/templates")

BASE = "/coaching/amis"
INVITE_COOKIE = "pf_friend_invite"
INVITE_COOKIE_AGE = 24 * 60 * 60
NO_STORE = {"Cache-Control": "no-store"}
TOO_MANY = "Trop d’envois. Réessaie dans une heure."


async def friends_user(user: User = Depends(get_current_user)) -> User:
    """The ranking lives inside Coaching: the accounts that have Coaching (every account by default)."""
    if not features.coaching_for(user):
        raise HTTPException(status_code=404)
    return user


def _now() -> datetime:
    return datetime.now(UTC)


async def _today(db: AsyncSession, user: User):
    """The person's day, as Coaching reads it."""
    from app.services import coaching as co

    return (await co.clock(db, user)).today


async def _form(request: Request):
    form = await request.form(max_fields=140, max_files=0, max_part_size=4096)
    check_csrf(request, str(form.get("csrf_token", "")))
    return form


def _face(user: User) -> dict:
    return {"id": user.id, "name": ev.person(user), "initials": ev.initials(user)}


def _note(request: Request) -> str | None:
    """What was just done, said once at the top."""
    sent = request.query_params.get("invites", "")
    if sent.isdigit() and 0 < int(sent) <= fr.MAX_FRIENDS:
        return "Invitation envoyée." if int(sent) == 1 else f"{int(sent)} invitations envoyées."
    if request.query_params.get("bravo") == "1":
        return "Encouragement envoyé."
    if request.query_params.get("bravo") == "0":
        return "Déjà encouragé aujourd’hui."
    if request.query_params.get("bienvenue"):
        return "C’est parti : vous comparez vos semaines."
    return None


async def _page(request: Request, db: AsyncSession, user: User, error: str | None = None) -> Response:
    today = await _today(db, user)
    lines = await fr.board(db, user, today)
    token = await fr.link_of(db, user, _now())
    return templates.TemplateResponse(request, "friends.html", status_code=400 if error else 200, context={
        "user": user, "csrf": csrf(request), "base": BASE, "lines": lines, "alone": len(lines) < 2,
        "me": next(ln for ln in lines if ln.me), "week": fr.week_label(today), "today": today,
        "asked": [{"row": f.id, **_face(u)} for f, u in await fr.asked(db, user.id)],
        "waiting": [_face(u) for _, u in await fr.waiting(db, user.id)],
        "people": [_face(u) for u in await fr.known_people(db, user)],
        "link": f"{settings.BASE_URL.rstrip('/')}{BASE}/invitation/{token}", "share_text": fr.share_text(user),
        "place": fr.place_label, "error": error, "note": _note(request)}, headers=NO_STORE)


@router.get("", response_class=HTMLResponse)
async def index(request: Request, user: User = Depends(friends_user), db: AsyncSession = Depends(get_db)):
    return await _page(request, db, user)


@router.post("/inviter")
async def invite(request: Request, user: User = Depends(friends_user), db: AsyncSession = Depends(get_db)):
    from app.services.auth import over_quota

    form = await _form(request)
    chosen = [int(raw) for raw in map(str, form.getlist("user_id")) if raw.isdigit() and len(raw) < 10]
    if await over_quota("friend_write", user=user.id):
        return await _page(request, db, user, error=TOO_MANY)
    try:
        invited = await fr.invite(db, user, chosen, _now())
    except fr.Invalid as e:
        return await _page(request, db, user, error=str(e))
    for person in invited:
        await notifications.friend_invited(db, user, person, _now())
    await db.commit()
    logger.info("Friends: user %d invited %d people", user.id, len(invited))
    return RedirectResponse(f"{BASE}?invites={len(invited)}", status_code=303)


@router.post("/demandes/{row_id:int}/accepter")
async def accept(row_id: int, request: Request, user: User = Depends(friends_user),
                 db: AsyncSession = Depends(get_db)):
    await _form(request)
    try:
        other = await fr.accept(db, user, row_id, _now())
    except fr.Invalid as e:
        return await _page(request, db, user, error=str(e))
    await notifications.friend_accepted(db, user, other, _now())
    await db.commit()
    return RedirectResponse(f"{BASE}?bienvenue=1", status_code=303)


@router.post("/{other_id:int}/retirer")
async def take_off(other_id: int, request: Request, user: User = Depends(friends_user),
                   db: AsyncSession = Depends(get_db)):
    """« Non merci » to an invitation, an invitation taken back, or « Retirer » a friend: the pair goes for both."""
    await _form(request)
    await fr.remove(db, user, other_id)
    await db.commit()
    return RedirectResponse(BASE, status_code=303)


@router.post("/{other_id:int}/bravo")
async def cheer(other_id: int, request: Request, user: User = Depends(friends_user),
                db: AsyncSession = Depends(get_db)):
    from app.services.auth import over_quota

    await _form(request)
    row = await fr.pair(db, user.id, other_id)
    friend = await db.get(User, other_id) if row is not None and row.accepted_at is not None else None
    if friend is None:
        raise HTTPException(status_code=404)
    if await over_quota("friend_write", user=user.id):
        return await _page(request, db, user, error=TOO_MANY)
    told = await notifications.friend_cheered(db, user, friend, _now())
    await db.commit()
    return RedirectResponse(f"{BASE}?bravo={1 if told else 0}", status_code=303)


@router.post("/lien")
async def new_link(request: Request, user: User = Depends(friends_user), db: AsyncSession = Depends(get_db)):
    """« Changer le lien »: the old one stops working (shared too widely)."""
    await _form(request)
    await fr.link_of(db, user, _now(), renew=True)
    await db.commit()
    return RedirectResponse(f"{BASE}#inviter", status_code=303)


@router.post("/quitter")
async def leave(request: Request, user: User = Depends(friends_user), db: AsyncSession = Depends(get_db)):
    """« Quitter le classement »: nobody sees this person's week any more, and they see nobody's."""
    await _form(request)
    await fr.leave(db, user.id)
    await db.commit()
    logger.info("Friends: user %d left the ranking", user.id)
    return RedirectResponse("/coaching", status_code=303)


# ── the invitation link ─────────────────────────────────────────────────────

@router.get("/invitation", response_class=HTMLResponse)
async def invitation_back(request: Request, user: User = Depends(friends_user)):
    """Where a sign-in made from an invitation lands (auth.AFTER_LOGIN « ami »): the link kept in the cookie."""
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
    owner = await fr.by_token(db, token)
    if owner is None or (user is not None and not features.coaching_for(user)):
        return templates.TemplateResponse(request, "friend_invitation.html", status_code=404, context={
            "user": user, "owner": None, "base": BASE}, headers=NO_STORE)
    if user is None:
        response = templates.TemplateResponse(request, "friend_invitation.html", context={
            "user": None, "owner": ev.person(owner), "base": BASE, "token": token}, headers=NO_STORE)
        response.set_cookie(INVITE_COOKIE, token, max_age=INVITE_COOKIE_AGE, path=BASE, secure=not settings.DEBUG,
                            httponly=True, samesite="lax")
        return response
    row = await fr.pair(db, owner.id, user.id)
    if owner.id == user.id or (row is not None and row.accepted_at is not None):
        return RedirectResponse(BASE, status_code=303)
    return templates.TemplateResponse(request, "friend_invitation.html", context={
        "user": user, "csrf": csrf(request), "owner": ev.person(owner), "base": BASE, "token": token},
        headers=NO_STORE)


@router.post("/invitation/{token}")
async def join(token: str, request: Request, csrf_token: str = Form(default=""), user: User = Depends(friends_user),
               db: AsyncSession = Depends(get_db)):
    check_csrf(request, csrf_token)
    owner = await fr.by_token(db, token)
    if owner is None:
        raise HTTPException(status_code=404)
    try:
        await fr.join(db, owner, user, _now())
    except fr.Invalid as e:
        return templates.TemplateResponse(request, "friend_invitation.html", status_code=400, context={
            "user": user, "csrf": csrf(request), "owner": ev.person(owner), "base": BASE, "token": token,
            "error": str(e)}, headers=NO_STORE)
    await notifications.friend_accepted(db, user, owner, _now())
    await db.commit()
    logger.info("Friends: user %d joined user %d by their link", user.id, owner.id)
    return RedirectResponse(f"{BASE}?bienvenue=1", status_code=303)
