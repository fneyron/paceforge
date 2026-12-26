"""The MCP server (docs/mcp.md): Claude linked to an account through OAuth, its two protocol eras, what its tools read
and write, and what never goes to an assistant."""
import base64
import hashlib
import json
import re
import math
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from sqlalchemy import func, select

from app.config import settings
from app.connectors import base as connectors_base
from app.models.activity import Activity
from app.models.coaching import CoachingSession
from app.models.coros import CorosConnection
from app.models.health import HealthMetric
from app.models.mcp import McpGrant
from app.models.route import Route
from app.routers import mcp as routes
from app.routers.mobile import PhoneLimiter
from app.services import coros_data, health_consent, mcp_grants, mcp_tools, sante, strava_activities
from app.services import coaching as co
from app.services.activity_sources import watch_copy
from app.services.health import HRV_METHOD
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
    grant = await db_session.scalar(select(McpGrant).where(McpGrant.user_id == athlete.id))
    grant.scopes = "plan all"  # a link whose page only spoke of the sessions added
    await db_session.commit()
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
                 {"date": tomorrow, "kind": "quality", "blocks": [{**block, "effort_s": 3}]},
                 {"date": tomorrow, "kind": "quality", "blocks": [block] * 25},
                 # a distance without a pace nor a time, both, a time without a distance, a pace out of range
                 {"date": tomorrow, "kind": "quality", "blocks": [{"repetitions": 5, "distance_m": 400,
                                                                   "intensity": "fast"}]},
                 {"date": tomorrow, "kind": "quality", "blocks": [{"repetitions": 5, "distance_m": 400, "time_s": 80,
                                                                   "pace_s_per_km": 200, "intensity": "fast"}]},
                 {"date": tomorrow, "kind": "quality", "blocks": [{**block, "time_s": 80}]},
                 {"date": tomorrow, "kind": "quality", "blocks": [{**block, "pace_s_per_km": 60}]},
                 {"date": tomorrow, "kind": "quality", "blocks": [{**block, "efforts": [block]}]},
                 {"date": tomorrow, "kind": "quality", "sport": "cycling",
                  "blocks": [{"repetitions": 5, "distance_m": 400, "time_s": 80, "intensity": "fast"}]},
                 {"date": tomorrow, "kind": "hills", "blocks": [{**block, "pace_s_per_km": 240}]},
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


async def _as_before(db, scopes):
    """The links as the page of the first hours made them: COROS's health only."""
    for grant in (await db.scalars(select(McpGrant))).all():
        grant.scopes = scopes
    await db.commit()


async def test_strava_garmin_and_wahoo_stay_out(client, athlete, db_session):  # noqa: F811
    hours = iter(range(24, 200, 3))  # one outing each

    def run(name, **ids):
        raw = ids.pop("raw_data", {})
        start = NOW - timedelta(hours=next(hours))
        a = Activity(user_id=athlete.id, sport_type="Run", name=name, start_date=start, distance=8000,
                     moving_time=2400, elapsed_time=2400, total_elevation_gain=20, raw_data=raw,
                     splits_metric=[{"distance": 1000, "moving_time": 300}], **ids)
        db_session.add(a)
        return a

    kept = [run("Footing COROS", coros_activity_id=1), run("Polar", polar_activity_id="2")]
    closed = [run("wahoo", wahoo_activity_id=2), run("coros et wahoo", wahoo_activity_id=3, coros_activity_id=30),
              run("garmin", garmin_activity_id=3), run("les deux", garmin_activity_id=4, coros_activity_id=5)]
    out = [run("Nom Strava", coros_activity_id=2, strava_activity_id=12),
           run("effacée sur Strava", coros_activity_id=8, raw_data={"resource_state": 3}),
           run("strava", strava_activity_id=13), run("strava et garmin", strava_activity_id=14, garmin_activity_id=9)]
    copied = run("Nom Strava", coros_activity_id=20, strava_activity_id=15,
                 watch_json=watch_copy("coros", {"sport_type": "TrailRun", "distance": 7777.0, "moving_time": 2222,
                                                 "start_date": NOW - timedelta(hours=100, minutes=30)}))
    await db_session.flush()
    _id, tokens = await _link(client, athlete)
    read, _ = await _tool(client, tokens["access_token"], "list_activities", sport="running")
    assert {a["id"] for a in read["activities"]} == {a.id for a in (*kept, copied)}
    twin = next(a for a in read["activities"] if a["id"] == copied.id)  # the watch's values, none of the row's
    assert (twin["distance_m"], twin["moving_time_s"]) == (7777.0, 2222) and "sources" not in twin
    assert "elevation_gain_m" not in twin
    alone, _ = await _tool(client, tokens["access_token"], "get_activity", activity_id=copied.id)
    assert alone == twin
    assert "Nom Strava" not in json.dumps(read) and "strava" not in json.dumps(read["activities"])
    one, refused = await _tool(client, tokens["access_token"], "get_activity", activity_id=kept[0].id)
    assert not refused and one["kilometres"][0]["moving_time_s"] == 300
    for hidden in [a.id for a in (*out, *closed)]:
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
    # (some weekdays, the plan has a session of its own that day, still to do)
    done = [s for s in read["sessions"] if s["date"] == same_today.isoformat() and s["status"] != "planned"]
    assert done and all(s["status"] == "non_communique" and "done_minutes" not in s for s in done)
    run.watch_json = watch_copy("coros", {"sport_type": "Run", "distance": 8900.0, "moving_time": 2700,
                                          "start_date": NOW})
    await db_session.commit()
    read, _ = await _tool(client, tokens["access_token"], "get_training_plan")
    done = [s for s in read["sessions"] if s["date"] == same_today.isoformat()]
    assert [s["done_minutes"] for s in done if s["status"] == "done"] == [45]  # the watch's, not Strava's 47


