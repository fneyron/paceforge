"""The MCP server (docs/mcp.md): Claude linked to an account through OAuth, its two protocol eras, what its tools read
and write, and what never goes to an assistant."""
import base64
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from sqlalchemy import func, select

from app.config import settings
from app.models.activity import Activity
from app.models.coaching import CoachingSession
from app.models.health import HealthMetric
from app.models.mcp import McpGrant
from app.routers import mcp as routes
from app.routers.mobile import PhoneLimiter
from app.services import health_consent, mcp_grants, mcp_tools
from app.services import coaching as co
from tests.test_api_v1 import athlete, login, other  # noqa: F401 (fixtures)
from tests.test_coaching import _plan

HOSTED = mcp_grants.HOSTED[0]
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")
NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setattr(settings, "MCP_ENABLED", True)
    for name, limit in (("minute_limit", 1000), ("day_limit", 5000)):
        limiter = PhoneLimiter(limit=limit, window=60, prefix=f"test:{name}")
        limiter.redis_down_until = float("inf")
        monkeypatch.setattr(routes, name, limiter)


async def _register(client, uris=(HOSTED,), name="Claude"):
    return await client.post("/oauth/register", json={"client_name": name, "redirect_uris": list(uris)})


def _query(client_id, uri=HOSTED, **changed):
    return urlencode({"response_type": "code", "client_id": client_id, "redirect_uri": uri, "state": "s&1",
                      "code_challenge": CHALLENGE, "code_challenge_method": "S256",
                      "resource": mcp_grants.mcp_url(), **changed})


def _field(html, name):
    return re.search(rf'name="{name}" value="([^"]+)"', html)[1]


async def _code(client, client_id, uri=HOSTED, answer="oui", **more):
    page = await client.get(f"/oauth/authorize?{_query(client_id, uri)}")
    assert page.status_code == 200, page.text
    r = await client.post("/oauth/authorize", data={"csrf_token": _field(page.text, "csrf_token"),
                                                    "asked": _field(page.text, "asked"), "answer": answer, **more})
    assert r.status_code == 302
    assert r.headers["location"].startswith(uri)
    return {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}


async def _exchange(client, client_id, code, uri=HOSTED, verifier=VERIFIER):
    return await client.post("/oauth/token", data={
        "grant_type": "authorization_code", "code": code, "code_verifier": verifier, "client_id": client_id,
        "redirect_uri": uri})


async def _refresh(client, client_id, token):
    return await client.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": token,
                                                   "client_id": client_id})


async def _link(client, user, **more):
    login(client, user)
    client_id = (await _register(client)).json()["client_id"]
    back = await _code(client, client_id, **more)
    tokens = (await _exchange(client, client_id, back["code"])).json()
    client.cookies.clear()  # the assistant holds no cookie
    return client_id, tokens


