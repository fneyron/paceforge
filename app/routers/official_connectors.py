"""The official COROS, Garmin, Wahoo, Polar, Oura, WHOOP and Withings connections (app.connectors): OAuth start and callback, disconnect, and
the providers' pushes. Every route answers 404 while its connector is not active (enabled, with its credentials).

URLs registered with the providers (docs/official-connectors.md):
https://paceforge.fr/connect/{coros,garmin,wahoo,polar,oura,whoop,withings,mywhoosh}/callback for OAuth, https://paceforge.fr/webhook/coros,
https://paceforge.fr/webhook/garmin[/{summary type}], https://paceforge.fr/webhook/wahoo,
https://paceforge.fr/webhook/polar, https://paceforge.fr/webhook/oura, https://paceforge.fr/webhook/whoop and
https://paceforge.fr/webhook/withings?token=… (subscribed per athlete by PaceForge) for the pushes. They never collide with the former links' (/coros/callback,
/connections/…, /garmin/…) nor Strava's webhook.

The pushes are answered fast: checked (COROS: its client id and secret in the headers; Garmin: its garmin-client-id
header, a summary type it sends, user ids PaceForge knows; Wahoo: the webhook token in the body; Polar: the HMAC
signature of the body; Oura and WHOOP: the HMAC signature of their timestamp and the body, a stale timestamp refused;
Withings: the secret token of its callback URL, Withings signing nothing),
matched to their links, health items dropped for the athletes who have not consented, then
queued for the worker (app.tasks.official_connectors). Unknown users are
ignored without saying so (every accepted push gets the same answer). A broker that does not take the work answers
503: the provider sends it again (Garmin pushes each summary only once otherwise).
"""
import json
import logging

import httpx
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app.connectors import ERASED_WITH_LINK, NAMES, PROVIDERS, base, ready, visible_to
from app.dependencies import get_current_user, get_db
from app.models.user import User
from app.services import health_consent, problems
from app.services.app_return import app_return, is_app_return, with_result

logger = logging.getLogger(__name__)

router = APIRouter(tags=["official-connectors"])


def _pending_key(provider: str) -> str:
    return f"official_{provider}_oauth"


def _settings_anchor(provider: str) -> str:
    return f"/settings#official-{provider}"


def _known(provider: str) -> None:
    if provider not in PROVIDERS or not ready(provider):
        raise HTTPException(status_code=404)


def _back(request: Request, provider: str, target: str | None, *, error: str | None = None, ok: str | None = None,
          result: str | None = None) -> RedirectResponse:
    url = target or _settings_anchor(provider)
    if is_app_return(url):  # the app's sign-in sheet closes on it: the outcome as a code, no flash
        return RedirectResponse(with_result(url, result or ("ok" if ok else "failed")), status_code=303)
    if error:
        request.session[f"official_{provider}_error"] = error
    if ok:
        request.session[f"official_{provider}_ok"] = ok
    return RedirectResponse(url, status_code=303)


# the connections the phone app offers in its sign-in sheet (mobile/src/connections.ts)
APP_SHEET = ("coros", "garmin", "polar", "oura", "whoop", "withings")


def _next(provider: str, next_: str | None) -> str:
    if next_ == "app" and provider in APP_SHEET:  # started from the app's screen of that connection, in its sheet
        return app_return(provider)
    if provider not in base.LEGACY:  # Wahoo: Réglages only; Polar, Oura, WHOOP, Withings: Réglages or the app's sheet
        return _settings_anchor(provider)
    if next_ == "devices":
        return f"/connections/{provider}"
    return _settings_anchor(provider)


@router.get("/connect/{provider}")
async def connect(provider: str, request: Request, next: str | None = None, user: User = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)):
    """Send the athlete to the provider's consent page (state, and PKCE for Garmin and Oura). The consent to health
    data first for the ones that bring nights, HRV, heart rate (spec.HEALTH; Wahoo brings activities only, as
    Strava: not asked)."""
    _known(provider)
    if not visible_to(provider, user.id):
        raise HTTPException(status_code=404)
    spec = base.module(provider)
    if spec.HEALTH and not health_consent.given(user):
        await problems.finished(db, user.id, provider, connected=False)  # the consent comes first: not left on the way
        here = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(health_consent.consent_url(here), status_code=303)
    verifier, challenge = base.pkce_pair() if spec.PKCE else (None, None)
    state = base.new_state()
    request.session[_pending_key(provider)] = {
        "state": base.seal(state), "verifier": base.seal(verifier) if verifier else None,
        "next": _next(provider, next),
        # « Envoyer mes séances sur ma montre » without the permission (Réglages): the same link authorised again, the switch on once granted
        "workouts": next == "workouts" and _watch_offered(provider)}
    await problems.began(db, user.id, provider, problems.PROVIDER, request.headers.get("user-agent"))
    return RedirectResponse(spec.authorize_url(state, challenge), status_code=302)


