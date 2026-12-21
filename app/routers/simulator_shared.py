"""What the simulator's pages share (routers.simulator, routers.simulator_bike): the templates, the owned route,
the GPX upload's checks and answers, the quotas' answers, the commit, and a few small readers of the forms."""
import html
import logging
import re
import unicodedata
from urllib.parse import quote

from fastapi import UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app.features import cycling_enabled, sport_hidden
from app.models.route import Route
from app.models.user import User
from app.services.auth import RETRY_AFTER
from app.services.gpx import GpxError
from app.services.weather import WMO_LABELS, wmo_category

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="app/templates")

# Expose weather-code → icon-category / label helpers to all simulator templates.
templates.env.globals["wmo_category"] = wmo_category
templates.env.globals["wmo_label"] = lambda code: WMO_LABELS.get(wmo_category(code), "")
templates.env.globals["cycling_enabled"] = cycling_enabled


# A GPX import is parsed on the web worker: a few an hour per account are plenty (QUOTAS); the answer goes in the
# form's own error box (app.js swaps a 429 in). An export is cheap but is a file of the athlete's data.
TOO_MANY_IMPORTS = "Trop d’imports pour l’instant. Réessaie dans une heure."


TOO_MANY_EXPORTS = "Trop d’exports pour l’instant. Réessaie dans une heure."


def _too_many_imports() -> HTMLResponse:
    return HTMLResponse(f'<div class="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-600">{TOO_MANY_IMPORTS}</div>',
                        status_code=429, headers={"Retry-After": RETRY_AFTER})


def _too_many_exports() -> JSONResponse:
    return JSONResponse({"error": TOO_MANY_EXPORTS}, status_code=429, headers={"Retry-After": RETRY_AFTER})


def _clock_to_s(clock: str) -> int | None:
    """'HH:MM' → seconds since midnight, None if malformed."""
    try:
        hh, mm = clock.strip().split(":")[:2]
        return int(hh) * 3600 + int(mm) * 60
    except (ValueError, AttributeError):
        return None


def _iso_date(value: str | None) -> str | None:
    """YYYY-MM-DD or None: a date the browser could not parse must not reach the db."""
    from datetime import date as _d

    try:
        return _d.fromisoformat((value or "").strip()[:10]).isoformat() if value and value.strip() else None
    except ValueError:
        return None


MAX_GPX_BYTES = 12 * 1024 * 1024  # an upload past this is refused unread


MAX_ROUTES = 200  # routes stored per account


def _file_title(filename: str | None, fallback: str) -> str:
    """A course name from the file's name without .gpx, for a GPX that carries none of its own."""
    base = (filename or "").rsplit("/", 1)[-1]
    return (re.sub(r"\.gpx$", "", base, flags=re.I).replace("_", " ").replace("-", " ").strip() or fallback)[:120]


async def _read_gpx_upload(gpx_file: UploadFile) -> bytes:
    """The upload's bytes, refused past MAX_GPX_BYTES without reading further."""
    content = await gpx_file.read(MAX_GPX_BYTES + 1)
    if len(content) > MAX_GPX_BYTES:
        raise GpxError(f"Ce fichier GPX est trop lourd ({MAX_GPX_BYTES // 2**20} Mo au plus).")
    return content


async def _room_for_a_route(db: AsyncSession, user: User) -> None:
    """An account stores MAX_ROUTES routes at most."""
    n = (await db.execute(select(func.count(Route.id)).where(Route.user_id == user.id))).scalar() or 0
    if n >= MAX_ROUTES:
        raise GpxError(f"Tu as déjà {MAX_ROUTES} parcours enregistrés : supprime-en un avant d’en importer un autre.")


async def _commit(db: AsyncSession) -> None:
    """Explicit, before a redirect: the browser follows it at once, and the dependency's own commit comes
    only after the response has been sent."""
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise


def _gpx_error(text: str, padding: str = "p-4") -> HTMLResponse:
    """The import's refusal, in the form's message box."""
    return HTMLResponse(f'<div class="rounded-lg border border-red-200 bg-red-50 {padding} text-sm text-red-600">'
                        f"{html.escape(text)}</div>")


def _imported(route: Route, notice: str | None, padding: str = "p-4", reload: bool = False) -> HTMLResponse:
    """HTMX follows the redirect to the route's page — unless the file had other tracks: then the form says
    so, with the link (a redirect would lose the message). On the route's own page (a re-import), the link
    reloads it so the new trace shows."""
    url = f"/simulator/routes/{route.id}"
    if not notice:
        return HTMLResponse(status_code=204, headers={"HX-Redirect": url})
    link = (f'<a href="{url}" class="underline" onclick="window.location.reload(); return false;">Voir la nouvelle trace</a>'
            if reload else f'<a href="{url}" class="underline">Voir le parcours</a>')
    return HTMLResponse(f'<div class="rounded-lg border border-amber-200 bg-amber-50 {padding} text-sm text-amber-700">'
                        f"{html.escape(notice)} {link}</div>")


def _attachment(name: str, suffix: str) -> dict[str, str]:
    """Content-Disposition for « name + suffix »: an ASCII name (the header goes out latin-1) and, RFC 5987,
    the full one for the browsers that read it."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    safe = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in plain).strip() or "parcours"
    return {"Content-Disposition": f"attachment; filename=\"{safe}{suffix}\"; filename*=UTF-8''{quote(name + suffix, safe='')}"}


def _route_sample_points(route: Route, cps: list[dict]) -> list[list[float]]:
    """[[lat, lon, km]] at every checkpoint and at the finish — where the
    forecast is fetched so each section gets the weather of its own place."""
    coords = (route.course_json or {}).get("route_coords") or []
    if not coords:
        return []

    def at_km(km: float):
        return min(coords, key=lambda c: abs(float(c[2]) - km))

    pts = [[float(at_km(float(cp["distance_km"]))[0]), float(at_km(float(cp["distance_km"]))[1]), float(cp["distance_km"])] for cp in cps]
    last = coords[-1]
    pts.append([float(last[0]), float(last[1]), float(last[2])])
    return pts


def _visible(route: Route | None) -> Route | None:
    """The route, or None when its sport is hidden (bike / triathlon while cycling is off)."""
    return None if route is None or sport_hidden(route.sport_type) else route


async def _get_owned_route(route_id: int, user: User, db: AsyncSession) -> Route | None:
    result = await db.execute(
        select(Route).where(Route.id == route_id, Route.user_id == user.id)
    )
    return _visible(result.scalar_one_or_none())
