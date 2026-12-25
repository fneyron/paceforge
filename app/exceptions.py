import logging
from collections.abc import Mapping

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy import inspect
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Match
from starlette.templating import Jinja2Templates

logger = logging.getLogger(__name__)

templates = Jinja2Templates(directory="app/templates")


class PaceForgeError(Exception):
    """Base exception for PaceForge."""

    def __init__(self, message: str = "An error occurred") -> None:
        self.message = message
        super().__init__(self.message)


class StravaAPIError(PaceForgeError):
    """Error communicating with Strava API."""

    def __init__(self, message: str = "Strava API error", status_code: int = 500) -> None:
        self.status_code = status_code
        super().__init__(message)


class StravaRateLimitError(StravaAPIError):
    """Strava API rate limit exceeded."""

    def __init__(self) -> None:
        super().__init__("Strava API rate limit exceeded", status_code=429)


class StravaTokenError(StravaAPIError):
    """Error refreshing Strava token."""

    def __init__(self) -> None:
        super().__init__("Failed to refresh Strava token", status_code=401)


class ActivityNotFoundError(PaceForgeError):
    """Activity not found (or not this user's): the 404 page says it in French."""

    def __init__(self, activity_id: int) -> None:
        self.activity_id = activity_id
        super().__init__("Cette activité n'existe plus.")


class RouteNotFoundError(PaceForgeError):
    """A course (a saved route) not found, or not this user's: the 404 page says it in French."""

    def __init__(self, route_id: int | None = None) -> None:
        self.route_id = route_id
        super().__init__("Cette course n'existe plus.")


class ApiError(Exception):
    """An error of the personal API (/api/v1): JSON {"detail": a French sentence, "code": a stable name}, with its
    status and headers (Retry-After, WWW-Authenticate)."""

    def __init__(self, status_code: int, detail: str, code: str, headers: dict[str, str] | None = None) -> None:
        self.status_code, self.detail, self.code, self.headers = status_code, detail, code, headers or {}
        super().__init__(detail)


API_V1 = "/api/v1/"
API_HEADERS = {"Cache-Control": "no-store"}


def _api_v1(request: Request) -> bool:
    return request.url.path.startswith(API_V1)


def api_error(status_code: int, detail: str, code: str, headers: Mapping[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"detail": detail, "code": code}, status_code=status_code,
                        headers={**API_HEADERS, **(headers or {})})


class UserNotFoundError(PaceForgeError):
    """User not found."""

    def __init__(self, identifier: str | int) -> None:
        self.identifier = identifier
        super().__init__("Ce compte n'existe plus.")


def _api_call(request: Request) -> bool:
    """A JSON API caller (the phone app, a script): /api/*, unless a browser opened it as a page; the personal API
    (/api/v1) answers in JSON always."""
    return _api_v1(request) or (request.url.path.startswith("/api/")
                                and "text/html" not in request.headers.get("accept", ""))


async def _viewer(request: Request):
    """The signed-in user, so that an error page keeps the app's layout (its tabs, no « Se connecter »): the one a
    route's dependency already read (request.state.user) while it can still be read, else this browser's session; None
    for a visitor or when the session cannot be read (the page then falls back to the public layout)."""
    user = getattr(request.state, "user", None)
    # The refusal that led here rolled the route's session back and closed it: a row it emptied cannot be read any more
    # (an event gone answered 500, 25 Dec 2026); read again below
    row = inspect(user, raiseerr=False)
    if user is not None and not (row and row.detached and row.expired_attributes):
        return user
    if "session" not in request.scope or not request.session.get("user_id"):
        return None
    from app.dependencies import get_db, get_optional_user

    provider = request.app.dependency_overrides.get(get_db, get_db)  # the app's database (a test's own, overridden)
    sessions = provider()
    if not hasattr(sessions, "__anext__"):
        return None
    try:
        return await get_optional_user(request, await sessions.__anext__())
    except Exception:
        logger.warning("404 page: the signed-in user could not be read", exc_info=True)
        return None
    finally:
        await sessions.aclose()


async def _keep_problem(request: Request) -> None:
    """The athlete saw the error page: on the owner's list (services/problems; the mail left with the ERROR above).
    3 s at most, and never a second failure: the database may be what failed."""
    import asyncio

    from app.dependencies import get_db
    from app.services import problems

    try:
        user_id = request.session.get("user_id") if "session" in request.scope else None
        route = getattr(request.scope.get("route"), "path", request.url.path)
        async with asyncio.timeout(3):
            async for db in request.app.dependency_overrides.get(get_db, get_db)():
                await problems.record(db, user_id=user_id, kind="serveur", alert=False, screen=route,
                                      message=f"Erreur du serveur (500) sur {request.method}",
                                      client=problems.client_of(request.headers.get("user-agent")))
    except Exception:
        logger.warning("The error page's problem could not be kept", exc_info=True)


