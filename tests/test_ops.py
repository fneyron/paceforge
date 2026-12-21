"""Operations: the deep health check, the optional error reporting, the Celery limits, and the invariants of
the production compose file and of .env.example (every setting wired and documented, one beat, rotated logs)."""
import re
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings, settings

ROOT = Path(__file__).resolve().parent.parent
# The former AI chain's model setting, deleted: it never comes back (owner, 4 Dec 2026: the plan is adjusted by an AI
# again, docs/decisions.md, through PLAN_AI_* and ANTHROPIC_API_KEY — the model id only from PLAN_AI_MODEL, empty by
# default, never a name written in the code)
AI_SETTINGS = {"CLAUDE_MODEL"}
# with the former Garmin link's switch (that link closed on 4 Dec. 2026): none of them may come back
DELETED_SETTINGS = AI_SETTINGS | {"GARMIN_SYNC"}


class _Redis:
    """redis.asyncio.Redis stand-in: answers PING."""

    @classmethod
    def from_url(cls, url, **kwargs):
        return cls()

    async def ping(self):
        return True

    async def aclose(self):
        pass


def _fake_redis(monkeypatch):
    import redis.asyncio as aioredis

    monkeypatch.setattr(aioredis.Redis, "from_url", _Redis.from_url)


# ── /health ──────────────────────────────────────────────────────────────────

async def test_health_stays_shallow_by_default(client):
    body = (await client.get("/health")).json()
    assert body["status"] == "ok" and "db" not in body and "redis" not in body


async def test_health_answers_head_for_uptime_monitors(client):
    """UptimeRobot probes with HEAD by default: a 405 there would page for a site that is up."""
    response = await client.head("/health")
    assert response.status_code == 200 and response.content == b""


async def test_deep_health_reports_the_database_and_redis(client, engine, monkeypatch):
    from app import database

    monkeypatch.setattr(database, "engine", engine)
    _fake_redis(monkeypatch)
    response = await client.get("/health?deep=1")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok" and body["db"] is True and body["redis"] is True and len(body["build"]) == 64
    assert response.headers["cache-control"] == "no-store"


async def test_deep_health_is_503_when_redis_is_down(client, engine, monkeypatch):
    from app import database

    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:1/0")  # nothing listens there
    response = await client.get("/health?deep=1")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded" and body["db"] is True and body["redis"] is False


async def test_deep_health_is_503_when_the_database_is_down(client, monkeypatch):
    from app import database

    dead = create_async_engine("postgresql+asyncpg://nobody@127.0.0.1:1/none")  # nothing listens there
    monkeypatch.setattr(database, "engine", dead)
    _fake_redis(monkeypatch)
    try:
        response = await client.get("/health?deep=1")
    finally:
        await dead.dispose()
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded" and body["db"] is False and body["redis"] is True


async def test_deep_health_is_rate_limited_per_address_the_plain_one_never(client, engine, monkeypatch):
    """Public for the monitors, the deep check costs a database and a Redis round trip: 30 a minute per address, then
    429 (with Retry-After) until the minute is over; another address keeps its own; the plain /health (Coolify's
    healthcheck, the deploy's smoke test) is never counted and keeps its full answer."""
    from app import database

    monkeypatch.setattr(database, "engine", engine)
    _fake_redis(monkeypatch)
    # the count is under test, not the database: a SQLite SELECT 1 past the probe's 2 s on a loaded CI runner gave a 503
    # among the 30 (21 Dec 2026, on main and on PR 78); the probe itself is covered by the tests above
    import app.main as main_module

    async def answers() -> bool:
        return True

    monkeypatch.setattr(main_module, "_db_answers", answers)
    codes = [(await client.get("/health?deep=1", headers={"X-Forwarded-For": "203.0.113.5"})).status_code
             for _ in range(31)]
    assert codes == [200] * 30 + [429]
    refused = await client.get("/health?deep=1", headers={"X-Forwarded-For": "203.0.113.5"})
    assert refused.status_code == 429 and refused.headers["retry-after"] == "60"
    assert refused.headers["cache-control"] == "no-store" and "réessaie dans une minute" in refused.json()["detail"]
    assert (await client.get("/health?deep=1", headers={"X-Forwarded-For": "198.51.100.5"})).status_code == 200
    for _ in range(40):
        r = await client.get("/health", headers={"X-Forwarded-For": "203.0.113.5"})
        assert r.status_code == 200 and r.json()["status"] == "ok" and len(r.json()["build"]) == 64


# ── Sentry ───────────────────────────────────────────────────────────────────