async def test_the_watch_s_copy_outlives_strava_taking_the_row(db_session, athlete):  # noqa: F811
    def session(**more):
        return {"sport_type": "Run", "start_date": NOW, "distance": 8000.0, "moving_time": 2400, "elapsed_time": 2500,
                **more}

    row = Activity(user_id=athlete.id, coros_activity_id=5, name="COROS", total_elevation_gain=30, raw_data={},
                   **session())
    db_session.add(row)
    await db_session.flush()
    data = {"id": 99, "name": "Strava", "sport_type": "Run", "start_date": NOW.isoformat(), "distance": 8100.0,
            "moving_time": 2350, "elapsed_time": 2500, "total_elevation_gain": 44, "resource_state": 2}
    await strava_activities.save_new(db_session, athlete, data)
    await db_session.flush()
    assert (row.strava_activity_id, row.distance) == (99, 8100.0)
    assert (row.watch_json["source"], row.watch_json["distance"], row.watch_json["total_elevation_gain"]) \
        == ("coros", 8000.0, 30)
    # Strava first: the watch's next sync gives the copy; its data erased, the copy goes
    late = Activity(user_id=athlete.id, strava_activity_id=100, name="s", total_elevation_gain=1,
                    raw_data={"resource_state": 3}, **session(start_date=NOW - timedelta(days=2)))
    db_session.add(late)
    await db_session.flush()
    outcome, _row = await connectors_base.import_activity(db_session, athlete.id, "coros", {
        "coros_activity_id": 6, "name": "c", "total_elevation_gain": 3, "raw_data": {},
        **session(start_date=NOW - timedelta(days=2), distance=8050.0)})
    assert outcome == "linked" and late.watch_json["distance"] == 8050.0
    await coros_data.erase(db_session, athlete.id, force=True)
    assert row.watch_json is None and late.watch_json is None


async def test_the_computed_values_hold_nothing_of_strava_nor_oura(client, athlete, db_session):  # noqa: F811
    today = datetime.now(timezone.utc).date()
    for i in range(40):
        for source, hrv in (("COROS", 60 + i % 5), ("Oura", 20)):
            for metric, value in (("hrv", hrv), ("hr_night", 50 + i % 3), ("sleep", 27000)):
                db_session.add(HealthMetric(user_id=athlete.id, date=today - timedelta(days=i), metric=metric,
                                            value=value, source=source,
                                            details={"method": HRV_METHOD, "n": 90} if metric == "hrv" else None))
    route = Route(user_id=athlete.id, name="Trail", total_distance_km=30, total_elevation_gain=1000,
                  total_elevation_loss=1000, race_date=(today + timedelta(days=30)).isoformat(), target_time_s=12000)
    db_session.add_all([route, Activity(user_id=athlete.id, coros_activity_id=1, sport_type="Run", name="c",
                                        start_date=NOW - timedelta(days=2), distance=9000, moving_time=3000,
                                        elapsed_time=3000, total_elevation_gain=0, raw_data={})])
    await db_session.flush()
    route_id, uid = route.id, athlete.id
    _id, tokens = await _link(client, athlete, health="1")
    token = tokens["access_token"]
    await db_session.commit()
    seen = []
    whole = sante._compute

    def spy(nights, sessions, *args, **more):
        seen.append(([n.hrv for n in nights.values()] if isinstance(nights, dict) else nights, len(sessions)))
        return whole(nights, sessions, *args, **more)

    sante._compute = spy
    try:
        form, refused = await _tool(client, token, "get_recovery")
        assert not refused, form
        assert "sources" not in form and form["hrv"]["last"].startswith(("6", "7"))
        assert "Strava" not in form["training_against_usual_week"]
        races, _ = await _tool(client, token, "list_races")
        assert [r["id"] for r in races["races"]] == [route_id]
        race, refused = await _tool(client, token, "get_race", race_id=route_id)
        assert not refused and "predicted_times" not in race and race["objective_s"] == 12000
        db_session.add(Activity(user_id=uid, strava_activity_id=1, sport_type="Run", name="s",
                                start_date=NOW - timedelta(days=3), distance=9000, moving_time=3000, elapsed_time=3000,
                                total_elevation_gain=0, raw_data={"resource_state": 3}))
        await db_session.commit()
        form, _ = await _tool(client, token, "get_recovery")
        assert "their rules" in form["training_against_usual_week"]
    finally:
        sante._compute = whole
    assert [n for _nights, n in seen] == [1, 1]  # Strava's session never entered
    race, _ = await _tool(client, token, "get_race", race_id=route_id)
    assert "their rules" in race["predicted_times"] and race["objective_s"] == 12000
    said, refused = await _tool(client, token, "get_running_form")
    assert refused and "their rules" in said
    assert (await _tool(client, token, "get_race", race_id=route_id + 999))[1]
    # once the tool has answered, the session reads everything again
    assert await db_session.scalar(select(func.count(Activity.id)).where(Activity.user_id == uid)) == 2
    await _as_before(db_session, "plan health")
    assert (await _tool(client, token, "get_recovery"))[1]