async def _not_found_page(request: Request, message: str | None = None) -> HTMLResponse:
    context = {"user": await _viewer(request)}
    if message:
        context["message"] = message
    return templates.TemplateResponse(request, "404.html", context=context, status_code=404)


def _page_above(request: Request) -> str | None:
    """The nearest page above an address that only takes a form's POST (/coaching/plan → /coaching), when a browser
    opens it as a page; None for anything else (a script, htmx, another method)."""
    if request.method not in ("GET", "HEAD") or "text/html" not in request.headers.get("accept", "") \
            or request.headers.get("HX-Request"):
        return None
    path = request.url.path.rstrip("/")
    while path:
        path = path.rpartition("/")[0]
        scope = {"type": "http", "method": "GET", "path": path or "/", "root_path": "", "headers": []}
        if any(route.matches(scope)[0] == Match.FULL for route in request.app.router.routes):
            return path or "/"
    return None


# Starlette's own refusals of a form it will not parse (Request.form: a field past 1 MiB, too many fields or files),
# an English JSON detail by default
FORM_REFUSALS = {"Field exceeded maximum size": "Envoi trop volumineux : un champ dépasse 1 Mo.",
                 "Part exceeded maximum size": "Envoi trop volumineux : un champ dépasse 1 Mo.",
                 "Too many fields": "Envoi refusé : trop de champs.",
                 "Too many files": "Envoi refusé : trop de fichiers."}


def form_refusal(detail: object) -> str | None:
    """The French message for one of Starlette's form refusals, None for any other 400."""
    if isinstance(detail, str):
        return next((french for english, french in FORM_REFUSALS.items() if detail.startswith(english)), None)
    return None


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(400)
    async def bad_request_handler(request: Request, exc: StarletteHTTPException) -> Response:
        """A form Starlette refused to parse is told in French: HTML for a page or htmx, JSON for an API caller.
        Every other 400 keeps FastAPI's own answer."""
        message = form_refusal(exc.detail)
        if message is None:
            return await http_exception_handler(request, exc)
        if _api_call(request):
            return JSONResponse({"detail": message}, status_code=400)
        return HTMLResponse(f'<div class="text-sm text-red-600" role="alert">{message}</div>', status_code=400)

    @app.exception_handler(ApiError)
    async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
        return api_error(exc.status_code, exc.detail, exc.code, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> Response:
        """/api/v1: a parameter it cannot read, said in French with its name; elsewhere FastAPI's own 422 (the
        phone reads its field names)."""
        if not _api_v1(request):
            return await request_validation_exception_handler(request, exc)
        names = sorted({str((err.get("loc") or ("",))[-1]) for err in exc.errors()})
        return api_error(422, f"Paramètre invalide : {', '.join(names)}.", "invalid_parameter")

    @app.exception_handler(405)
    async def method_handler(request: Request, exc: StarletteHTTPException) -> Response:
        """A refused form is shown at its POST address: reloaded, or opened again by the phone app (which keeps each
        tab's last address), that address is asked with GET. It leads to its page, never to a 405 (24 Dec. 2026:
        Coaching stuck on « Écran indisponible (405) »)."""
        if not _api_v1(request):
            above = _page_above(request)
            if above is not None:
                return RedirectResponse(above, status_code=303, headers={"Cache-Control": "no-store"})
            return await http_exception_handler(request, exc)
        return api_error(405, "L’API est en lecture seule : GET uniquement.", "method_not_allowed", exc.headers)

    @app.exception_handler(404)
    async def not_found_handler(request: Request, exc: Exception) -> HTMLResponse | JSONResponse:
        if _api_v1(request):
            return api_error(404, "Introuvable.", "not_found")
        if _api_call(request):
            return JSONResponse({"detail": getattr(exc, "detail", None) or "Not Found"}, status_code=404)
        return await _not_found_page(request)

    @app.exception_handler(500)
    async def server_error_handler(request: Request, _exc: Exception) -> HTMLResponse | JSONResponse:
        logger.exception("Internal server error")
        await _keep_problem(request)
        if _api_v1(request):
            return api_error(500, "Erreur du serveur. Réessaie dans un instant.", "server_error")
        return templates.TemplateResponse(
            request, "500.html", status_code=500
        )

    @app.exception_handler(ActivityNotFoundError)
    async def activity_not_found_handler(
        request: Request, exc: ActivityNotFoundError
    ) -> HTMLResponse:
        return await _not_found_page(request, exc.message)

    @app.exception_handler(RouteNotFoundError)
    async def route_not_found_handler(
        request: Request, exc: RouteNotFoundError
    ) -> HTMLResponse:
        return await _not_found_page(request, exc.message)

    @app.exception_handler(UserNotFoundError)
    async def user_not_found_handler(
        request: Request, exc: UserNotFoundError
    ) -> HTMLResponse:
        return await _not_found_page(request, exc.message)
