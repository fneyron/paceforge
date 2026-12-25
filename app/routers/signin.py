"""Signing in without a password: passkeys (services/passkeys), on the site and in the phone app through the system's
sign-in sheet (services/app_signin). docs/connexion-sans-mot-de-passe.md."""
import logging
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.csrf import check_csrf
from app.dependencies import get_current_user, get_db, sign_in
from app.models.passkey import Passkey
from app.models.user import User
from app.routers.auth import _AFTER_LOGIN_KEY, AFTER_LOGIN, HOME, _next, _remember_browser, _same_site
from app.routers.mobile import _redeem, _ticket, page
from app.services import app_signin, passkeys
from app.services.auth import TOO_MANY, client_ip, over_quota
from app.services.email import send_passkey_added_email

logger = logging.getLogger(__name__)
router = APIRouter(tags=["signin"])
NO_STORE = {"Cache-Control": "no-store"}
TICKET = "passkey"  # the one-time ticket that signs the sheet in to add a passkey (routers.mobile)
FAILED = "La connexion n’a pas abouti. Réessaie, ou utilise ton mot de passe."
UNKNOWN = "Cette clé d’accès n’est plus liée à un compte. Utilise ton mot de passe."


class Answer(BaseModel):
    state: str = Field(max_length=1024)
    credential: dict[str, Any]
    next: str = Field(default="", max_length=40)
    app: str = Field(default="", max_length=512)  # the link the phone app opened the sheet with


def _no(message: str, status: int = 400, **more) -> JSONResponse:
    return JSONResponse({"error": message, **more}, status_code=status, headers=NO_STORE)


def _enter(request: Request, user: User, next_: str) -> str:
    """This browser's session for `user`; where it goes."""
    request.session.clear()
    if user.email and not user.email_verified:
        request.session["pending_user_id"] = user.id
        if next_:
            request.session[_AFTER_LOGIN_KEY] = next_
        return "/auth/check-email"
    sign_in(request, user)
    return AFTER_LOGIN[next_] if next_ else HOME


@router.post("/auth/passkey/options", dependencies=[Depends(_same_site)])
async def passkey_options(request: Request):
    if await over_quota("passkey", ip=client_ip(request)):
        return _no(TOO_MANY, 429)
    return JSONResponse(passkeys.request(), headers=NO_STORE)


@router.post("/auth/passkey/login", dependencies=[Depends(_same_site)])
async def passkey_login(request: Request, answer: Answer, db: AsyncSession = Depends(get_db)):
    if await over_quota("passkey", ip=client_ip(request)):
        return _no(TOO_MANY, 429)
    digest = app_signin.asked(answer.app) if answer.app else None
    if answer.app and digest is None:
        return JSONResponse({"next": app_signin.back("expire")}, headers=NO_STORE)
    try:
        user = await passkeys.user_of(db, answer.state, answer.credential)
    except passkeys.Refused as e:
        return _no(UNKNOWN if e.unknown else FAILED, unknown=e.unknown)
    await db.commit()  # before the answer: the next request follows at once
    if digest:  # the sheet: nobody is signed in here, the app's page is (app_finish)
        return JSONResponse({"next": app_signin.code(user, digest)}, headers=NO_STORE)
    next_ = _next(answer.next) or _next(request.session.get(_AFTER_LOGIN_KEY))
    logger.info("User %d signed in with a passkey", user.id)
    return _remember_browser(request, JSONResponse({"next": _enter(request, user, next_)}, headers=NO_STORE), user)


# ── Réglages ─────────────────────────────────────────────────────────────────────────────────────────────────────

@router.post("/settings/passkeys/options")
async def add_options(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if await over_quota("passkey_add", user=user.id):
        return _no(TOO_MANY, 429)
    return JSONResponse(await passkeys.creation(db, user), headers=NO_STORE)


@router.post("/settings/passkeys")
async def add(request: Request, answer: Answer, tasks: BackgroundTasks, user: User = Depends(get_current_user),
              db: AsyncSession = Depends(get_db)):
    try:
        passkey = await passkeys.add(db, user, answer.state, answer.credential, request.headers.get("user-agent"))
    except passkeys.Refused:
        return _no("L’activation n’a pas abouti. Réessaie.")
    await db.commit()
    logger.info("User %d added a passkey", user.id)
    if user.email:
        tasks.add_task(send_passkey_added_email, user.email, passkey.name)
    return JSONResponse({"ok": True}, headers=NO_STORE)


@router.post("/settings/passkeys/app")
async def add_in_app(user: User = Depends(get_current_user)):
    """The link the app opens its sheet with, to add a passkey."""
    link = f"{settings.BASE_URL.rstrip('/')}/mobile/signin/ajouter#{_ticket(user, TICKET)}"
    return JSONResponse({"link": link}, headers=NO_STORE)


@router.post("/settings/passkeys/{passkey_id}/delete")
async def remove(passkey_id: int, request: Request, csrf_token: str = Form(default=""),
                 user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    check_csrf(request, csrf_token)
    await db.execute(delete(Passkey).where(Passkey.id == passkey_id, Passkey.user_id == user.id))
    await db.commit()
    return RedirectResponse("/settings#passkeys", status_code=303)


# ── the phone app: the system's sign-in sheet ────────────────────────────────────────────────────────────────────

Method = Literal["passkey"]


@router.post("/auth/app/begin/{method}", dependencies=[Depends(_same_site)])
async def app_begin(method: Method, request: Request):
    return JSONResponse({"link": app_signin.begin(request.session, method)}, headers=NO_STORE)


@router.get("/auth/app/finish")
async def app_finish(request: Request, code: str = "", db: AsyncSession = Depends(get_db)):
    next_ = _next(request.session.get(_AFTER_LOGIN_KEY))
    user = await app_signin.finish(db, request.session, code)
    if user is None:
        return RedirectResponse("/auth/login", status_code=303)
    logger.info("User %d signed in to the app without a password", user.id)
    return _remember_browser(request, RedirectResponse(_enter(request, user, next_), status_code=303), user)


@router.get("/mobile/signin/passkey")
async def sheet_passkey(request: Request):
    return page(request, mode="signin", expired=app_signin.back("expire"), cancel=app_signin.back("annule"))


@router.get("/mobile/signin/ajouter")
async def sheet_add(request: Request):
    """Posts the ticket of its fragment, as the connections' sheet."""
    return page(request, mode="oauth", name="PaceForge", expired=app_signin.back("expire"))


@router.post("/mobile/signin/ajouter")
async def sheet_add_start(request: Request, ticket: str = Form(max_length=512), db: AsyncSession = Depends(get_db)):
    user = await _redeem(db, ticket, TICKET)
    if user is None:
        return RedirectResponse(app_signin.back("expire"), status_code=303)
    request.session.clear()
    sign_in(request, user)
    return RedirectResponse("/mobile/signin/ajouter/compte", status_code=303)


@router.get("/mobile/signin/ajouter/compte")
async def sheet_add_confirm(request: Request, user: User = Depends(get_current_user)):
    """The account is shown before its passkey is made: a link sent to someone else adds nothing unseen."""
    return page(request, mode="signin-add", user=user, done=app_signin.back("ok"), cancel=app_signin.back("annule"))