def test_sentry_does_nothing_without_a_dsn(monkeypatch):
    from app import sentry

    monkeypatch.setattr(settings, "SENTRY_DSN", " ")
    monkeypatch.setattr(sentry, "_initialised", False)
    monkeypatch.delitem(sys.modules, "sentry_sdk", raising=False)
    assert sentry.init_sentry() is False
    assert "sentry_sdk" not in sys.modules  # not even imported


def test_sentry_initialises_once_per_process_with_every_integration(monkeypatch):
    """A web worker imports app.celery_app to queue a task and a Celery worker imports the app's modules: the
    second call must keep the first client, with the Starlette, FastAPI and Celery integrations all on (a second
    sentry_sdk.init would replace it with a client missing the first caller's integrations). The real SDK, a
    DSN nothing listens on."""
    sentry_sdk = pytest.importorskip("sentry_sdk")
    from app import sentry
    from app.build import BUILD_ID

    monkeypatch.setattr(settings, "SENTRY_DSN", "https://0123456789abcdef0123456789abcdef@127.0.0.1:1/1")
    monkeypatch.setattr(sentry, "_initialised", False)
    client = None
    try:
        assert sentry.init_sentry() is True
        client = sentry_sdk.get_client()
        assert client.is_active()
        assert {"starlette", "fastapi", "celery"} <= set(client.integrations)
        assert not {"redis", "httpx", "sqlalchemy"} & set(client.integrations)  # no breadcrumbs with URLs or SQL
        assert client.options["send_default_pii"] is False and client.options["traces_sample_rate"] is None
        assert client.options["max_request_body_size"] == "never" and client.options["include_local_variables"] is False
        assert client.options["before_send"] is sentry._scrub
        assert BUILD_ID.startswith(client.options["release"])
        assert sentry.init_sentry() is True  # the other module's turn: a no-op
        assert sentry_sdk.get_client() is client
    finally:
        if client is not None:
            client.close(timeout=0)
        sentry_sdk.get_global_scope().set_client(None)
    assert not sentry_sdk.is_initialized()


def test_sentry_never_sends_bodies_local_variables_queries_or_cookies(monkeypatch):
    """Off in production today (no DSN), safe the day it is set: the SDK told to keep request bodies and frame
    variables out, and before_send dropping what an integration still attached (body, query, cookies, credentials)
    and masking the tokens a logged URL carries."""
    sentry_sdk = pytest.importorskip("sentry_sdk")
    from app import sentry

    init = MagicMock()
    monkeypatch.setattr(sentry_sdk, "init", init)
    monkeypatch.setattr(sentry_sdk, "is_initialized", lambda: False)
    monkeypatch.setattr(settings, "SENTRY_DSN", "https://0123456789abcdef0123456789abcdef@127.0.0.1:1/1")
    monkeypatch.setattr(sentry, "_initialised", False)
    assert sentry.init_sentry() is True
    options = init.call_args.kwargs
    assert options["max_request_body_size"] == "never" and options["include_local_variables"] is False
    assert options["send_default_pii"] is False and options["auto_enabling_integrations"] is False
    event = {
        "request": {"url": "https://paceforge.fr/auth/reset-password?token=S3CRET", "method": "POST",
                    "query_string": "token=S3CRET", "data": {"password": "hunter22", "token": "S3CRET"},
                    "cookies": {"paceforge_session": "abc"},
                    "headers": {"Cookie": "paceforge_session=abc", "Authorization": "Bearer t0k", "User-Agent": "UA",
                                "X-Forwarded-For": "203.0.113.9",
                                "Referer": "https://paceforge.fr/auth/reset-password?token=R3F"}},
        "logentry": {"message": "GET %s failed", "params": ["/auth/verify-email?token=S3CRET"]},
        "breadcrumbs": {"values": [
            {"category": "uvicorn.access", "message": "GET /x?code=C0DE&state=S7 200"},
            # an integration's own crumb: the URL and its query in its data, nested values too
            {"category": "httplib", "data": {"url": "https://www.strava.com/oauth/token?client_secret=D4TA",
                                             "http.query": "refresh_token=QU3RY", "status_code": 200,
                                             "args": ["/auth/verify-email?token=L1ST", 3],
                                             "extra": {"next": "?ticket=N3ST"}}},
        ]},
        "exception": {"values": [{"type": "ValueError"}]},
    }
    scrubbed = options["before_send"](event, {})
    assert scrubbed["request"] == {"url": "https://paceforge.fr/auth/reset-password", "method": "POST",
                                   "headers": {"User-Agent": "UA"}}
    assert scrubbed["logentry"]["params"] == ["/auth/verify-email?token=***"]
    assert scrubbed["breadcrumbs"]["values"][0]["message"] == "GET /x?code=***&state=*** 200"
    assert scrubbed["breadcrumbs"]["values"][1]["data"] == {
        "url": "https://www.strava.com/oauth/token?client_secret=***", "http.query": "refresh_token=***",
        "status_code": 200, "args": ["/auth/verify-email?token=***", 3], "extra": {"next": "?ticket=***"}}
    assert scrubbed["exception"] == {"values": [{"type": "ValueError"}]}  # the error itself is what is reported
    for secret in ("S3CRET", "hunter22", "abc", "t0k", "C0DE", "203.0.113.9", "R3F", "D4TA", "QU3RY", "L1ST", "N3ST"):
        assert secret not in repr(scrubbed)