@router.api_route("/connect/withings/callback", methods=["HEAD", "POST"], include_in_schema=False)
async def withings_callback_check():
    """Withings' dashboard checks the callback URL when the application is registered (a HEAD or a POST, before any
    credential exists, so before the connector is on): an empty 200, nothing read, nothing done."""
    from fastapi.responses import Response

    return Response(status_code=200)


@router.get("/connect/{provider}/callback")
async def callback(provider: str, request: Request, code: str | None = None, state: str | None = None,
                   error: str | None = None, error_description: str | None = None,
                   user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    _known(provider)
    name, spec = NAMES[provider], base.module(provider)
    pending = request.session.pop(_pending_key(provider), None) or {}
    target = pending.get("next") if isinstance(pending, dict) else None
    expired = f"La connexion à {name} a expiré. Réessaie."

    async def lost(why: str, *, mailed: bool = True) -> None:  # `mailed`: an ERROR of its own says it already
        await problems.failed(db, user.id, provider, why, request.headers.get("user-agent"), alert=not mailed)

    if not isinstance(pending, dict) or not base.state_matches(state, base.unseal(pending.get("state"))):
        await lost("Retour sans demande en cours : expirée, ou ouverte dans un autre navigateur", mailed=False)
        return _back(request, provider, target, error=expired, result="expired")
    verifier = base.unseal(pending.get("verifier")) if spec.PKCE else None
    if spec.PKCE and not verifier:
        await lost("Retour trop tardif : la demande a expiré", mailed=False)
        return _back(request, provider, target, error=expired, result="expired")
    if error:
        if error == "access_denied":
            logger.info("%s official authorization declined by user %d", name, user.id)
            await problems.finished(db, user.id, provider, connected=False)
            return _back(request, provider, target, error=f"Connexion à {name} annulée.", result="cancelled")
        # ERROR, as the refusals below: mailed (app.error_alerts), or the athlete's « n'a pas abouti » leaves no trace
        logger.error("%s official authorization refused for user %d: %r %r", name, user.id, error[:60],
                     (error_description or "")[:300])
        await lost(f"{name} a refusé : {error[:60]} {(error_description or '')[:200]}")
        return _back(request, provider, target, error=f"{name} a refusé la connexion. Réessaie.")
    if not code:
        logger.error("%s official callback without a code for user %d", name, user.id)
        await lost(f"{name} n’a pas renvoyé d’autorisation")
        return _back(request, provider, target, error=f"{name} n’a pas renvoyé d’autorisation. Réessaie.")
    try:
        async with base.http_client() as client:
            tokens = await spec.exchange(client, code, verifier)
            provider_user_id, scopes = await spec.identify(client, tokens, user.id)
    except base.TokenError as e:
        logger.error("%s official code exchange refused for user %d: %s %r", name, user.id, e.code, e.description)
        await lost(f"{name} a refusé l’échange du code : {e.code}")
        return _back(request, provider, target, error=f"La connexion à {name} a échoué. Réessaie.")
    except (base.ConnectorError, httpx.HTTPError, ValueError, KeyError):
        logger.exception("%s official code exchange failed for user %d", name, user.id)
        await lost(f"{name} ne répond pas, ou pas comme prévu")
        return _back(request, provider, target,
                     error=f"{name} ne répond pas pour l’instant. Réessaie dans quelques minutes.")
    if not provider_user_id:
        logger.error("%s official link of user %d: no provider user id", name, user.id)
        await lost(f"{name} n’a pas dit de quel compte il s’agit")
        return _back(request, provider, target, error=f"La connexion à {name} a échoué. Réessaie.")
    try:
        conn = await base.store_connection(db, user.id, provider, provider_user_id, tokens, scopes)
    except base.AlreadyLinkedError as e:
        await lost(str(e), mailed=False)
        return _back(request, provider, target, error=str(e))
    await base.replace_legacy(db, user.id, provider)
    await problems.finished(db, user.id, provider, connected=True)
    said = spec.CONNECTED
    if _watch_offered(provider):  # no switch: the sessions go as soon as the provider grants their sending
        from app.services import watch_targets

        if watch_targets.follow(conn):
            watch_targets.queue(user.id)
        if pending.get("workouts"):  # back from « Envoyer mes séances sur ma montre »: said either way
            on, refused = WORKOUTS_SAID.get(provider, (spec.CONNECTED, spec.CONNECTED))
            said = on if conn.workouts_on_at is not None else refused
    await db.commit()  # the worker reads the link from its own session
    if spec.BACKFILL:  # Garmin pushes what is new only (no history on this program)
        _queue_backfill(provider, conn.id)
    return _back(request, provider, target, ok=said)


WORKOUTS_ON = "Tes prochaines séances arrivent sur ta montre Garmin."
WORKOUTS_REFUSED = ("Garmin Connect n’autorise toujours pas l’envoi des séances : coche-le sur la page de Garmin "
                    "Connect.")
WORKOUTS_SAID = {
    "garmin": (WORKOUTS_ON, WORKOUTS_REFUSED),
    "wahoo": ("Tes séances des 7 prochains jours arrivent sur ton Wahoo.",
              "Wahoo n’autorise toujours pas l’envoi des séances : accepte-le sur la page de Wahoo."),
}


def _watch_offered(provider: str) -> bool:
    from app.services import watch_targets

    return provider in watch_targets.TARGETS and watch_targets.enabled(provider)


def _queue_backfill(provider: str, conn_id: int) -> None:
    from app.tasks.official_connectors import SYNC_TASKS

    try:
        SYNC_TASKS[provider].apply_async(args=[conn_id, True], retry=False)
    except Exception:  # the hourly round pulls it then
        logger.exception("%s official backfill not queued for connection %d", NAMES[provider], conn_id)


@router.post("/connect/{provider}/disconnect")
async def disconnect(provider: str, request: Request, next: str = Form(""), user: User = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)):
    _known(provider)
    conn = await base.connection_for(db, user.id, provider)
    if conn is not None:
        await base.disconnect(db, conn)
    ok = f"{NAMES[provider]} déconnecté. Les données déjà reçues restent."
    if provider == "mywhoosh":  # it brought nothing
        ok = "MyWhoosh déconnecté. PaceForge n’envoie plus tes séances vélo à Intervals.icu."
    if provider == "coros":  # the COROS contract (art. 9.5): its data goes with the link (services.coros_data)
        from app.services import coros_data

        await coros_data.erase(db, user.id)
        ok = "COROS déconnecté. Tes données COROS sont supprimées de PaceForge."
    elif provider in ERASED_WITH_LINK:  # Oura's agreement §5(f), WHOOP's terms §4 (services.wearable_data)
        from app.services import wearable_data

        await wearable_data.erase(db, user.id, provider)
        ok = f"{NAMES[provider]} déconnecté. Tes données {NAMES[provider]} sont supprimées de PaceForge."
    await db.commit()
    target = (f"/connections/{provider}" if next == "devices" and provider in base.LEGACY
              else _settings_anchor(provider))
    return _back(request, provider, target, ok=ok)