async def test_health_needs_its_box_and_the_consent_and_leaves_oura_out(client, athlete, db_session):  # noqa: F811
    today = datetime.now(timezone.utc).date()
    for source, value in (("COROS", 55), ("Garmin", 66), ("Oura", 77), ("WHOOP", 88), ("Withings", 99)):
        db_session.add(HealthMetric(user_id=athlete.id, date=today - timedelta(days=1), metric="hrv", value=value,
                                    source=source, details={"method": HRV_METHOD, "n": 90}))
    for back, metric, source, value in ((2, "hrv", "COROS", 50), (2, "weight", "Withings", 70), (2, "weight", "COROS", 0),
                                        (3, "hr_night", "WHOOP", 48), (3, "hr_night", "Garmin", 44),
                                        (4, "hr_night", "COROS", 250)):  # an HRV without its method, impossible values
        db_session.add(HealthMetric(user_id=athlete.id, date=today - timedelta(days=back), metric=metric, value=value,
                                    source=source))
    await db_session.flush()
    _id, plain = await _link(client, athlete)
    said, refused = await _tool(client, plain["access_token"], "get_health")
    assert refused and "did not share" in said
    _id, tokens = await _link(client, athlete, health="1")
    assert tokens["scope"] == "plan all manage polar health"
    read, refused = await _tool(client, tokens["access_token"], "get_health")
    assert not refused
    days = [read["days"][(today - timedelta(days=i)).isoformat()] for i in (1, 2, 3)]
    # one value a day among the sources allowed: a night is the app's merge of them, the rest one device's
    assert [[(r["metric"], r["value"]) for r in rows] for rows in days] == [
        [("hrv", 68.6)], [("weight", 70.0)], [("hr_night", 48.0)]]  # COROS, WHOOP and Withings merged; no device named
    assert "source" not in json.dumps(read["days"])
    # the consent withdrawn, and given again: the assistant's box went with it
    await health_consent.erase_health_data(db_session, athlete.id)
    await db_session.commit()
    db_session.expire_all()
    assert (await _tool(client, tokens["access_token"], "get_health"))[1]
    left = {g.scopes for g in (await db_session.scalars(select(McpGrant))).all()}
    assert left == {"plan all manage polar", "plan all manage"}