# ── Celery ───────────────────────────────────────────────────────────────────

def test_celery_bounds_every_task_and_keeps_the_rounds_off_the_poll_minutes():
    from app.celery_app import celery_app

    conf = celery_app.conf
    assert conf.task_ignore_result is True and conf.result_expires == 3600
    assert 0 < conf.task_soft_time_limit < conf.task_time_limit <= 3600
    assert conf.broker_transport_options["visibility_timeout"] == 2 * conf.task_time_limit
    poll = conf.beat_schedule["poll-new-activities"]["schedule"].minute
    for name in ("sync-coros",):
        assert conf.beat_schedule[name]["schedule"].minute.isdisjoint(poll), name
    # the former Garmin link (its e-mail and password login) is closed, 4 Dec. 2026: no round, no task, no route
    assert "sync-garmin" not in conf.beat_schedule
    assert not {"paceforge.sync_garmin", "paceforge.sync_garmin_user"} & set(celery_app.tasks)
    assert not {"paceforge.sync_garmin", "paceforge.sync_garmin_user"} & set(conf.task_routes)
    assert "app.tasks.garmin_sync" not in conf.include


# ── docker-compose.prod.yml and .env.example ─────────────────────────────────

def _settings_fields() -> set[str]:
    assert not set(Settings.model_fields) & DELETED_SETTINGS
    return set(Settings.model_fields)


def test_the_production_compose_wires_every_setting_with_one_beat_and_bounded_services():
    compose = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text())
    env = compose["x-env"]
    fields = _settings_fields()
    assert fields <= set(env), fields - set(env)
    assert set(env) - fields == {"MALLOC_ARENA_MAX"}
    for key in fields:
        value = str(env[key])
        if Settings.model_fields[key].annotation in (bool, int):  # an empty string never reaches pydantic
            assert re.fullmatch(r"\$\{%s:-[^}]+\}|true|false|\d+" % key, value), (key, value)
    services = compose["services"]
    assert services["app"]["environment"] is env and services["celery-worker"]["environment"] is env
    commands = [str(s.get("command", "")) for s in services.values()]
    assert sum("--beat" in c for c in commands) == 1
    assert sorted(re.search(r"-Q (\w+)", c)[1] for c in commands if "celery_app worker" in c) == ["celery", "long"]
    for name, service in services.items():
        assert service["logging"]["options"] == {"max-size": "10m", "max-file": "5"}, name
        assert service["mem_limit"], name
    assert services["celery-worker"]["stop_grace_period"] == "12m" and services["app"]["stop_grace_period"] == "30s"
    assert "pgbackups" in compose["volumes"] and services["db-backup"]["volumes"] == ["pgbackups:/backups"]
    # the managed PostgreSQL: every service that connects to it is on Coolify's network, and one host serves both
    assert compose["networks"] == {"coolify": {"external": True}}
    for name in ("app", "celery-worker", "celery-worker-default", "db-backup"):
        assert services[name]["networks"] == ["coolify"], name
    assert "@${POSTGRES_HOST:-db}:5432/" in env["DATABASE_URL"]
    assert services["db-backup"]["environment"]["PGHOST"] == "${POSTGRES_HOST:-db}"
    for weak in ("POSTGRES_PASSWORD:-", "STRAVA_WEBHOOK_VERIFY_TOKEN:-"):
        assert weak not in (ROOT / "docker-compose.prod.yml").read_text(), weak
    # the plan's AI: dark by default, no key and no model id written anywhere (both from the deployment only)
    assert env["PLAN_AI_ENABLED"] == "${PLAN_AI_ENABLED:-false}" and env["ANTHROPIC_API_KEY"] == "${ANTHROPIC_API_KEY:-}"
    assert env["PLAN_AI_MODEL"] == "${PLAN_AI_MODEL:-}" and Settings.model_fields["PLAN_AI_MODEL"].default == ""