# ── pushes ──────────────────────────────────────────────────────────────────

def _json(raw: bytes):
    try:
        return json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None


def _queue(task, *args) -> bool:
    try:
        task.apply_async(args=list(args), retry=False)
        return True
    except Exception:
        logger.exception("Official connector push not queued (broker unavailable?)")
        return False


@router.post("/webhook/garmin")
@router.post("/webhook/garmin/{summary_type}")
async def garmin_webhook(request: Request, summary_type: str | None = None, db: AsyncSession = Depends(get_db)):
    from app.connectors import garmin_connect as garmin
    from app.tasks.official_connectors import garmin_push

    _known("garmin")
    if summary_type is not None and summary_type not in garmin.SUMMARY_TYPES:
        raise HTTPException(status_code=404)
    if not garmin.client_header_ok(request.headers.get("garmin-client-id")):
        logger.warning("Garmin push refused: client header missing or wrong")
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    try:
        pushes = garmin.parse_push(_json(await request.body()), summary_type)
    except garmin.PayloadError:
        logger.warning("Garmin push refused: not a summary payload (%s)", summary_type or "root")
        return JSONResponse({"detail": "Bad request"}, status_code=400)
    for kind, items in pushes.items():
        if kind in garmin.IGNORED_TYPES or not items:
            continue
        links = await base.connections_of(db, "garmin", (i.get("userId") for i in items))
        health = kind in garmin.HEALTH_TYPES
        consent = {c.user_id: await health_consent.allowed(db, c.user_id) for c in links.values()} if health else {}
        kept = [(links[str(i["userId"])], i) for i in items if str(i["userId"]) in links]
        if health:  # no health data without the consent: not even queued
            kept = [(c, i) for c, i in kept if consent.get(c.user_id)]
        unknown = len(items) - sum(1 for i in items if str(i["userId"]) in links)
        if unknown:
            logger.info("Garmin push %s: %d item(s) of unknown users ignored", kind, unknown)
        if not kept:
            continue
        reduced = garmin.entry_items(kind, [i for _, i in kept])
        entries = [{"conn": c.id, "item": i} for (c, _), i in zip(kept, reduced, strict=True)]
        if not _queue(garmin_push, kind, entries):
            return JSONResponse({"detail": "Try again later"}, status_code=503)
    return JSONResponse({"status": "ok"})


