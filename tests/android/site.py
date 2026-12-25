"""The site as the emulator reaches it, with stand-in brand pages: what tests/android/connect.py walks through.

The preview athlete (tests/browser/preview_app.py) on http://10.0.2.2:8000, before any consent to health data, and on
port 8001 one page in place of Strava's and Polar's own: a link back with a code, on another origin as the real ones
(Chrome holds a form's redirects to the page's form-action). Run: python -m tests.android.site
"""
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlencode, urlsplit

SITE, BRAND = "http://10.0.2.2:8000", "http://10.0.2.2:8001"
# read once by app.config: before the preview's own settings
os.environ.update(
    DEBUG="true", BASE_URL=SITE, STRAVA_SHARED_APP_ENABLED="true", STRAVA_CLIENT_ID="1", STRAVA_CLIENT_SECRET="test",
    POLAR_ACCESSLINK_ENABLED="true", POLAR_ACCESSLINK_CLIENT_ID="1", POLAR_ACCESSLINK_CLIENT_SECRET="test",
    POLAR_ACCESSLINK_AUTHORIZE_URL=f"{BRAND}/authorize", POLAR_ACCESSLINK_TOKEN_URL="http://127.0.0.1:8001/token",
    POLAR_ACCESSLINK_API_BASE_URL="http://127.0.0.1:8001")
import app.config  # noqa: E402, F401
from app.services import strava  # noqa: E402
from starlette.routing import Route  # noqa: E402
from tests.browser import preview_app  # noqa: E402


class Brand(BaseHTTPRequestHandler):
    def answer(self, kind: str, body: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):  # noqa: N802
        asked = dict(parse_qsl(urlsplit(self.path).query))
        back = asked.get("redirect_uri") or f"{SITE}/connect/polar/callback"
        link = f"{back}?{urlencode({'code': 'test', 'state': asked.get('state', '')})}"
        self.answer("text/html", "<meta name=viewport content='width=device-width'><h1>Page de la marque</h1>"
                                 f"<p style='font-size:40px'><a href='{link}'>AUTORISER</a></p>")

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.answer("application/json", json.dumps({
            "access_token": "test", "token_type": "bearer", "expires_in": 86400, "x_user_id": 5}))


async def exchange(self, code: str) -> dict:
    return {"access_token": "test", "refresh_token": "test", "expires_at": int(time.time()) + 21600,
            "athlete": {"id": 777, "firstname": "Camille"}}


strava.STRAVA_OAUTH_URL = BRAND
strava.StravaService.exchange_token = exchange
site = preview_app.app
started = site.router.lifespan_context


@asynccontextmanager
async def lifespan(app):
    async with started(app):
        async with preview_app.factory() as db:
            athlete = await db.get(preview_app.User, app.state.user_id)
            athlete.health_consent_at = athlete.health_consent_version = None
            await db.commit()
        yield


site.router.lifespan_context = lifespan


# No passkey on http nor on an emulator without an account: the sheet's page here is one link, its answer the real one
# (services/app_signin), so the app's own way there and back is walked through.
async def sheet(request):
    from starlette.responses import HTMLResponse

    return HTMLResponse("<meta name=viewport content='width=device-width'><h1>Fenêtre de connexion</h1>"
                        "<p style='font-size:40px'><a id=go>ENTRER</a></p><script>"
                        "go.href='/essai/entrer?lien='+encodeURIComponent(location.hash.slice(1))</script>")


async def enter(request):
    from starlette.responses import RedirectResponse

    from app.services import app_signin

    async with preview_app.factory() as db:
        athlete = await db.get(preview_app.User, site.state.user_id)
        digest = app_signin.asked(request.query_params["lien"])
        return RedirectResponse(app_signin.code(athlete, digest), status_code=303)


site.router.routes.insert(0, Route("/mobile/signin/passkey", sheet))
site.router.routes.insert(0, Route("/essai/entrer", enter))

if __name__ == "__main__":
    import uvicorn

    threading.Thread(target=ThreadingHTTPServer(("0.0.0.0", 8001), Brand).serve_forever, daemon=True).start()
    uvicorn.run(site, host="0.0.0.0", port=8000, log_level="info")