async def test_the_intensity_and_the_pace_are_the_app_s(client, athlete, db_session, same_today):  # noqa: F811
    await _plan(client, db_session, athlete)
    _id, tokens = await _link(client, athlete)
    token, day = tokens["access_token"], (same_today + timedelta(days=2)).isoformat()
    out, refused = await _tool(client, token, "add_session", date=day, kind="easy", minutes=50, intensity="very_easy",
                               pace_s_per_km=345)
    assert not refused, out
    assert (out["session"]["intensity"], out["session"]["target_pace_s_per_km"]) == ("very_easy", [345, 345])
    row = await db_session.get(CoachingSession, out["session"]["id"])
    assert row.structure["cible"] == {"pace": [345, 345]}  # what « Prévu » and the watch read
    sid = out["session"]["id"]
    out, refused = await _tool(client, token, "update_session", session_id=sid, pace_s_per_km=0)
    assert not refused and "target_pace_s_per_km" not in out["session"]
    out, refused = await _tool(client, token, "update_session", session_id=sid, kind="quality", intensity="fast")
    assert not refused and (out["session"]["kind"], out["session"]["intensity"]) == ("quality", "fast")
    for more, why in (({"kind": "long", "intensity": "fast"}, "one of easy, very_easy"),
                      ({"kind": "hills", "pace_s_per_km": 300}, "not for hills"), ({"pace_s_per_km": 60}, "from 150"),
                      ({"kind": "easy", "intensity": "threshold", "minutes": 90}, "une heure au plus"),
                      ({"intensity": "fast", "blocks": [{"repetitions": 3, "effort_s": 60, "intensity": "fast"}]},
                       "With blocks")):
        said, refused = await _tool(client, token, "update_session", session_id=sid, **more)
        assert refused and why in said, said
    said, refused = await _tool(client, token, "add_session", date=day, kind="easy", minutes=60, sport="cycling",
                                pace_s_per_km=300)
    assert refused and "cycling" in said


async def test_one_line_per_outing_and_no_impossible_value(client, athlete, db_session):  # noqa: F811
    def run(hours, distance=10_000, moving=3000, hr=150, **ids):
        a = Activity(user_id=athlete.id, sport_type="Run", name="x", start_date=NOW - timedelta(hours=hours),
                     distance=distance, moving_time=moving, elapsed_time=moving, total_elevation_gain=0,
                     average_heartrate=hr, average_speed=distance / moving, raw_data={}, **ids)
        db_session.add(a)
        return a

    kept, double = run(30, coros_activity_id=1), run(30, distance=10_300, hr=None, polar_activity_id="1")
    run(50, distance=200, moving=60, coros_activity_id=2)  # a false start
    odd = run(60, distance=30_000, moving=1800, hr=250, coros_activity_id=3)
    run(30, strava_activity_id=5)  # the phone's recording of the first: nothing is missing
    await db_session.flush()
    _id, tokens = await _link(client, athlete)
    read, _ = await _tool(client, tokens["access_token"], "list_activities")
    assert [a["id"] for a in read["activities"]] == [kept.id, odd.id] and double.id and read["complete"]
    assert read["activities"][0]["average_pace_s_per_km"] == 300 and "elevation_gain_m" not in read["activities"][0]
    assert not {"average_pace_s_per_km", "average_speed_mps", "average_heartrate_bpm"} & read["activities"][1].keys()
    run(90, strava_activity_id=6)
    await db_session.commit()
    read, _ = await _tool(client, tokens["access_token"], "list_activities")
    assert not read["complete"] and len(read["activities"]) == 2