async def _rpc(client, token, method, params=None, headers=None, rid=1):
    return await client.post("/mcp", json={"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}},
                             headers={"Authorization": f"Bearer {token}", **(headers or {})})


async def _tool(client, token, name, /, **args):
    r = await _rpc(client, token, "tools/call", {"name": name, "arguments": args})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    text = result["content"][0]["text"]
    return (text if result["isError"] else json.loads(text)), result["isError"]


async def test_discovery_leads_from_the_refusal_to_the_sign_in(client):
    r = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert r.status_code == 401
    pointer = re.search(r'resource_metadata="([^"]+)"', r.headers["www-authenticate"])[1]
    resource = (await client.get(urlsplit(pointer).path)).json()
    assert resource["resource"] == settings.BASE_URL.rstrip("/") + "/mcp"
    server = (await client.get("/.well-known/oauth-authorization-server")).json()
    assert server["issuer"] == resource["authorization_servers"][0]
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert (await client.get("/mcp")).status_code == 405


async def test_only_claude_and_this_computer_may_register(client):
    assert (await _register(client)).status_code == 201
    assert (await _register(client, ["http://localhost/callback", "http://127.0.0.1:3118/callback"])).status_code == 201
    for uri in ("https://evil.example/cb", "https://claude.ai.evil.example/api/mcp/auth_callback",
                "http://localhost.evil.example/cb", "http://localhost@evil.example/cb", "https://claude.ai/other",
                "javascript:alert(1)", "http://localhost:99999/cb", "http://localhost/a;b"):
        r = await _register(client, [uri])
        assert (r.status_code, r.json()["error"]) == (400, "invalid_redirect_uri"), uri
    assert (await client.post("/oauth/register", content=b"[1")).status_code == 400


async def test_a_loopback_client_comes_back_on_any_port_and_nowhere_else(client, athlete):  # noqa: F811
    login(client, athlete)
    client_id = (await _register(client, ["http://localhost/callback"], "Claude Code")).json()["client_id"]
    page = await client.get(f"/oauth/authorize?{_query(client_id, 'http://localhost:3118/callback')}")
    assert page.status_code == 200 and "Un programme de cet ordinateur" in page.text
    assert "form-action 'self' http://localhost:3118 " in page.headers["content-security-policy"]
    for uri in ("http://127.0.0.1:3118/callback", "http://localhost:3118/other", HOSTED, "https://evil.example/cb"):
        r = await client.get(f"/oauth/authorize?{_query(client_id, uri)}")
        assert r.status_code == 400 and "location" not in r.headers
    # an id nobody signed
    assert (await client.get(f"/oauth/authorize?{_query('x' + client_id)}")).status_code == 400


async def test_the_request_is_checked_before_the_consent(client, athlete):  # noqa: F811
    login(client, athlete)
    client_id = (await _register(client)).json()["client_id"]
    for changed, error in (({"code_challenge_method": "plain"}, "invalid_request"),
                           ({"code_challenge": "short"}, "invalid_request"),
                           ({"response_type": "token"}, "unsupported_response_type"),
                           ({"resource": "https://other.example/mcp"}, "invalid_target")):
        r = await client.get(f"/oauth/authorize?{_query(client_id, **changed)}")
        back = parse_qs(urlsplit(r.headers["location"]).query)
        assert r.status_code == 302 and back["error"] == [error] and back["state"] == ["s&1"]


async def test_signed_out_the_request_waits_for_the_sign_in(client, athlete):  # noqa: F811
    client.base_url = "https://test"
    client_id = (await _register(client)).json()["client_id"]
    r = await client.get(f"/oauth/authorize?{_query(client_id)}")
    assert r.headers["location"] == "/auth/login?next=assistant"
    assert 'value="assistant"' in (await client.get(r.headers["location"])).text
    login(client, athlete)
    r = await client.get("/oauth/reprendre")
    assert r.status_code == 303 and r.headers["location"] == f"/oauth/authorize?{_query(client_id)}"
    assert (await client.get(r.headers["location"])).status_code == 200


async def test_the_consent_form_needs_its_token_and_may_be_refused(client, athlete, db_session):  # noqa: F811
    login(client, athlete)
    client_id = (await _register(client)).json()["client_id"]
    page = await client.get(f"/oauth/authorize?{_query(client_id)}")
    assert (await client.post("/oauth/authorize", data={"asked": _field(page.text, "asked"), "answer": "oui"})
            ).status_code == 403
    back = await _code(client, client_id, answer="non")
    assert back["error"] == "access_denied" and "code" not in back
    assert await db_session.scalar(select(func.count(McpGrant.id))) == 0


async def test_the_code_works_once_for_its_client_with_its_verifier(client, athlete, db_session):  # noqa: F811
    login(client, athlete)
    client_id = (await _register(client)).json()["client_id"]
    stranger = (await _register(client, name="Other", uris=(HOSTED, "http://localhost/x"))).json()["client_id"]
    for wrong in ({"verifier": "w" * 64}, {"uri": "http://localhost/x"}, {"client_id": stranger}):
        back = await _code(client, client_id)
        assert back["iss"] == mcp_grants.issuer() and back["state"] == "s&1"
        r = await _exchange(client, **{"client_id": client_id, "code": back["code"], **wrong})
        assert (r.status_code, r.json()["error"]) == (400, "invalid_grant")
        # and the code is burnt
        assert (await _exchange(client, client_id, back["code"])).status_code == 400
    back = await _code(client, client_id)
    tokens = (await _exchange(client, client_id, back["code"])).json()
    assert (await _rpc(client, tokens["access_token"], "tools/list")).status_code == 200
    # used again: someone holds a copy, the link is cut
    assert (await _exchange(client, client_id, back["code"])).status_code == 400
    assert (await _rpc(client, tokens["access_token"], "tools/list")).status_code == 401
    # only hashes are stored
    await _code(client, client_id)
    grant = await db_session.scalar(select(McpGrant))
    assert len(grant.code_hash) == 64 and grant.access_hash is None


async def test_refreshing_replaces_the_tokens_and_a_late_reuse_cuts_the_link(client, athlete, db_session):  # noqa: F811
    client_id, first = await _link(client, athlete)
    second = (await _refresh(client, client_id, first["refresh_token"])).json()
    assert (await _rpc(client, first["access_token"], "tools/list")).status_code == 401
    # the answer lost on the way: the same token again, at once
    third = (await _refresh(client, client_id, first["refresh_token"])).json()
    assert (await _rpc(client, third["access_token"], "tools/list")).status_code == 200
    assert (await _refresh(client, client_id, second["refresh_token"])).json()["error"] == "invalid_grant"
    assert (await _refresh(client, "other", third["refresh_token"])).status_code == 400
    grant = await db_session.scalar(select(McpGrant))
    grant.refreshed_at = NOW - timedelta(hours=1)
    await db_session.flush()
    assert (await _refresh(client, client_id, first["refresh_token"])).status_code == 400
    assert await db_session.scalar(select(func.count(McpGrant.id))) == 0
    assert (await _refresh(client, client_id, third["refresh_token"])).status_code == 400


async def test_an_access_token_ends(client, athlete, db_session):  # noqa: F811
    _id, tokens = await _link(client, athlete)
    (await db_session.scalar(select(McpGrant))).access_expires_at = NOW - timedelta(seconds=1)
    await db_session.flush()
    r = await _rpc(client, tokens["access_token"], "tools/list")
    assert r.status_code == 401 and 'error="invalid_token"' in r.headers["www-authenticate"]


async def test_both_eras_of_the_protocol(client, athlete):  # noqa: F811
    _id, tokens = await _link(client, athlete)
    token = tokens["access_token"]
    init = (await _rpc(client, token, "initialize", {"protocolVersion": "2025-06-18"})).json()["result"]
    assert init["protocolVersion"] == "2025-06-18" and "tools" in init["capabilities"]
    assert (await _rpc(client, token, "initialize", {"protocolVersion": "1999"})).json()["result"][
        "protocolVersion"] == "2025-11-25"
    note = await client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                             headers={"Authorization": f"Bearer {token}"})
    assert note.status_code == 202 and not note.content
    listed = (await _rpc(client, token, "tools/list")).json()["result"]
    assert [t["name"] for t in listed["tools"]] == list(mcp_tools.TOOLS) and "resultType" not in listed

    meta = {"_meta": {routes.VERSION_KEY: routes.MODERN}}
    modern = {"MCP-Protocol-Version": routes.MODERN}
    found = (await _rpc(client, token, "server/discover", meta, {**modern, "Mcp-Method": "server/discover"})).json()
    assert routes.MODERN in found["result"]["supportedVersions"] and found["result"]["resultType"] == "complete"
    listed = (await _rpc(client, token, "tools/list", meta, modern)).json()["result"]
    assert listed["ttlMs"] and listed["cacheScope"] == "public"
    r = await _rpc(client, token, "tools/list", meta, {"MCP-Protocol-Version": "2025-11-25"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, -32020)
    r = await _rpc(client, token, "tools/list", {"_meta": {routes.VERSION_KEY: "2099-01-01"}},
                   {"MCP-Protocol-Version": "2099-01-01"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, -32022)
    r = await _rpc(client, token, "resources/list", meta, modern)
    assert (r.status_code, r.json()["error"]["code"]) == (404, -32601)


async def test_what_the_endpoint_refuses(client, athlete):  # noqa: F811
    _id, tokens = await _link(client, athlete)
    auth = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert (await _rpc(client, tokens["access_token"], "tools/list", headers={"Origin": "https://evil.example"})
            ).status_code == 403
    assert (await _rpc(client, tokens["access_token"], "tools/list", headers={"Origin": "https://claude.ai"})
            ).status_code == 200
    for body in (b"{", b"[]", b'{"jsonrpc":"2.0","id":1}', b'{"jsonrpc":"2.0","id":null,"method":"ping"}'):
        assert (await client.post("/mcp", content=body, headers=auth)).status_code == 400
    r = await _rpc(client, tokens["access_token"], "tools/call", {"name": "drop_tables"})
    assert r.json()["error"]["code"] == -32602
    # the personal API's key opens nothing here, nor the session cookie
    assert (await _rpc(client, "pf_" + "a" * 43, "tools/list")).status_code == 401
    login(client, athlete)
    assert (await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})).status_code == 401


