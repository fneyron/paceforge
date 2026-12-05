"""The personal API removed (owner, 5 Dec. 2026: « Supprime la partie api pour les user non ? »; the official Garmin
and COROS contracts restrict passing their data on to third parties): every /api/v1 path is a plain 404, signed in
or out, with or without a key that used to work; its page and Réglages' forms send a person back; no key survives
the migration; Réglages, the footer, the CGU, the policy, the sitemap and the export no longer speak of it; the
app's own endpoints (the phone's, the site's internal JSON, /health) still answer."""
import importlib.util
import io
import json
import re
import zipfile
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from httpx import AsyncClient
from sqlalchemy import create_engine, text

from app.database import Base
from app.models.user import User
from tests.test_mobile import login
from tests.test_security import as_user  # noqa: F401  (a fixture)

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "alembic/versions/w8b9c0d1e2f3_remove_personal_api.py"
# every path the API answered (routers/api_v1.py until 5 Dec. 2026), with ids that would have been the caller's
FORMER_PATHS = ("/api/v1/me", "/api/v1/plans", "/api/v1/plans/1", "/api/v1/activities", "/api/v1/activities/1",
                "/api/v1/health/daily", "/api/v1/health/daily?from=2026-11-01&to=2026-11-30", "/api/v1/openapi.json",
                "/api/v1/", "/api/v1")
# a key as the API made them (« pf_ » + 43 URL-safe characters): the header it read, and the query it refused
FORMER_KEY = "pf_" + "A1b2C3d4E5" * 4 + "xyz"
# what the API, its page and its keys printed: none of it may come back on a page
MARKS = ("Accès API", "/developpeurs", "clé d’API", "clés d’API", "Clé d’API", "Créer une clé", "api-tokens",
         "Documentation de l’API", 'id="api"', "pf-api", ">API<", "L’API")


def _speaks_of_the_api(html: str) -> list[str]:
    return [mark for mark in MARKS if mark in html]


# ── the API's paths ───────────────────────────────────────────────────────────

async def _former_paths_all_404(client: AsyncClient, **headers: str) -> None:
    for path in FORMER_PATHS:
        for method in ("GET", "POST", "HEAD"):
            response = await client.request(method, path, headers=headers)
            assert response.status_code == 404, (method, path, response.status_code)
            assert "Retry-After" not in response.headers and "WWW-Authenticate" not in response.headers, path


async def test_every_former_path_is_a_404_signed_out(client: AsyncClient):
    await _former_paths_all_404(client)
    await _former_paths_all_404(client, Accept="application/json")
    await _former_paths_all_404(client, Authorization=f"Bearer {FORMER_KEY}")
    r = await client.get(f"/api/v1/me?token={FORMER_KEY}")
    assert r.status_code == 404


async def test_every_former_path_is_a_404_signed_in(client: AsyncClient, test_user: User):
    login(client, test_user)
    await _former_paths_all_404(client)
    await _former_paths_all_404(client, Authorization=f"Bearer {FORMER_KEY}")


async def test_a_script_reads_a_plain_json_404_and_a_browser_the_404_page(client: AsyncClient):
    script = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {FORMER_KEY}"})
    assert script.status_code == 404 and script.json() == {"detail": "Not Found"}  # no « code », no French API error
    browser = await client.get("/api/v1/me", headers={"Accept": "text/html"})
    assert browser.status_code == 404 and "<html" in browser.text.lower()


def test_no_route_serves_the_api_and_its_code_is_gone():
    from app.main import app

    paths = [getattr(route, "path", "") for route in app.routes]
    assert not [p for p in paths if p.startswith("/api/v1")]
    for module in ("app.routers.api_v1", "app.services.api_tokens", "app.models.api_token"):
        assert importlib.util.find_spec(module) is None, module
    for template in ("developers.html", "partials/api_settings.html"):
        assert not (ROOT / "app/templates" / template).exists(), template
    assert not (ROOT / "tests/browser/api-settings.cjs").exists()
    assert "api_tokens" not in Base.metadata.tables  # unmapped: nothing reads or writes the empty table
    source = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "app").rglob("*.py") if p.name != "api_closed.py")
    assert "api_tokens" not in source and "ApiToken" not in source and "/api/v1" not in source
    from app.services.auth import QUOTAS

    assert not [name for name in QUOTAS if name.startswith("api_")]


# ── where a person lands ──────────────────────────────────────────────────────

async def test_the_developers_page_sends_a_person_home(client: AsyncClient, test_user: User):
    for signed_in in (False, True):
        if signed_in:
            login(client, test_user)
        r = await client.get("/developpeurs")
        assert r.status_code == 301 and r.headers["location"] == "/", signed_in


async def test_reglages_old_forms_go_back_to_reglages_and_read_nothing(as_user: AsyncClient):  # noqa: F811
    for path in ("/settings/api-tokens", "/settings/api-tokens/1/revoke"):
        r = await as_user.post(path, data={"name": "Mon tableur", "health": "1", "csrf_token": "x"})
        assert r.status_code == 303 and r.headers["location"] == "/settings", path
    page = (await as_user.get("/settings")).text
    assert "pf_" not in page  # no key was made, none is shown


# ── what the pages say ────────────────────────────────────────────────────────

