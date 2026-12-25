"""The site as the emulator reaches it, with stand-in brand pages: what tests/android/walk.py walks through.

The Coaching preview's athlete (tests/browser/coaching_preview.py: her plan, her coach) on http://10.0.2.2:8000, before
any consent (health data, the AI) and invited by her coach to « Pouet » a week on Saturday. On port 8001 one page in
place of every brand's own: links back with a code or a refusal, on another origin as the real ones (Chrome holds a
form's redirects to the page's form-action); it answers for their token and profile addresses too.
Run: python -m tests.android.site
"""
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlencode, urlsplit

SITE, BRAND = "http://10.0.2.2:8000", "http://10.0.2.2:8001"
HERE = "http://127.0.0.1:8001"  # the same page, as the site itself calls it


def official(name: str, api: str, *pages: str) -> dict:
    """The settings of one official connector: on, its addresses on the stand-in page."""
    on = {f"{name}_ENABLED": "true", f"{name}_CLIENT_ID": "1", f"{name}_CLIENT_SECRET": "test", api: HERE}
    return on | {f"{name}_{page}_URL": f"{BRAND if page == 'AUTHORIZE' else HERE}/{page.lower()}" for page in pages}


# read once by app.config: before the preview's own settings
os.environ.update({
    "DEBUG": "true", "PF_COACHING_AI": "1",
    "STRAVA_SHARED_APP_ENABLED": "true", "STRAVA_CLIENT_ID": "1", "STRAVA_CLIENT_SECRET": "test",
    **official("POLAR_ACCESSLINK", "POLAR_ACCESSLINK_API_BASE_URL", "AUTHORIZE", "TOKEN"),
    **official("GARMIN_CONNECT", "GARMIN_CONNECT_API_BASE_URL", "AUTHORIZE", "TOKEN"),
    **official("OURA", "OURA_API_BASE_URL", "AUTHORIZE", "TOKEN"),
    **official("WHOOP", "WHOOP_API_BASE_URL", "AUTHORIZE", "TOKEN"),
    **official("WITHINGS", "WITHINGS_API_BASE_URL", "AUTHORIZE"),
    **official("WAHOO_CLOUD", "WAHOO_CLOUD_BASE_URL")})
from app.config import settings  # noqa: E402
from app.connectors import wahoo_cloud  # noqa: E402
from app.services import app_signin, coros, events, strava  # noqa: E402
from starlette.responses import HTMLResponse, RedirectResponse  # noqa: E402
from starlette.routing import Route  # noqa: E402
from tests.browser import coaching_preview as preview  # noqa: E402

settings.BASE_URL = SITE


class Brand(BaseHTTPRequestHandler):
    def answer(self, kind: str, body: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body.encode())

    def said(self) -> None:
        """Tokens, profile, registration: every brand reads its own words in it (Withings' are in « body »)."""
        tokens = {"access_token": "test", "refresh_token": "test", "token_type": "bearer", "expires_in": 86400,
                  "x_user_id": 5, "userid": 5}
        self.answer("application/json", json.dumps({
            **tokens, "status": 0, "body": tokens, "id": 5, "user_id": 5, "userId": "5", "client_id": "test",
            "permissions": ["ACTIVITY_EXPORT", "HEALTH_EXPORT"]}))

    def do_GET(self):  # noqa: N802
        asked = dict(parse_qsl(urlsplit(self.path).query))
        if "state" not in asked:
            return self.said()
        back = asked.get("redirect_uri") or f"{SITE}/connect/polar/callback"
        yes, no = (f"{back}?{urlencode({'state': asked['state'], **how})}"
                   for how in ({"code": "test"}, {"error": "access_denied"}))
        self.answer("text/html", "<meta charset=utf-8><meta name=viewport content='width=device-width'>"
                                 "<h1>Page de la marque</h1>"
                                 f"<p style='font-size:40px'><a href='{yes}'>AUTORISER</a></p>"
                                 f"<p style='font-size:40px'><a href='{no}'>REFUSER</a></p>")

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.said()


async def exchange(self, code: str) -> dict:
    return {"access_token": "test", "refresh_token": "test", "expires_at": int(time.time()) + 21600,
            "athlete": {"id": 777, "firstname": "Stella"}}


async def discover(client, region=None) -> dict:  # COROS's addresses must be https: not this page's
    return {"issuer": HERE, "resource": HERE, "authorization_endpoint": f"{BRAND}/authorize",
            "token_endpoint": f"{HERE}/token", "registration_endpoint": f"{HERE}/register",
            "revocation_endpoint": None}


strava.STRAVA_OAUTH_URL = BRAND
strava.StravaService.exchange_token = exchange
coros.discover = discover
wahoo_urls = wahoo_cloud.urls
wahoo_cloud.urls = lambda: {**wahoo_urls(), "authorize": f"{BRAND}/authorize"}
site = preview.app
started = site.router.lifespan_context


@asynccontextmanager
async def lifespan(app):
    async with started(app):
        async with preview.preview.factory() as db:
            athlete = await db.get(preview.User, app.state.coaching_ids["athlete"])
            coach = await db.get(preview.User, app.state.coaching_ids["coach"])
            athlete.health_consent_at = athlete.health_consent_version = athlete.plan_ai_consent_at = None
            now, today = datetime.now(UTC), date.fromisoformat(app.state.coaching_day)
            event = await events.create(db, coach, events.parse(
                {"title": "Pouet", "starts_on": (today + timedelta(days=9)).isoformat(), "start_time": "9:00",
                 "place": "Parking du lac"}, today), now)
            await events.invite(db, event, coach, [athlete.id], now)
            await db.commit()
        yield


site.router.lifespan_context = lifespan


# No passkey on http nor on an emulator without an account: the sheet's page here is one link, its answer the real one
# (services/app_signin), so the app's own way there and back is walked through.
async def sheet(request):
    return HTMLResponse("<meta name=viewport content='width=device-width'><h1>Fenêtre de connexion</h1>"
                        "<p style='font-size:40px'><a id=go>ENTRER</a></p><script>"
                        "go.href='/essai/entrer?lien='+encodeURIComponent(location.hash.slice(1))</script>")


async def enter(request):
    async with preview.preview.factory() as db:
        athlete = await db.get(preview.User, site.state.coaching_ids["athlete"])
        digest = app_signin.asked(request.query_params["lien"])
        return RedirectResponse(app_signin.code(athlete, digest), status_code=303)


site.router.routes.insert(0, Route("/mobile/signin/passkey", sheet))
site.router.routes.insert(0, Route("/essai/entrer", enter))

if __name__ == "__main__":
    import uvicorn

    threading.Thread(target=ThreadingHTTPServer(("0.0.0.0", 8001), Brand).serve_forever, daemon=True).start()
    uvicorn.run(site, host="0.0.0.0", port=8000, log_level="info")