async def test_a_session_is_added_changed_moved_and_deleted(client, athlete, db_session, same_today):  # noqa: F811
    _id, tokens = await _link(client, athlete)
    token = tokens["access_token"]
    said, refused = await _tool(client, token, "get_training_plan")
    assert refused and "No training plan yet" in said

    await db_session.refresh(athlete)  # a refused call is rolled back
    plan = await _plan(client, db_session, athlete)
    day = same_today + timedelta(days=3)
    out, refused = await _tool(client, token, "add_session", date=day.isoformat(), kind="quality", name="VMA courte",
                               warmup_minutes=20, cooldown_minutes=10, blocks=[
                                   {"repetitions": 10, "effort_s": 30, "recovery_s": 30, "intensity": "fast"}])
    assert not refused, out
    assert out["session"]["title"] == "VMA courte" and out["session"]["content"] == "10 × 30 s vite, récup 30 s"
    sid = out["session"]["id"]
    row = await db_session.get(CoachingSession, sid)
    assert (row.plan_id, row.day, row.pinned, row.origin) == (plan.id, day, True, "athlete")

    read, _ = await _tool(client, token, "get_training_plan")
    assert sid in [s["id"] for s in read["sessions"]] and read["today"] == same_today.isoformat()

    out, refused = await _tool(client, token, "update_session", session_id=sid, kind="easy", minutes=45)
    assert not refused and (out["session"]["kind"], out["session"]["planned_minutes"]) == ("easy", 45)
    out, refused = await _tool(client, token, "move_session", session_id=sid,
                               date=(day + timedelta(days=1)).isoformat())
    assert not refused and out["session"]["date"] == (day + timedelta(days=1)).isoformat()
    out, refused = await _tool(client, token, "delete_session", session_id=sid)
    assert not refused and out["result"] == "deleted"
    assert await db_session.scalar(select(func.count()).where(CoachingSession.id == sid)) == 0

    own = next(s for s in (await _tool(client, token, "get_training_plan"))[0]["sessions"]
               if s["written_by"] == "plan" and s["status"] == "planned" and s["kind"] != "race")
    said, refused = await _tool(client, token, "delete_session", session_id=own["id"])
    assert refused and "Only a session the athlete added" in said


