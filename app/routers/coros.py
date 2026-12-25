"""COROS link from Réglages: OAuth connect/callback, disconnect (syncing on
demand is Réglages' too: app.routers.settings.watch_sync).

The OAuth state rides in the (signed, readable) session cookie between
/coros/connect and /coros/callback; the PKCE verifier too, but encrypted
(Fernet, good for 10 minutes): only PaceForge can read it back.
"""
import logging
import secrets
from datetime import date

import httpx
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto import decrypt_secret, encrypt_secret
from app.dependencies import get_current_user, get_db
from app.models.user import User
from app.quick_save import saved
from app.services import coros, coros_data, coros_watch, health_consent, problems
from app.services.app_return import app_return, is_app_return, with_result

logger = logging.getLogger(__name__)

router = APIRouter(tags=["coros"])

_SETTINGS = "/settings#coros"
_PENDING = "coros_oauth"
_PENDING_TTL_S = 10 * 60  # a connect not completed within it starts again
DISCONNECTED = "COROS déconnecté. Tes données COROS sont supprimées de PaceForge."


def _back(request: Request, error: str | None = None, ok: str | None = None,
          result: str | None = None) -> RedirectResponse:
    url = request.session.pop("coros_next", _SETTINGS)
    if is_app_return(url):  # the app's sign-in sheet closes on it: the outcome as a code, no flash
        return RedirectResponse(url=with_result(url, result or ("ok" if ok else "failed")), status_code=303)
    if error:
        request.session["coros_error"] = error
    if ok:
        request.session["coros_ok"] = ok
    return RedirectResponse(url=url, status_code=303)