async def test_reglages_no_longer_offers_api_access(as_user: AsyncClient):  # noqa: F811
    r = await as_user.get("/settings")
    assert r.status_code == 200
    assert _speaks_of_the_api(r.text) == []
    assert 'href="/settings/export"' in r.text and "Supprimer mon compte" in r.text  # its neighbours stay


@pytest.mark.parametrize("path", ["/", "/methode", "/privacy", "/cgu", "/mentions-legales", "/aide/coros",
                                  "/auth/login"])
async def test_public_pages_and_their_footer_no_longer_mention_it(client: AsyncClient, path: str):
    r = await client.get(path)
    assert r.status_code == 200, path
    assert _speaks_of_the_api(r.text) == [], path
    footer = r.text.split('class="pf-wrap pf-pubfoot"', 1)[1].split("</footer>", 1)[0]
    assert "/developpeurs" not in footer and "API" not in footer
    assert 'href="/cgu"' in footer and 'href="/privacy"' in footer  # the other links stay


async def test_the_cgu_and_the_policy_lost_their_api_lines_and_say_their_new_date(client: AsyncClient):
    cgu = (await client.get("/cgu")).text
    assert "Version du 5 décembre 2026" in cgu
    assert not re.search(r"\bclés?\b", cgu) and "API" not in cgu
    policy = (await client.get("/privacy")).text
    assert "Mise à jour le 5 décembre 2026" in policy
    assert not re.search(r"\bclés? d’API\b", policy) and "Accès API" not in policy
    assert "révoque toutes tes clés" not in policy and "Inclure mes données de santé" not in policy


async def test_the_sitemap_and_robots_forget_the_page(client: AsyncClient):
    assert "/developpeurs" not in (await client.get("/sitemap.xml")).text
    assert "/developpeurs" not in (await client.get("/robots.txt")).text


async def test_the_export_lists_no_key(as_user: AsyncClient):  # noqa: F811
    r = await as_user.get("/settings/export")
    assert r.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    files = {name: archive.read(name) for name in archive.namelist()}
    links = json.loads(files["connexions.json"])
    assert "cles_api" not in links
    readme = files["LISEZMOI.txt"].decode()
    assert "clé" not in readme.lower() and "API" not in readme


# ── the migration ─────────────────────────────────────────────────────────────

def _migration():
    spec = importlib.util.spec_from_file_location("remove_personal_api", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_is_the_single_head_after_plan_ai():
    migration = _migration()
    assert migration.revision == "w8b9c0d1e2f3" and migration.down_revision == "c4d5e6f7a8b9"
    script = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))
    assert script.get_heads() == ["w8b9c0d1e2f3"]


def test_no_key_survives_the_migration_and_nothing_else_is_touched():
    migration = _migration()
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        conn.execute(text("CREATE TABLE api_tokens (id INTEGER PRIMARY KEY, user_id INTEGER, name VARCHAR(60), "
                          "prefix VARCHAR(8), token_hash VARCHAR(64) UNIQUE, scopes VARCHAR(40), "
                          "created_at TIMESTAMP, last_used_at TIMESTAMP, revoked_at TIMESTAMP)"))
        for uid in (1, 2, 3):
            conn.execute(text("INSERT INTO users (id) VALUES (:u)"), {"u": uid})
            for k, revoked in ((1, None), (2, "2026-11-30 10:00:00")):  # live and revoked keys alike
                conn.execute(text("INSERT INTO api_tokens (user_id, name, prefix, token_hash, scopes, revoked_at) "
                                  "VALUES (:u, 'Script', 'pf_Ab3dE', :h, 'read health', :r)"),
                             {"u": uid, "h": f"{uid}{k}".ljust(64, "0"), "r": revoked})
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        assert conn.execute(text("SELECT count(*) FROM api_tokens")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM users")).scalar() == 3
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()  # irreversible: nothing comes back, nothing breaks
        assert conn.execute(text("SELECT count(*) FROM api_tokens")).scalar() == 0
    engine.dispose()
    assert "Irreversible" in MIGRATION.read_text(encoding="utf-8")


# ── what stays ────────────────────────────────────────────────────────────────

async def test_the_apps_own_endpoints_still_answer(client: AsyncClient, test_user: User):
    assert (await client.get("/health")).json()["status"] == "ok"
    login(client, test_user)
    client.headers["Accept"] = "application/json"
    connections = await client.get(f"/mobile/connections?nonce={'d' * 64}")
    assert connections.status_code == 200 and "providers" in connections.json()
    # the phone's pairing: refused without a valid code, never a 404
    assert (await client.post("/api/mobile/exchange", json={})).status_code != 404


async def test_the_sites_internal_json_still_answers(as_user: AsyncClient, test_user: User):  # noqa: F811
    from tests.test_simulator_routes import _create_route

    route_id = await _create_route(as_user)
    offline = await as_user.get(f"/api/simulator/routes/{route_id}/offline")
    assert offline.status_code == 200 and offline.json()["route_id"] == route_id


def test_the_phone_app_never_pointed_at_the_api():
    """Nothing in the app's code links to the removed page or forms: no new build is needed."""
    for path in (ROOT / "mobile/src").rglob("*"):
        if path.is_file() and path.suffix in (".ts", ".tsx", ".js", ".json"):
            body = path.read_text(encoding="utf-8")
            assert "/developpeurs" not in body and "/api/v1" not in body and "api-tokens" not in body, path