async def test_a_refused_change_writes_nothing(client, athlete, db_session, same_today):  # noqa: F811
    _id, tokens = await _link(client, athlete)
    await _plan(client, db_session, athlete)
    token, tomorrow = tokens["access_token"], (same_today + timedelta(days=1)).isoformat()
    await _tool(client, token, "get_training_plan")
    before = await db_session.scalar(select(func.count(CoachingSession.id)))
    block = {"repetitions": 5, "effort_s": 60, "intensity": "fast"}
    for args in ({"date": (same_today - timedelta(days=1)).isoformat(), "kind": "easy", "minutes": 40},
                 {"date": tomorrow, "kind": "easy", "minutes": 5}, {"date": tomorrow, "kind": "easy"},
                 {"date": tomorrow, "kind": "race", "minutes": 40}, {"date": "demain", "kind": "easy", "minutes": 40},
                 {"date": tomorrow, "kind": "easy", "minutes": True},
                 {"date": tomorrow, "kind": "easy", "minutes": 40, "user_id": 2},
                 {"date": tomorrow, "kind": "quality", "blocks": [{**block, "effort_s": 61}]},
                 {"date": tomorrow, "kind": "quality", "blocks": [block] * 5},
                 {"date": tomorrow, "kind": "quality", "blocks": "x"},
                 {"date": tomorrow, "kind": "quality", "warmup_minutes": 7, "blocks": [block]},
                 {"date": "9999-12-31", "kind": "easy", "minutes": 40}):
        said, refused = await _tool(client, token, "add_session", **args)
        assert refused, (args, said)
    assert await db_session.scalar(select(func.count(CoachingSession.id))) == before