@router.post("/webhook/coros")
async def coros_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    from app.connectors import coros_partner as coros
    from app.tasks.official_connectors import coros_push

    _known("coros")
    if not coros.push_authentic(request.headers):
        logger.warning("COROS push refused: client id or secret missing or wrong")
        return JSONResponse({"result": "1001", "message": "Unauthorized"}, status_code=401)
    body = _json(await request.body())
    if gone := coros.parse_deauth(body):
        # an athlete took PaceForge's access back at COROS (or closed the account): the link and the COROS data go
        # now, in this request (the COROS contract, art. 9.5)
        from sqlalchemy import select

        from app.models.official_connection import OfficialConnection
        from app.services import coros_data

        users = (await db.execute(select(OfficialConnection.user_id).where(  # a link to reconnect included
            OfficialConnection.provider == "coros", OfficialConnection.provider_user_id.in_(sorted(gone))))).scalars()
        for user_id in list(users):
            await coros_data.let_go(db, user_id)
            logger.info("COROS deauthorized the official link of user %d: link and COROS data erased", user_id)
        await db.commit()
        return JSONResponse({"result": "0000", "message": "OK"})
    try:
        items = coros.parse_push(body)
    except coros.PayloadError:
        logger.warning("COROS push refused: no workout list")
        return JSONResponse({"result": "1002", "message": "Bad request"}, status_code=400)
    links = await base.connections_of(db, "coros", coros.open_ids(items))
    entries = [{"conn": links[coros.open_id(i)].id, "item": i} for i in items if coros.open_id(i) in links]
    if len(entries) < len(items):
        logger.info("COROS push: %d workout(s) of unknown users ignored", len(items) - len(entries))
    if entries and not _queue(coros_push, entries):
        return JSONResponse({"result": "5000", "message": "Try again later"}, status_code=503)
    return JSONResponse({"result": "0000", "message": "OK"})


@router.post("/webhook/wahoo")
async def wahoo_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """Wahoo's workout_summary events: the webhook token checked (constant time), the athlete matched to a link,
    the summary queued. Other events, and unknown athletes, get the same answer and nothing more."""
    from app.connectors import wahoo_cloud as wahoo
    from app.tasks.official_connectors import wahoo_push

    _known("wahoo")
    body = _json(await request.body())
    if not wahoo.token_ok(body.get("webhook_token") if isinstance(body, dict) else None):
        logger.warning("Wahoo push refused: webhook token missing or wrong")
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    try:
        _, uid, summary = wahoo.parse_push(body)
    except wahoo.PayloadError:
        logger.warning("Wahoo push refused: not an event")
        return JSONResponse({"detail": "Bad request"}, status_code=400)
    if summary is None or uid is None:
        return JSONResponse({"status": "ok"})
    links = await base.connections_of(db, "wahoo", [uid])
    if uid not in links:
        logger.info("Wahoo push: a workout of an unknown user ignored")
        return JSONResponse({"status": "ok"})
    if not _queue(wahoo_push, [{"conn": links[uid].id, "user": uid, "item": summary}]):
        return JSONResponse({"detail": "Try again later"}, status_code=503)
    return JSONResponse({"status": "ok"})