async def test_the_context_says_what_a_session_needs(client, athlete, db_session, same_today):  # noqa: F811
    _id, tokens = await _link(client, athlete)
    token = tokens["access_token"]
    assert (await _tool(client, token, "get_training_context"))[1]  # no plan yet
    await db_session.refresh(athlete)
    plan = await _plan(client, db_session, athlete)
    plan.fixed = {**(plan.fixed or {}), "off": [(same_today + timedelta(days=4)).isoformat()]}
    noon = datetime.combine(same_today, datetime.min.time(), timezone.utc) + timedelta(hours=10)
    laps = [{"moving_time": 180, "distance": 800.0, "average_heartrate": 177.0 + i % 2, "max_heartrate": 180.0}
            for i in range(8)]
    for i, peak in ((2, 186), (9, 184)):  # COROS's own copy: two hard runs show the maximum
        db_session.add(Activity(
            user_id=athlete.id, strava_activity_id=50 + i, coros_activity_id=50 + i, sport_type="Run", name="Nom Strava",
            start_date=noon - timedelta(days=i), distance=9999, moving_time=1999, elapsed_time=1999,
            total_elevation_gain=99, max_heartrate=222, laps=[{"moving_time": 77, "distance": 77}] * 3,
            raw_data={"resource_state": 3, "utc_offset": 0}, watch_json={**watch_copy("coros", {
                "sport_type": "Run", "distance": 6400.0, "moving_time": 1440, "average_heartrate": 171.0,
                "max_heartrate": peak, "start_date": noon - timedelta(days=i)}), "laps": laps}))
    await db_session.commit()
    got, refused = await _tool(client, token, "get_training_context")
    assert not refused, got
    assert got["race"] is None and got["plan"]["weeks"][0]["phase"] and got["missing"] == []
    assert got["plan"]["unavailable_days"] == [(same_today + timedelta(days=4)).isoformat()]
    heart = got["references"]["heart_rate"]
    assert (heart["maximum_bpm"], heart["maximum_is"]) == (185, "seen on their hard runs")
    assert set(heart["bpm_by_intensity"]) == {"very_easy", "easy", "threshold", "fast"}
    assert "Do not invent one" in got["references"]["paces"]["missing"]
    first = got["activities_last_28_days"][0]
    assert (first["average_pace_s_per_km"], len(first["laps"]), first["laps"][0]["pace_s_per_km"]) == (225, 8, 225)
    assert all(w["complete"] for w in got["weekly_load"]) \
        and sum(w.get("running", {}).get("minutes", 0) for w in got["weekly_load"]) == 48
    assert got["sessions"] and all("intensity" in s for s in got["sessions"]
                                   if s["status"] == "planned" and s["kind"] != "race")
    assert "did not share" in got["recovery"]["missing"]
    told = re.sub(r'"\w*id": \d+', "", json.dumps(got))  # a row's id may hold any digits (PostgreSQL's sequences go on)
    assert "Nom Strava" not in told and "9999" not in told and "222" not in told and '"time_s": 77' not in told
    # COROS's own estimate, read with its sync: the paces and the heart rate at the threshold are deduced from it
    link = CorosConnection(user_id=athlete.id, issuer="i", client_id="c", access_token_encrypted=b"x",
                           resource_url="https://x", token_endpoint="https://x",
                           fitness_json={"threshold_pace": 200, "threshold_hr": 160, "races": {"5km": 954},
                                         "read_on": same_today.isoformat()})
    db_session.add(link)
    await db_session.commit()
    refs = (await _tool(client, token, "get_training_context"))[0]["references"]
    assert refs["paces"]["s_per_km"] == {"easy_not_faster_than": 231, "threshold": [196, 204],
                                         "predicted_5km_race": 191}
    assert "the watch estimates" in refs["paces"]["from"] and refs["heart_rate"]["threshold_bpm_estimated_by_watch"] == 160
    link.fitness_json = {**link.fitness_json, "read_on": (same_today - timedelta(days=40)).isoformat()}
    await db_session.commit()
    assert "missing" in (await _tool(client, token, "get_training_context"))[0]["references"]["paces"]
    # an outing only Strava has: said to be missing, never shown; the athlete's typed maximum goes first
    db_session.add(Activity(user_id=athlete.id, strava_activity_id=70, sport_type="Run", name="Nom Strava",
                            start_date=noon - timedelta(days=4), distance=12345, moving_time=4000, elapsed_time=4000,
                            total_elevation_gain=0, raw_data={"resource_state": 3, "utc_offset": 0}))
    athlete.max_heart_rate = 190
    await db_session.commit()
    got, _ = await _tool(client, token, "get_training_context")
    assert "real load is higher" in got["missing"][0] and not all(w["complete"] for w in got["weekly_load"])
    assert got["references"]["heart_rate"]["maximum_is"] == "typed by the athlete" and "12345" not in json.dumps(got)


async def test_an_age_based_maximum_is_never_told(client, athlete, db_session, same_today):  # noqa: F811
    await _plan(client, db_session, athlete)
    athlete.birth_date = same_today - timedelta(days=365 * 40)
    await db_session.commit()
    _id, tokens = await _link(client, athlete)
    got, _ = await _tool(client, tokens["access_token"], "get_training_context")
    assert set(got["references"]["heart_rate"]) == {"missing"}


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
        assert len(tool["name"]) <= 64 and tool["inputSchema"]["additionalProperties"] is False
        assert set(tool["inputSchema"]["required"]) <= set(tool["inputSchema"]["properties"])


async def test_the_privacy_policy_says_what_leaves_and_what_never_does(client):
    html = (await client.get("/privacy")).text
    section = html[html.index('id="assistants"'):html.index("</section>", html.index('id="assistants"'))]
    for words in ("Anthropic", "données de santé", "Garmin", "Strava", "COROS", "hors de l’Union", "Déconnecter"):
        assert words in section, words
    for path in ("/", "/methode"):  # the public pages still make no such claim
        assert "Claude" not in (await client.get(path)).text


async def test_polar_nights_go_only_with_a_link_whose_page_named_them(client, athlete, db_session):  # noqa: F811
    day = datetime.now(timezone.utc).date() - timedelta(days=1)
    db_session.add(HealthMetric(user_id=athlete.id, date=day, metric="hrv", value=44, source="Polar",
                                details={"method": HRV_METHOD, "n": 40}))
    await db_session.flush()
    _id, tokens = await _link(client, athlete, health="1")
    read, _ = await _tool(client, tokens["access_token"], "get_health")
    assert [r["value"] for r in read["days"][day.isoformat()]] == [44.0]
    await _as_before(db_session, "plan all health")  # a link made before 23 Dec 2026's page named Polar's nights
    read, refused = await _tool(client, tokens["access_token"], "get_health")
    assert not refused and not read["days"].get(day.isoformat())