async def test_nobody_else_is_reached(client, athlete, other, db_session, same_today):  # noqa: F811
    theirs = await _plan(client, db_session, other)
    state = await co.sync(db_session, theirs, other)
    row = next(r for r in state.rows if r.status == co.PLANNED)
    run = Activity(user_id=other.id, coros_activity_id=77, sport_type="Run", name="x", start_date=NOW, distance=5000,
                   moving_time=1500, elapsed_time=1500, total_elevation_gain=0, raw_data={})
    db_session.add(run)
    await _plan(client, db_session, athlete)
    await db_session.flush()
    _id, tokens = await _link(client, athlete)
    for name, args in (("update_session", {"session_id": row.id, "minutes": 40}),
                       ("move_session", {"session_id": row.id, "date": same_today.isoformat()}),
                       ("delete_session", {"session_id": row.id}), ("get_activity", {"activity_id": run.id})):
        said, refused = await _tool(client, tokens["access_token"], name, **args)
        assert refused and "No such" in said


async def test_garmin_and_strava_stay_out(client, athlete, db_session):  # noqa: F811
    def run(name, **ids):
        raw = ids.pop("raw_data", {})
        a = Activity(user_id=athlete.id, sport_type="Run", name=name, start_date=NOW - timedelta(days=1), distance=8000,
                     moving_time=2400, elapsed_time=2400, total_elevation_gain=20, raw_data=raw,
                     splits_metric=[{"distance": 1000, "moving_time": 300}], **ids)
        db_session.add(a)
        return a

    kept = [run("Footing COROS", coros_activity_id=1), run("Wahoo", wahoo_activity_id=2)]
    out = [run("Nom Strava", coros_activity_id=2, strava_activity_id=12),
           run("effacée sur Strava", coros_activity_id=8, raw_data={"resource_state": 3}),
           run("strava", strava_activity_id=13), run("garmin", garmin_activity_id=3),
           run("les deux", garmin_activity_id=4, coros_activity_id=5),
           run("marque", coros_activity_id=6, raw_data={"garmin_via": "garmin_connect_api"})]
    await db_session.flush()
    _id, tokens = await _link(client, athlete)
    read, _ = await _tool(client, tokens["access_token"], "list_activities", sport="running")
    assert {a["id"] for a in read["activities"]} == {a.id for a in kept}
    assert "Nom Strava" not in json.dumps(read) and "strava" not in json.dumps(read["activities"])
    one, refused = await _tool(client, tokens["access_token"], "get_activity", activity_id=kept[0].id)
    assert not refused and one["kilometres"][0]["moving_time_s"] == 300
    for hidden in [a.id for a in out]:
        assert (await _tool(client, tokens["access_token"], "get_activity", activity_id=hidden))[1]


async def test_a_session_done_by_a_strava_run_is_not_told(client, athlete, db_session, same_today):  # noqa: F811
    plan = await _plan(client, db_session, athlete)
    co.add(db_session, plan, same_today, same_today, NOW, kind="footing", minutes=45, origin="athlete")
    run = Activity(user_id=athlete.id, strava_activity_id=9, coros_activity_id=9, sport_type="Run", name="x",
                   start_date=NOW, distance=9000, moving_time=2820, elapsed_time=2820, total_elevation_gain=0,
                   average_speed=3.2, raw_data={"utc_offset": 0, "resource_state": 3})
    db_session.add(run)
    await db_session.flush()
    state = await co.sync(db_session, plan, athlete)
    assert any(r.activity_id == run.id for r in state.rows)
    await db_session.commit()
    _id, tokens = await _link(client, athlete)
    read, _ = await _tool(client, tokens["access_token"], "get_training_plan")
    done = [s for s in read["sessions"] if s["date"] == same_today.isoformat()]
    assert done and all(s["status"] == "non_communique" and "done_minutes" not in s for s in done)