def test_env_example_documents_every_setting_and_nothing_stale():
    lines = (ROOT / ".env.example").read_text().splitlines()
    keys = {line.split("=", 1)[0] for line in lines if re.match(r"[A-Z][A-Z0-9_]*=", line)}
    fields = _settings_fields()
    assert fields <= keys, fields - keys
    compose_only = {"POSTGRES_PASSWORD", "POSTGRES_HOST", "BACKUP_S3_URL", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
                    "AWS_ENDPOINT_URL", "AWS_DEFAULT_REGION"}
    assert keys - fields <= compose_only, keys - fields - compose_only
    assert not keys & DELETED_SETTINGS


# ── the Dockerfile's uvicorn ─────────────────────────────────────────────────

def _uvicorn_command() -> str:
    cmd = re.search(r'^CMD \["sh", "-c", "(.*)"\]$', (ROOT / "Dockerfile").read_text(encoding="utf-8"), re.M)[1]
    return cmd.split("exec ", 1)[1]


async def test_uvicorn_trusts_the_proxy_headers_from_the_private_networks_only():
    """Traefik reaches the app over a private network: the X-Forwarded-For hop uvicorn takes as the client (its access
    log, request.client) is the right-most one outside those networks, the address Traefik saw, never a first hop the
    client wrote itself; the limits' client_ip reads the same one. No Server header either."""
    import ipaddress

    from starlette.requests import Request
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    from app.services.auth import client_ip

    command = _uvicorn_command()
    assert "--proxy-headers" in command and "--no-server-header" in command
    trusted = re.search(r"--forwarded-allow-ips='([^']+)'", command)[1]
    assert "*" not in trusted
    for entry in trusted.split(","):
        assert ipaddress.ip_network(entry).is_private, entry  # loopback, RFC 1918, IPv6 unique local
    seen = {}

    async def app(scope, receive, send):
        seen["client"], seen["limits"] = scope["client"][0], client_ip(Request(scope))

    async def call(peer, forwarded):
        scope = {"type": "http", "headers": [(b"x-forwarded-for", forwarded.encode())], "client": (peer, 4000)}
        await ProxyHeadersMiddleware(app, trusted_hosts=trusted)(scope, None, None)
        return seen["client"], seen["limits"]

    for traefik in ("172.18.0.2", "10.0.1.7", "192.168.5.4", "127.0.0.1"):
        assert await call(traefik, "6.6.6.6, 203.0.113.7") == ("203.0.113.7", "203.0.113.7")  # the forged hop ignored
    assert (await call("198.51.100.4", "6.6.6.6"))[0] == "198.51.100.4"  # not the proxy: its header is not read


# ── the image's stylesheet: minified, its build id still the tree's ──────────

def test_the_image_minifies_its_stylesheet_after_fixing_its_build_id(tmp_path):
    """The Dockerfile's step, run on a copy of what it copies: interface.css comes out minified, and the container
    still reports the checked-out tree's build id (the deploy's smoke test waits for it), fixed before the CSS
    changed; without that file it would report another one."""
    import shutil
    import subprocess

    from app.build import BUILD_ID, DEPLOYED, fingerprint

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    step = "RUN python -m app.build > app/BUILD_ID && python -m app.css_minify app/static/css/interface.css"
    assert dockerfile.index("COPY app/ ./app/") < dockerfile.index(step) < dockerfile.index("USER app")
    for ignored in (".dockerignore", ".gitignore"):  # only the image's own build writes it
        assert "app/BUILD_ID" in (ROOT / ignored).read_text().splitlines(), ignored
    for part in DEPLOYED:
        source = ROOT / part
        if source.is_dir():
            shutil.copytree(source, tmp_path / part, ignore=shutil.ignore_patterns("__pycache__", "BUILD_ID"))
        else:
            shutil.copy2(source, tmp_path / part)
    assert fingerprint(tmp_path, DEPLOYED) == BUILD_ID  # the copy is the tree
    css = tmp_path / "app/static/css/interface.css"
    raw = css.stat().st_size
    for command in step.removeprefix("RUN ").split(" && "):  # « python -m … [> file] », as the image's shell runs it
        args, target = command.split(), None
        if ">" in args:
            args, target = args[:args.index(">")], args[-1]
        out = subprocess.run([sys.executable, *args[1:]], cwd=tmp_path, capture_output=True, text=True, check=True)
        if target:
            (tmp_path / target).write_text(out.stdout)
    assert css.stat().st_size < raw * 0.8 and "/*" not in css.read_text(encoding="utf-8")
    assert fingerprint(tmp_path, DEPLOYED) != BUILD_ID  # the minified file alone would change it
    reported = subprocess.run([sys.executable, "-c", "from app.build import BUILD_ID; print(BUILD_ID)"], cwd=tmp_path,
                              capture_output=True, text=True, check=True).stdout.strip()
    assert reported == BUILD_ID