async def test_each_connector_s_paragraph_says_what_claude_receives(client, monkeypatch):
    from app.routers import auth

    monkeypatch.setitem(auth.templates.env.globals, "official_connectors_active",
                        lambda: ["garmin", "polar", "oura", "whoop", "withings"])

    async def paragraphs():
        html = (await client.get("/privacy")).text
        return {name: next(line for line in html.split("\n") if line.startswith(f"<li><strong>{name}"))
                for name in ("Garmin", "Polar", "Oura", "WHOOP", "Withings")}

    on = await paragraphs()
    assert {name for name, text in on.items() if "Claude les reçoit aussi" in text} == {"Polar", "WHOOP", "Withings"}
    assert "ni partagées" not in on["WHOOP"] + on["Withings"]
    monkeypatch.setattr(settings, "MCP_ENABLED", False)
    off = await paragraphs()
    assert "Claude les reçoit" not in "".join(off.values()) and "ni partagées" in off["WHOOP"]


async def test_the_training_load_reads_the_watch_s_copies(client, athlete, db_session, same_today):  # noqa: F811
    """Owner, 24 Dec 2026 (« Met en place »): the load comes from PaceForge, Strava's own values never in it."""
    _id, tokens = await _link(client, athlete)
    token = tokens["access_token"]
    assert (await _tool(client, token, "get_training_load"))[1]  # nothing recorded yet
    await db_session.refresh(athlete)
    noon = datetime.combine(same_today, datetime.min.time(), timezone.utc) + timedelta(hours=10)

    def run(i, days, minutes, copied=True, sport="Run"):
        start = noon - timedelta(days=days)
        return Activity(
            user_id=athlete.id, strava_activity_id=900 + i, coros_activity_id=900 + i if copied else None,
            sport_type=sport, name="Nom Strava", start_date=start, distance=9000, moving_time=99999 if copied else
            minutes * 60, elapsed_time=99999 if copied else minutes * 60, average_heartrate=199,
            raw_data={"resource_state": 3, "utc_offset": 0}, watch_json=watch_copy("coros", {
                "sport_type": sport, "distance": minutes * 200.0, "moving_time": minutes * 60,
                "average_heartrate": 140.0, "start_date": start}) if copied else None)

    db_session.add_all([run(k, 1 + 7 * k, 30 if k == 0 else 60) for k in range(12)])  # this week: half a usual one
    await db_session.commit()
    got, refused = await _tool(client, token, "get_training_load")
    assert not refused, got
    last = got["last_7_days"]
    assert (last["minutes"], last["outings"], last["complete"]) == (30, 1, True)
    week = got["against_usual_week"]
    assert (week["percent"], week["word"], week["usual_weeks_percent"], week["usual_weeks_complete"]) == (
        50, "less than any usual week", [100, 100], True)
    assert got["daily_average"]["recent_7_days"] < got["daily_average"]["usual_42_days"]
    assert len(got["daily_load"]) == 4 and got["missing"] == []
    assert (await _tool(client, token, "get_running_form"))[1]  # what cannot leave out Strava's rows stays closed

    await db_session.refresh(athlete)
    db_session.add(run(20, 2, 5, copied=False, sport="Yoga"))  # little is missing: said, still compared
    await db_session.commit()
    got, _ = await _tool(client, token, "get_training_load")
    assert got["against_usual_week"]["percent"] == 50 and not got["last_7_days"]["complete"] and got["missing"]

    db_session.add(run(21, 3, 90, copied=False))  # most of the week is missing: no comparison
    await db_session.commit()
    got, _ = await _tool(client, token, "get_training_load")
    assert "against_usual_week" not in got and "daily_average" not in got and "not compared" in got["missing"][0]
    assert "Nom Strava" not in json.dumps(got)