async def test_health_needs_its_box_and_the_consent_and_is_coros_only(client, athlete, db_session):  # noqa: F811
    today = datetime.now(timezone.utc).date()
    for source, value in (("COROS", 55), ("Garmin", 66), ("Oura", 77), ("WHOOP", 88), ("Withings", 99)):
        db_session.add(HealthMetric(user_id=athlete.id, date=today - timedelta(days=1), metric="hrv", value=value,
                                    source=source))
    await db_session.flush()
    _id, plain = await _link(client, athlete)
    said, refused = await _tool(client, plain["access_token"], "get_health")
    assert refused and "did not share" in said
    _id, tokens = await _link(client, athlete, health="1")
    assert tokens["scope"] == "plan health"
    read, refused = await _tool(client, tokens["access_token"], "get_health")
    assert not refused and list(read["days"].values()) == [{"hrv_ms": 55.0}]
    # the consent withdrawn, and given again: the assistant's box went with it
    await health_consent.erase_health_data(db_session, athlete.id)
    await db_session.commit()
    db_session.expire_all()
    assert (await _tool(client, tokens["access_token"], "get_health"))[1]
    assert {g.scopes for g in (await db_session.scalars(select(McpGrant))).all()} == {"plan"}


async def test_reglages_lists_and_disconnects(client, athlete, other, db_session):  # noqa: F811
    _id, theirs = await _link(client, other)
    _id, tokens = await _link(client, athlete)
    login(client, athlete)
    html = (await client.get("/settings")).text
    assert mcp_grants.mcp_url() in html
    paths = re.findall(r'action="(/settings/assistants/\d+/disconnect)"', html)
    assert len(paths) == 1
    csrf = _field(html, "csrf_token")
    foreign = await db_session.scalar(select(McpGrant.id).where(McpGrant.user_id == other.id))
    await client.post(f"/settings/assistants/{foreign}/disconnect", data={"csrf_token": csrf})
    assert (await _rpc(client, theirs["access_token"], "tools/list")).status_code == 200
    assert (await client.post(paths[0], data={"csrf_token": "x"})).status_code == 403
    r = await client.post(paths[0], data={"csrf_token": csrf})
    assert r.headers["location"] == "/settings#assistants"
    assert (await _rpc(client, tokens["access_token"], "tools/list")).status_code == 401
    assert "Assistant déconnecté" in (await client.get("/settings")).text


async def test_upkeep_and_the_cap(client, athlete, db_session, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mcp_grants, "MAX_GRANTS", 2)
    kept = [await _link(client, athlete) for _ in range(3)]
    assert (await _rpc(client, kept[2][1]["access_token"], "tools/list")).status_code == 200
    assert len(await mcp_grants.active(db_session, athlete.id)) == 2
    old = (await mcp_grants.active(db_session, athlete.id))[0]
    old.refreshed_at = NOW - timedelta(days=61)
    login(client, athlete)
    await _code(client, kept[0][0])
    unused = await db_session.scalar(select(McpGrant).where(McpGrant.access_hash.is_(None)))
    unused.code_expires_at = NOW - timedelta(minutes=1)
    await db_session.flush()
    await mcp_grants.purge(db_session)
    assert await db_session.scalar(select(func.count(McpGrant.id))) == 1
    await mcp_grants.disconnect(db_session, athlete.id)
    assert await db_session.scalar(select(func.count(McpGrant.id))) == 0


async def test_switched_off_nothing_exists(client, athlete, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "MCP_ENABLED", False)
    login(client, athlete)
    for path in ("/.well-known/oauth-protected-resource", "/oauth/authorize", "/mcp"):
        assert (await client.get(path)).status_code == 404
    assert "mcp_settings" not in (html := (await client.get("/settings")).text) and 'id="assistants"' not in html
    assert 'id="assistants"' not in (await client.get("/privacy")).text


def test_what_each_tool_says_of_itself():
    for tool in mcp_tools.listing():
        assert tool["annotations"]["title"] and "readOnlyHint" in tool["annotations"]
        assert tool["annotations"]["readOnlyHint"] is tool["name"].startswith(("get_", "list_"))
        assert set(tool["inputSchema"]["required"]) <= set(tool["inputSchema"]["properties"])


async def test_the_privacy_policy_says_what_leaves_and_what_never_does(client):
    html = (await client.get("/privacy")).text
    section = html[html.index('id="assistants"'):html.index("</section>", html.index('id="assistants"'))]
    for words in ("Anthropic", "données de santé", "Garmin", "Strava", "COROS", "hors de l’Union", "Déconnecter"):
        assert words in section, words
    for path in ("/", "/methode"):  # the public pages still make no such claim
        assert "Claude" not in (await client.get(path)).text