@router.post("/webhook/polar")
async def polar_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """Polar's events: a PING answered (Polar sends one when the webhook is created, before PaceForge holds its key;
    it carries nothing), the others only with a valid Polar-Webhook-Signature (HMAC-SHA256 of the raw body,
    constant time), the athlete matched to a link, the exercise's id queued or, for one who consents to health data,
    the day of a night or of a heart rate (the worker reads it from Polar)."""
    from app.connectors import polar_accesslink as polar
    from app.tasks.official_connectors import polar_push

    _known("polar")
    raw = await request.body()
    body = _json(raw)
    if isinstance(body, dict) and body.get("event") == "PING":
        return JSONResponse({"status": "ok"})
    if not polar.signature_ok(raw, request.headers.get(polar.SIGNATURE_HEADER)):
        logger.warning("Polar push refused: signature missing or wrong")
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    try:
        event = polar.parse_push(body)
    except polar.PayloadError:
        logger.warning("Polar push refused: not an event it can name")
        return JSONResponse({"detail": "Bad request"}, status_code=400)
    if event["event"] not in polar.EVENTS:
        return JSONResponse({"status": "ok"})
    health = event["event"] in polar.HEALTH_EVENTS
    links = await (_health_links(db, "polar", event["user_id"]) if health
                   else base.connections_of(db, "polar", [event["user_id"]]))
    if event["user_id"] not in links:
        logger.info("Polar push: an event of an unknown%s user ignored", " or not consenting" if health else "")
        return JSONResponse({"status": "ok"})
    item = {"event": event["event"], "date": event["date"]} if health else {"entity_id": event["entity_id"]}
    entry = {"conn": links[event["user_id"]].id, "user": event["user_id"], "item": item}
    if not _queue(polar_push, [entry]):
        return JSONResponse({"detail": "Try again later"}, status_code=503)
    return JSONResponse({"status": "ok"})


async def _health_links(db: AsyncSession, provider: str, uid: str) -> dict:
    """The link of this provider account, only when its athlete consents to health data (else: nothing queued)."""
    links = await base.connections_of(db, provider, [uid])
    if uid in links and not await health_consent.allowed(db, links[uid].user_id):
        return {}
    return links


@router.get("/webhook/oura")
async def oura_webhook_check(request: Request, verification_token: str | None = None, challenge: str | None = None):
    """Oura's check when a subscription is created: the verification token PaceForge gave, its challenge echoed."""
    from app.connectors import oura

    _known("oura")
    if not oura.verification_ok(verification_token) or not challenge or len(challenge) > 512:
        logger.warning("Oura webhook check refused: verification token missing or wrong")
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    return JSONResponse({"challenge": challenge})


@router.post("/webhook/oura")
async def oura_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """Oura's events: only with a valid x-oura-signature over its fresh x-oura-timestamp and the body (constant
    time), a sleep event of a known athlete who consents to health data queued (the worker reads the night from
    Oura). Other data types, and unknown athletes, get the same answer and nothing more."""
    from app.connectors import oura
    from app.tasks.official_connectors import oura_push

    _known("oura")
    raw = await request.body()
    if not oura.signature_ok(raw, request.headers.get(oura.SIGNATURE_HEADER),
                             request.headers.get(oura.TIMESTAMP_HEADER)):
        logger.warning("Oura push refused: signature missing, wrong or stale")
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    try:
        event = oura.parse_push(_json(raw))
    except oura.PayloadError:
        logger.warning("Oura push refused: not an event")
        return JSONResponse({"detail": "Bad request"}, status_code=400)
    if event["data_type"] not in oura.WEBHOOK_DATA:
        return JSONResponse({"status": "ok"})
    links = await _health_links(db, "oura", event["user_id"])
    if event["user_id"] not in links:
        logger.info("Oura push: an event of an unknown or not consenting user ignored")
        return JSONResponse({"status": "ok"})
    entry = {"conn": links[event["user_id"]].id, "user": event["user_id"],
             "item": {"event_type": event["event_type"], "object_id": event["object_id"]}}
    if not _queue(oura_push, [entry]):
        return JSONResponse({"detail": "Try again later"}, status_code=503)
    return JSONResponse({"status": "ok"})


