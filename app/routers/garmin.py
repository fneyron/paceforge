"""The former Garmin link's URLs, closed (owner, 4 Dec. 2026: « J'accepte garmin et ferme l'ancienne »).

That link asked for the athlete's Garmin e-mail and password, which the Garmin Connect Developer Program Agreement
forbids (art. 15.8). Its URLs stay answered so that a page left open, a bookmark or an installed app never crashes
nor shows a login: each one goes to Réglages (a full navigation for an htmx call), where one sentence says the link
is closed. Nothing is read from the request: no form, no e-mail, no password, no code.
The official connection (app.connectors.garmin_connect, /connect/garmin) is separate and unchanged.
"""
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response

router = APIRouter(tags=["garmin"])

SETTINGS = "/settings#garmin"


def closed(request: Request) -> Response:
    if request.headers.get("HX-Request"):  # htmx would paste the whole page inside the old block
        return Response(status_code=204, headers={"HX-Redirect": SETTINGS})
    return RedirectResponse(SETTINGS, status_code=303)


@router.api_route("/garmin/connect", methods=["GET", "POST"], include_in_schema=False)
@router.api_route("/garmin/login", methods=["GET", "POST"], include_in_schema=False)
@router.api_route("/garmin/mfa", methods=["GET", "POST"], include_in_schema=False)
@router.api_route("/settings/garmin/disconnect", methods=["GET", "POST"], include_in_schema=False)
async def garmin_closed(request: Request) -> Response:
    return closed(request)


def garmin_offered(user=None) -> bool:
    """Whether a page may offer Garmin (« Connecter Garmin », « COROS ou Garmin »): only through its official
    connection, once it is active and open to this account (app.connectors.visible_to; signed out: open to all)."""
    from app.connectors import visible_to

    return visible_to("garmin", getattr(user, "id", None))