async def test_the_second_address_is_the_same_server(client, athlete):  # noqa: F811
    """What Claude reads anew when it keeps the first address's old list of tools."""
    r = await client.post("/mcp/2", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    pointer = re.search(r'resource_metadata="([^"]+)"', r.headers["www-authenticate"])[1]
    resource = (await client.get(urlsplit(pointer).path)).json()["resource"]
    assert r.status_code == 401 and resource == settings.BASE_URL.rstrip("/") + "/mcp/2"
    assert (await client.get("/mcp/2")).status_code == 405
    login(client, athlete)
    client_id = (await _register(client)).json()["client_id"]
    assert (await client.get(f"/oauth/authorize?{_query(client_id, resource=resource)}")).status_code == 200
    r = await client.get(f"/oauth/authorize?{_query(client_id, resource=resource + '/3')}")
    assert r.status_code == 302 and "invalid_target" in r.headers["location"]
    _id, tokens = await _link(client, athlete)
    r = await client.post("/mcp/2", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                          headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert {"create_race", "update_plan"} <= {t["name"] for t in r.json()["result"]["tools"]}


async def test_a_club_session_is_written_as_the_coach_wrote_it(client, athlete, db_session, same_today):  # noqa: F811
    """Owner, 26 Dec 2026: his club's Wednesday sessions had to be written as times (« 8 × 2'30 soutenu »). An effort
    is now a distance or a time with its own pace, and a repetition may chain several."""
    _id, tokens = await _link(client, athlete)
    await _plan(client, db_session, athlete)
    token = tokens["access_token"]
    await _tool(client, token, "get_training_plan")
    day = lambda n: (same_today + timedelta(days=n)).isoformat()  # noqa: E731
    fast, steady = {"intensity": "fast"}, {"intensity": "threshold"}
    said, refused = await _tool(client, token, "add_session", date=day(1), kind="quality", name="Club 13/01",
                                warmup_minutes=20, cooldown_minutes=10, blocks=[{"repetitions": 8, "efforts": [
                                    {"distance_m": 150, "time_s": 24, **fast},
                                    {"distance_m": 600, "time_s": 120, "recovery_s": 90, **steady}]}])
    assert not refused, said
    assert said["session"]["content"] == "8 × (150 m en 24 s + 600 m en 2:00), récup 1 min 30"
    assert said["session"]["planned_minutes"] == 20 + 10 + math.ceil((8 * 144 + 7 * 90) / 60)
    pair = [{"effort_s": 90, "pace_s_per_km": 197, **steady}, {"effort_s": 60, "pace_s_per_km": 207, **steady}]
    said, refused = await _tool(client, token, "add_session", date=day(2), kind="quality", rest_between_blocks_s=150,
                                blocks=[{"repetitions": 6, "efforts": pair}] * 2)
    assert not refused, said
    assert said["session"]["content"] == ("6 × (1 min 30 à 3:17/km + 1 min à 3:27/km) + récup 2 min 30 + "
                                          "6 × (1 min 30 à 3:17/km + 1 min à 3:27/km)")
    said, refused = await _tool(client, token, "add_session", date=day(3), kind="quality", blocks=[
        {"repetitions": 1, "distance_m": 1000, "time_s": 191, "recovery_s": 120, **fast},
        {"repetitions": 3, "distance_m": 1200, "pace_s_per_km": 200, "recovery_s": 120, **steady},
        {"repetitions": 1, "distance_m": 1000, "time_s": 191, **fast}])
    assert not refused, said
    assert said["session"]["content"] == ("1000 m en 3:11 + récup 3 min + 3 × 1200 m en 4:00, récup 2 min + "
                                          "récup 3 min + 1000 m en 3:11")
    steps = [15, 30, 45, 60, 90, 60, 45, 30, 15]
    said, refused = await _tool(client, token, "add_session", date=day(4), kind="quality", blocks=[
        {"repetitions": 2, "efforts": [{"effort_s": s, "recovery_s": s, "pace_s_per_km": 160 + s // 4, **fast}
                                       for s in steps]}])
    assert not refused, said
    assert said["session"]["content"].startswith("2 × (15 s à 2:43/km, récup 15 s + 30 s à 2:47/km, récup 30 s + ")
    row = await db_session.get(CoachingSession, said["session"]["id"])
    bloc = next(s for s in row.structure["steps"] if s["t"] == "bloc")
    assert len(bloc["parts"]) == 9 and bloc["recup"] == 0.25 and bloc["effort"] == (390 + 375) / 60


async def test_the_nights_are_merged_as_in_the_app_on_the_open_sources_alone(client, athlete, db_session):  # noqa: F811
    """Owner, 2026-12-26: « Tu n'as pas nettoyé normalisé et uniformisé les données ? Il faut le faire »."""
    today = datetime.now(timezone.utc).date()
    det = {"method": HRV_METHOD, "n": 90}
    for back in range(1, 15):  # COROS reads 60, WHOOP 10 % lower the same nights; Garmin's 90 must never weigh
        for source, value in (("COROS", 60), ("WHOOP", 54), ("Garmin", 90)):
            if source == "WHOOP" and back == 1:
                continue
            db_session.add(HealthMetric(user_id=athlete.id, date=today - timedelta(days=back), metric="hrv",
                                        value=value, source=source, details=det))
    await db_session.flush()
    _id, tokens = await _link(client, athlete, health="1")
    read, refused = await _tool(client, tokens["access_token"], "get_health",
                                **{"from": (today - timedelta(days=3)).isoformat()})
    assert not refused
    both, alone = (read["days"][(today - timedelta(days=i)).isoformat()][0] for i in (2, 1))
    assert 54 < both["value"] <= 60 and abs(alone["value"] - both["value"]) < 1.5 and "COROS" not in json.dumps(read["days"])


async def test_every_source_goes_as_paceforge_s_own_when_the_owner_opens_them(client, athlete, db_session, monkeypatch):  # noqa: F811
    """Owner, 2026-12-26: « Si tu peux tout ouvrir car la source est paceforge si autre chose apparaît c'est que tu
    t'es trompé », « On ne veut pas ces infos en sortie »."""
    monkeypatch.setattr(settings, "MCP_ALL_SOURCES", True)
    today = datetime.now(timezone.utc).date()
    ids = [{"coros_activity_id": 1}, {"strava_activity_id": 2}, {"garmin_activity_id": 3}, {"wahoo_activity_id": 4},
           {"strava_activity_id": 5, "coros_activity_id": 5, "raw_data": {"resource_state": 3},
            "watch_json": watch_copy("coros", {"sport_type": "Run", "distance": 7777.0, "moving_time": 2222,
                                               "start_date": NOW - timedelta(hours=124)})}]
    rows = [Activity(user_id=athlete.id, sport_type="Run", name="Zwift - Ride" if i == 0 else "AA #5", start_date=NOW - timedelta(hours=24 + 25 * i),
                     distance=8000 + i, moving_time=2400, elapsed_time=2400, total_elevation_gain=20,
                     **{"raw_data": {}, **more}) for i, more in enumerate(ids)]
    db_session.add_all(rows)
    for source, value in (("COROS", 60), ("Garmin", 60), ("Oura", 60)):
        db_session.add(HealthMetric(user_id=athlete.id, date=today - timedelta(days=1), metric="hr_night", value=value,
                                    source=source))
    db_session.add(HealthMetric(user_id=athlete.id, date=today - timedelta(days=2), metric="hr_night", value=47,
                                source="Oura"))
    await db_session.flush()
    monkeypatch.setattr(settings, "MCP_ALL_SOURCES", False)
    _id, before = await _link(client, athlete, health="1")  # a link made on the page that left the four out
    grant_id = (await db_session.scalars(select(McpGrant.id).where(McpGrant.user_id == athlete.id))).one()
    monkeypatch.setattr(settings, "MCP_ALL_SOURCES", True)
    read, _ = await _tool(client, before["access_token"], "list_activities")
    assert {a["id"] for a in read["activities"]} == {rows[0].id, rows[4].id} and "Strava" in read["note"]
    login(client, athlete)
    assert "quel que soit l’appareil ou l’application d’où elles viennent" in (await client.get("/settings")).text  # « Autoriser » says what it opens
    client.cookies.clear()
    await mcp_grants.allow(db_session, athlete.id, grant_id)
    await db_session.commit()
    read, _ = await _tool(client, before["access_token"], "list_activities")
    assert len(read["activities"]) == 5
    _id, tokens = await _link(client, athlete, health="1")
    assert tokens["scope"].split()[-1] == "full"
    token = tokens["access_token"]
    read, _ = await _tool(client, token, "list_activities")
    assert {a["id"] for a in read["activities"]} == {a.id for a in rows} and read["complete"] and not read["note"]
    assert {a["distance_m"] for a in read["activities"]} == {8000.0 + i for i in range(5)}  # the row, not a copy
    for row in rows:
        one, refused = await _tool(client, token, "get_activity", activity_id=row.id)
        assert not refused and one["kilometres"] is not None
    health, _ = await _tool(client, token, "get_health")
    nights = {d: [(r["metric"], r["value"]) for r in v] for d, v in health["days"].items()}
    assert nights[(today - timedelta(days=2)).isoformat()] == [("hr_night", 47.0)]  # Oura's alone
    assert nights[(today - timedelta(days=1)).isoformat()] == [("hr_night", 60.0)]
    told = json.dumps([read, health, (await _tool(client, token, "get_training_load"))[0]]).lower()
    assert "zwift" not in told and "aa #5" in told  # a title that names an app goes without it
    for word in ("source", "attribution", "strava", "garmin", "wahoo", "oura", "coros", "whoop", "polar"):
        assert word not in told, word
    for path in ("/privacy",):
        assert "Tout lui arrive comme des données de PaceForge" in (await client.get(path)).text