@router.post("/webhook/whoop")
async def whoop_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """WHOOP's events: only with a valid X-WHOOP-Signature over its fresh timestamp and the raw body (constant time),
    a sleep or recovery event of a known athlete who consents to health data queued (the worker reads it from WHOOP).
    Workouts, and unknown athletes, get the same answer and nothing more."""
    from app.connectors import whoop
    from app.tasks.official_connectors import whoop_push

    _known("whoop")
    raw = await request.body()
    if not whoop.signature_ok(raw, request.headers.get(whoop.SIGNATURE_HEADER),
                              request.headers.get(whoop.TIMESTAMP_HEADER)):
        logger.warning("WHOOP push refused: signature missing, wrong or stale")
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    try:
        event = whoop.parse_push(_json(raw))
    except whoop.PayloadError:
        logger.warning("WHOOP push refused: not an event")
        return JSONResponse({"detail": "Bad request"}, status_code=400)
    if event["type"] not in whoop.EVENTS:
        return JSONResponse({"status": "ok"})
    links = await _health_links(db, "whoop", event["user_id"])
    if event["user_id"] not in links:
        logger.info("WHOOP push: an event of an unknown or not consenting user ignored")
        return JSONResponse({"status": "ok"})
    entry = {"conn": links[event["user_id"]].id, "user": event["user_id"],
             "item": {"type": event["type"], "id": event["id"], "trace_id": event["trace_id"]}}
    if not _queue(whoop_push, [entry]):
        return JSONResponse({"detail": "Try again later"}, status_code=503)
    return JSONResponse({"status": "ok"})


@router.head("/webhook/withings")
async def withings_webhook_check(token: str | None = None):
    """Withings' check of the callback when a subscription is made (a HEAD answered 2xx): only with the token."""
    from app.connectors import withings

    _known("withings")
    if not withings.token_ok(token):
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    return JSONResponse({"status": "ok"})


@router.post("/webhook/withings")
async def withings_webhook(request: Request, token: str | None = None, db: AsyncSession = Depends(get_db)):
    """Withings' notifications (a form: userid, appli, startdate, enddate): only with the callback's token (constant
    time), a weigh-in or sleep summary of a known athlete who consents to health data queued (the worker reads the
    days it names from Withings). An athlete who removed PaceForge at Withings (appli 46, unlink or delete): the link
    marked « à reconnecter ». Other categories, and unknown athletes, get the same answer and nothing more."""
    from app.connectors import withings
    from app.tasks.official_connectors import withings_push

    _known("withings")
    if not withings.token_ok(token):
        logger.warning("Withings push refused: token missing or wrong")
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    try:
        event = withings.parse_push(await request.form())
    except (withings.PayloadError, ValueError, AssertionError):
        logger.warning("Withings push refused: not a notification")
        return JSONResponse({"detail": "Bad request"}, status_code=400)
    if event["appli"] == withings.APPLI_USER:
        if event["action"] in ("unlink", "delete"):
            links = await base.connections_of(db, "withings", [event["user_id"]])
            if event["user_id"] in links:
                await base.mark_reauth(db, links[event["user_id"]], withings.EXPIRED)
        return JSONResponse({"status": "ok"})
    if event["appli"] not in withings.NOTIFY_APPLIS:
        return JSONResponse({"status": "ok"})
    links = await _health_links(db, "withings", event["user_id"])
    if event["user_id"] not in links:
        logger.info("Withings push: a notification of an unknown or not consenting user ignored")
        return JSONResponse({"status": "ok"})
    entry = {"conn": links[event["user_id"]].id, "user": event["user_id"],
             "item": {"appli": event["appli"], "startdate": event["startdate"], "enddate": event["enddate"]}}
    if not _queue(withings_push, [entry]):
        return JSONResponse({"detail": "Try again later"}, status_code=503)
    return JSONResponse({"status": "ok"})
