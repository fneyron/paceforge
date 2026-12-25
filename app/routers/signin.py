"""Signing in without a password: passkeys (services/passkeys), Google and Apple (services/identities), on the site and
in the phone app through the system's sign-in sheet (services/app_signin). docs/connexion-sans-mot-de-passe.md."""
import json
import logging
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from itsdangerous import BadData, URLSafeTimedSerializer
from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.csrf import check_csrf
from app.dependencies import get_current_user, get_db, sign_in
from app.models.passkey import Passkey
from app.models.signin_identity import SigninIdentity
from app.models.user import User
from app.routers.auth import _AFTER_LOGIN_KEY, AFTER_LOGIN, HOME, _next, _remember_browser, _same_site
from app.routers.auth import templates as auth_templates
from app.routers.mobile import _redeem, _ticket, page
from app.services import app_signin, identities, passkeys
from app.services.auth import TOO_MANY, client_ip, hash_token, over_quota, verification_token
from app.services.email import send_identity_added_email, send_passkey_added_email, send_verification_email
from app.services.heart_rate_reference import AGE_MIN, age_on, read_birth_date, valid_birth_date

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

Method = Literal["passkey", "google", "apple"]


@router.post("/auth/app/begin/{method}", dependencies=[Depends(_same_site)])
async def app_begin(method: Method, request: Request):
    if method != "passkey" and method not in identities.offered():
        raise HTTPException(404)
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


@router.get("/mobile/signin/{method}")
async def sheet_identity(method: Literal["google", "apple"], request: Request):
    if method not in identities.offered():
        raise HTTPException(404)
    return page(request, mode="signin-with", name=identities.PROVIDERS[method].name, start=f"/auth/{method}/start",
                expired=app_signin.back("expire"))


# ── Google and Apple (services/identities) ───────────────────────────────────────────────────────────────────────

Identity = Literal["google", "apple"]
NOT_DONE = "La connexion avec {} n’a pas abouti. Réessaie."
OTHER_ACCOUNT = "Un compte existe déjà avec cette adresse. Connecte-toi avec ton mot de passe."


def _login_page(request: Request, error: str, **more) -> Response:
    return auth_templates.TemplateResponse(request, "auth/login.html", context={"error": error, "next": "", **more})


def _drop_cookie(response: Response) -> Response:
    response.delete_cookie(identities.COOKIE, path="/auth", secure=True, httponly=True, samesite="none")
    return response


@router.get("/auth/{provider}/start")
async def identity_start(provider: Identity, request: Request, next: str = "", ticket: str = ""):
    if provider not in identities.offered():
        raise HTTPException(404)
    digest = app_signin.asked(ticket) if ticket else ""
    if digest is None:
        return RedirectResponse(app_signin.back("expire"), status_code=303)
    where, secret = identities.begin(provider, _next(next) or _next(request.session.get(_AFTER_LOGIN_KEY)), digest)
    response = RedirectResponse(where, status_code=303)
    # « None »: the provider's page posts back from its own site, which a Lax cookie would not follow
    response.set_cookie(identities.COOKIE, secret, max_age=identities.TTL_S, path="/auth", secure=True, httponly=True,
                        samesite="none")
    return response


@router.post("/auth/{provider}/callback")
async def identity_callback(provider: Identity, request: Request, tasks: BackgroundTasks,
                            db: AsyncSession = Depends(get_db), id_token: str = Form(default="", max_length=8192),
                            state: str = Form(default="", max_length=2048), user: str = Form(default="", max_length=2048)):
    if provider not in identities.offered():
        raise HTTPException(404)
    name, asked = identities.PROVIDERS[provider].name, identities.state(provider, state)
    if asked is None or not id_token:  # « Annuler » there, or a page left open too long
        if asked and asked["a"]:
            return _drop_cookie(RedirectResponse(app_signin.back("annule"), status_code=303))
        return _drop_cookie(_login_page(request, NOT_DONE.format(name)))
    try:
        said = json.loads(user).get("name") if user else None
    except (ValueError, AttributeError):
        said = None
    try:
        who = await identities.person(provider, id_token, request.cookies.get(identities.COOKIE),
                                      said if isinstance(said, dict) else None)
    except identities.Refused:
        return _drop_cookie(_login_page(request, NOT_DONE.format(name)))
    account = await identities.known(db, who)
    if account is None:
        account = await identities.by_email(db, who)
        if account is not None:
            if not who.sure:
                return _drop_cookie(_login_page(request, OTHER_ACCOUNT, email=who.email))
            await identities.link(db, account, who)
            tasks.add_task(send_identity_added_email, account.email or "", name)
    if account is None:
        if not who.email:
            return _drop_cookie(_login_page(request, f"{name} n’a pas donné d’adresse confirmée. Crée ton compte avec ton e-mail."))
        return _drop_cookie(_finish_page(request, _new().dumps({**asdict(who), "n": asked["n"], "a": asked["a"]}), who.firstname))
    await db.commit()
    return _drop_cookie(_entered(request, account, asked["n"], asked["a"]))


def _entered(request: Request, user: User, next_: str, digest: str) -> Response:
    if digest:  # the phone app's sheet: its page finishes. A button too: a browser may hold a redirect nobody touched
        return page(request, mode="signin-back", back=app_signin.code(user, digest))
    return _remember_browser(request, RedirectResponse(_enter(request, user, next_), status_code=303), user)


def _new() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.SECRET_KEY, salt="identity-new-account")


def _finish_page(request: Request, person: str, firstname: str, error: str = "", birth_date: str = "") -> Response:
    """A first visit: the birth date, which neither gives, and the terms. No password, no address to type."""
    return auth_templates.TemplateResponse(request, "auth/finish.html", headers=NO_STORE, context={
        "person": person, "firstname": firstname, "error": error, "birth_date": birth_date})


@router.post("/auth/finaliser", dependencies=[Depends(_same_site)])
async def identity_finish(request: Request, db: AsyncSession = Depends(get_db), person: str = Form(max_length=4096),
                          firstname: str = Form(default="", max_length=100), birth_date: str = Form(default="")):
    try:
        data = _new().loads(person, max_age=30 * 60)
    except BadData:
        return _login_page(request, "Trop de temps a passé. Réessaie.")
    today, born = datetime.now(UTC).date(), read_birth_date(birth_date)
    if not valid_birth_date(born, today):
        young = born is not None and born <= today and age_on(born, today) < AGE_MIN
        return _finish_page(request, person, firstname, birth_date=birth_date, error=(
            f"Il faut avoir au moins {AGE_MIN} ans pour créer un compte." if young else "Vérifie ta date de naissance."))
    next_, digest = data.pop("n"), data.pop("a")
    who = identities.Person(**data)
    user = await identities.known(db, who)
    if user is None:
        user = User(email=who.email, email_verified=who.sure, firstname=firstname.strip() or None,
                    lastname=who.lastname or None, birth_date=born)
        token = None if who.sure else verification_token()
        user.email_verify_token = hash_token(token) if token else None
        db.add(user)
        try:
            await db.flush()
            db.add(SigninIdentity(user_id=user.id, provider=who.provider, subject=who.subject))
            await db.commit()
        except IntegrityError:  # sent twice, or the address taken meanwhile
            await db.rollback()
            return _login_page(request, "Ce compte vient d’être créé. Connecte-toi.")
        logger.info("User %d registered with %s", user.id, who.provider)
        if token:
            await run_in_threadpool(send_verification_email, who.email, token)
    return _entered(request, user, next_, digest)