@router.get("/coros/connect")
async def coros_connect(
    request: Request,
    region: str | None = None,
    next: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Discover COROS's OAuth setup, make sure PaceForge is registered there,
    then send the athlete to the COROS login. Without the consent to health
    data (COROS sends nights, HRV, heart rate), it is asked first."""
    agent = request.headers.get("user-agent")
    if not health_consent.given(user):
        await problems.finished(db, user.id, "coros", connected=False)  # the consent comes first: not left on the way
        here = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(url=health_consent.consent_url(here), status_code=303)
    retried = bool(request.session.pop("coros_retry", False))
    if next == "devices":
        request.session["coros_next"] = "/connections/coros"
    elif next == "app":  # started from the app's screen of COROS, in its sign-in sheet
        request.session["coros_next"] = app_return("coros")
    elif not retried:
        request.session.pop("coros_next", None)
    region = region if region in coros.REGIONS else request.session.get("coros_region", coros.DEFAULT_REGION)
    request.session["coros_region"] = region
    redirect = coros.redirect_uri()
    try:
        async with coros.http_client() as client:
            disc = await coros.discover(client, region)
            client_id = await coros.client_id_for(db, client, disc, redirect)
    except (coros.CorosError, httpx.HTTPError, ValueError, KeyError, IndexError):
        logger.exception("COROS connect failed for user %d", user.id)
        await problems.failed(db, user.id, "coros", "COROS ne répond pas", agent, alert=False)  # mailed just above
        return _back(request, error="COROS ne répond pas pour l'instant. Réessaie dans quelques minutes.")
    await problems.began(db, user.id, "coros", problems.PROVIDER, agent)
    await db.commit()  # the registered client is shared: keep it even if the athlete gives up

    verifier, challenge = coros.pkce_pair()
    state = secrets.token_urlsafe(24)
    request.session[_PENDING] = {
        "state": state, "verifier": encrypt_secret(verifier).decode(), "client_id": client_id, "retried": retried,
        "issuer": disc["issuer"], "resource": disc["resource"],
        "token_endpoint": disc["token_endpoint"], "revocation_endpoint": disc["revocation_endpoint"],
    }
    return RedirectResponse(url=coros.authorize_url(disc, client_id, redirect, state, challenge), status_code=302)


async def _retry_with_new_client(request: Request, db: AsyncSession, pending: dict) -> RedirectResponse | None:
    """COROS no longer knows our client: register a fresh one, once."""
    if pending.get("retried"):
        return None
    await coros.forget_client(db, pending["issuer"])
    await db.commit()
    request.session["coros_retry"] = True
    return RedirectResponse(url="/coros/connect", status_code=302)


@router.get("/coros/callback")
async def coros_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    pending = request.session.pop(_PENDING, None)

    async def lost(why: str, *, mailed: bool = False) -> None:  # `mailed`: an ERROR of its own says it already
        await problems.failed(db, user.id, "coros", why, request.headers.get("user-agent"), alert=not mailed)

    if not pending or not state or not secrets.compare_digest(str(state), str(pending.get("state"))):
        await lost("Retour sans demande en cours : expirée, ou ouverte dans un autre navigateur")
        return _back(request, error="La connexion à COROS a expiré. Réessaie.")
    try:
        pending = {**pending, "verifier": decrypt_secret(str(pending.get("verifier")).encode(), ttl=_PENDING_TTL_S)}
    except InvalidToken:  # older than 10 minutes (or unreadable)
        await lost("Retour trop tardif : la demande a expiré")
        return _back(request, error="La connexion à COROS a expiré. Réessaie.")
    if error:
        logger.info("COROS authorization error for user %d: %s", user.id, error)
        if error in ("invalid_client", "unauthorized_client"):
            retry = await _retry_with_new_client(request, db, pending)
            if retry:
                return retry
        if error == "access_denied":
            await problems.finished(db, user.id, "coros", connected=False)
            return _back(request, error="Connexion à COROS annulée.", result="cancelled")
        await lost(f"COROS a refusé : {error[:60]}")
        return _back(request, error="COROS a refusé la connexion. Réessaie.")
    if not code:
        await lost("COROS n’a pas renvoyé d’autorisation")
        return _back(request, error="COROS n'a pas renvoyé d'autorisation. Réessaie.")

    try:
        await coros.complete_connection(db, user.id, pending, code)
    except coros.TokenError as e:
        logger.warning("COROS code exchange failed for user %d: %s", user.id, e.code)
        if e.code == "invalid_client":
            retry = await _retry_with_new_client(request, db, pending)
            if retry:
                return retry
        await lost(f"COROS a refusé l’échange du code : {e.code}")
        return _back(request, error="La connexion à COROS a échoué. Réessaie.")
    except (coros.CorosError, httpx.HTTPError):
        logger.exception("COROS code exchange failed for user %d", user.id)
        await lost("COROS ne répond pas, ou pas comme prévu", mailed=True)
        return _back(request, error="COROS ne répond pas pour l'instant. Réessaie dans quelques minutes.")
    await problems.finished(db, user.id, "coros", connected=True)
    await db.commit()  # the background sync reads the link from its own session
    coros.schedule_sync(user.id)
    return _back(request, ok="COROS connecté. Tes 60 derniers jours arrivent : compte une minute.")



@router.post("/settings/coros/workouts")
async def coros_workouts(request: Request, value: str = Form(""), jour: str = Form(""), user: User = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)):
    """« Envoyer mes séances sur ma montre » (services/coros_watch): the athlete's switch, off by default. On, the
    coming weeks' sessions leave at once. `jour`: turned on from a session in Coaching, back to its day."""
    from app.routers.coaching import tool_url

    started = await coros_watch.turn(db, user, value == "on")
    await db.commit()
    if started:
        coros_watch.queue(user.id)
    try:
        back = f"/coaching?d={date.fromisoformat(jour).isoformat()}"
    except ValueError:
        back = tool_url("montre")
    return saved(request, back)


@router.post("/settings/coros/disconnect")
async def coros_disconnect(
    request: Request,
    next: str = Form(""),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    request.session["coros_next"] = "/connections/coros" if next == "devices" else _SETTINGS
    conn = await coros.connection_for(db, user.id)
    if conn:
        await coros.disconnect(db, conn)
    # the COROS contract (art. 9.5): its data goes with the link, in this request (coros_data.sweep is the safety net)
    await coros_data.erase(db, user.id)
    await db.commit()
    return _back(request, ok=DISCONNECTED)
