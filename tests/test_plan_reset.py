"""« Revenir aux estimations » on the race page (owner, 4 Dec 2026: « il faudrait pouvoir simplement réinitialiser aux
estimations si possible »): what he set in place of an estimate (objective, pinned times, stops, the plan's settings)
put back in one request, only by the route's owner, from this site; what only he can answer left as it is; the
action shown only when something is set, its sentence naming only that; every reader of the plan on the estimate
afterwards."""

import json
import re

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_current_user
from app.models.route import Route, RouteCheckpoint
from app.models.user import User
from app.routers.simulator import OWN_LABELS, race_times, reset_sentence
from tests.test_race_plan_services import CPS, _course

JSON = {"Accept": "application/json"}


@pytest.fixture
async def as_user(client: AsyncClient, test_user: User, db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    client._transport.app.dependency_overrides[get_current_user] = lambda: test_user  # type: ignore[attr-defined]
    return client


def _own_cps():
    """CPS with a pinned time at « Col » and his own stop at « Village »."""
    cps = [dict(cp) for cp in CPS]
    cps[1]["target_s"] = 3 * 3600
    cps[2]["stop_s"] = 20 * 60
    return cps


async def _create(client: AsyncClient, cps=None, objective=True, stop_minutes=None) -> int:
    data = {
        "course_json": _course().model_dump_json(), "checkpoints_json": json.dumps(cps if cps is not None else CPS),
        "name": "Jeju test", "race_date": "2027-10-02", "start_hour": 7, "start_minute": 30, "sport_type": "trail",
        "target_v": "2",
    }
    if objective:
        data["target_time_s"] = 5 * 3600 + 17 * 60
    if stop_minutes is not None:
        data["stop_minutes"] = stop_minutes
    r = await client.post("/api/simulator/routes", data=data)
    assert r.status_code == 200, r.text
    return r.json()["id"]


async def _own_everything(client: AsyncClient, route_id: int) -> None:
    r = await client.post(f"/api/simulator/routes/{route_id}/scenarios",
                          data={"scenario_v": "2", "scenario_fast_pct": "7", "scenario_safe_pct": "15", "switch_km": "10"})
    assert r.status_code == 204
    assert (await client.post(f"/api/simulator/routes/{route_id}/params", data={"hr_cap_climb": "158"})).status_code == 204


async def _route(db: AsyncSession, route_id: int) -> tuple[Route, list[RouteCheckpoint]]:
    route = (await db.execute(select(Route).where(Route.id == route_id).execution_options(populate_existing=True))).scalar_one()
    cps = list((await db.execute(select(RouteCheckpoint).where(RouteCheckpoint.route_id == route_id)
                                 .order_by(RouteCheckpoint.distance_km).execution_options(populate_existing=True))).scalars())
    return route, cps


def _reset_forms(html: str) -> dict:
    """The beside-the-hero and menu forms: shown or hidden."""
    out = {}
    for fid in ("own-reset-hero", "own-reset-menu"):
        m = re.search(r'<form method="post" action="[^"]*" data-reset="ask" id="%s" class="([^"]*)"' % fid, html)
        out[fid] = None if m is None else "hidden" not in m.group(1).split()
    return out


def test_the_sentence_names_only_what_is_set():
    assert reset_sentence(["objective", "pins", "stops"]) == "Temps visé, heures fixées et arrêts reviennent aux estimations."
    assert reset_sentence(["objective"]) == "Temps visé revient à l'estimation."
    assert reset_sentence(["stops"]) == "Arrêts reviennent aux estimations."
    assert reset_sentence(["pins", "hr_cap"]) == "Heures fixées et plafond cardio reviennent aux estimations."
    assert reset_sentence([k for k, _ in OWN_LABELS]) == (
        "Temps visé, heures fixées, arrêts, plans de rechange et plafond cardio reviennent aux estimations.")
    assert reset_sentence([]) == ""
    # the order is the page's, whatever the order asked
    assert reset_sentence(["stops", "objective"]) == "Temps visé et arrêts reviennent aux estimations."


async def test_the_action_shows_only_when_something_is_set(as_user: AsyncClient):
    plain = await _create(as_user, objective=False)
    html = (await as_user.get(f"/simulator/routes/{plain}")).text
    assert _reset_forms(html) == {"own-reset-hero": False, "own-reset-menu": False}
    assert '<p id="reset-what" class="text-[15px] text-ink"></p>' in html

    # « Même durée partout » alone: not beside the hero (the hero shows « Estimation »), in the menu
    stops = await _create(as_user, objective=False, stop_minutes=4)
    html = (await as_user.get(f"/simulator/routes/{stops}")).text
    assert _reset_forms(html) == {"own-reset-hero": False, "own-reset-menu": True}
    assert '<p id="reset-what" class="text-[15px] text-ink">Arrêts reviennent aux estimations.</p>' in html

    # an objective and points of his own: beside the hero too, the sentence names those three
    own = await _create(as_user, cps=_own_cps())
    html = (await as_user.get(f"/simulator/routes/{own}")).text
    assert _reset_forms(html) == {"own-reset-hero": True, "own-reset-menu": True}
    assert ">Temps visé, heures fixées et arrêts reviennent aux estimations.</p>" in html
    assert f'action="/api/simulator/routes/{own}/reset" data-reset="go"' in html  # the confirmation posts as a form
    assert "Revenir à l&#39;estimation</button>" in html or "Revenir à l'estimation</button>" in html  # the objective editor's own

    # pinned times without an objective: the hero is where they lead, the action beside it
    pins = await _create(as_user, cps=_own_cps()[:2], objective=False)
    html = (await as_user.get(f"/simulator/routes/{pins}")).text
    assert _reset_forms(html)["own-reset-hero"] is True
    assert ">Heures fixées reviennent aux estimations.</p>" in html

    # the plan's settings count too
    await _own_everything(as_user, plain)
    html = (await as_user.get(f"/simulator/routes/{plain}")).text
    assert _reset_forms(html) == {"own-reset-hero": False, "own-reset-menu": True}
    assert ">Plans de rechange et plafond cardio reviennent aux estimations.</p>" in html


async def test_reset_puts_everything_back_and_keeps_what_only_he_can_answer(
        as_user: AsyncClient, db_session: AsyncSession, test_user: User):
    route_id = await _create(as_user, cps=_own_cps(), stop_minutes=6)
    await _own_everything(as_user, route_id)
    route, cps = await _route(db_session, route_id)
    route.params_json = {**route.params_json, "set_aside": [42]}  # the débrief's own choices live there too
    route.live_json = {"anchor_km": 10.0, "anchor_clock": "09:58"}
    await db_session.flush()
    objective, estimate = await race_times(db_session, test_user.id, route_id)
    assert objective == 5 * 3600 + 17 * 60 and estimate

    r = await as_user.post(f"/api/simulator/routes/{route_id}/reset", headers=JSON)
    assert r.status_code == 200 and r.json() == {"id": route_id, "own_values": []}

    route, cps = await _route(db_session, route_id)
    # put back: the objective, the pins, the stops (each point's and « Même durée partout »), the plan's settings
    assert route.target_time_s is None and route.stop_minutes is None
    assert all(cp.target_s is None and cp.stop_s is None for cp in cps)
    assert route.params_json == {"set_aside": [42]}
    # left: the name, the date and start, the points with their kinds, crew, drop bag and cutoffs, race day's passage
    assert (route.name, route.race_date, route.start_hour, route.start_minute) == ("Jeju test", "2027-10-02", 7, 30)
    assert [(c.name, c.distance_km, c.kind, c.crew, c.drop_bag, c.cutoff_clock) for c in cps] == [
        (c["name"], c["distance_km"], c["kind"], c["crew"], c["drop_bag"], c["cutoff_clock"]) for c in CPS]
    assert route.live_json == {"anchor_km": 10.0, "anchor_clock": "09:58"}
    assert route.course_json and route.sport_type == "trail"

    # the page reads « Estimation », no action left; Coaching's reading (race_times) has no objective left
    html = (await as_user.get(f"/simulator/routes/{route_id}")).text
    assert '<div class="pf-label" id="hero-label">Estimation</div>' in html
    assert _reset_forms(html) == {"own-reset-hero": False, "own-reset-menu": False}
    assert "data-pinned" not in html
    after_objective, after_estimate = await race_times(db_session, test_user.id, route_id)
    assert after_objective is None and after_estimate

    # idempotent: again, the same answer and the same plan
    r = await as_user.post(f"/api/simulator/routes/{route_id}/reset", headers=JSON)
    assert r.status_code == 200
    again, cps_again = await _route(db_session, route_id)
    assert (again.target_time_s, again.stop_minutes, again.params_json) == (None, None, {"set_aside": [42]})
    assert all(cp.target_s is None and cp.stop_s is None for cp in cps_again)


async def test_every_reader_of_the_plan_shows_the_estimate_after_a_reset(as_user: AsyncClient):
    """The print band, the exports (GPX horodaté, TCX, CSV) and « Mes courses » read the same stored state: after a
    reset they give the plan the page gives with no objective set."""
    plain = await _create(as_user, objective=False)
    own = await _create(as_user, cps=_own_cps(), stop_minutes=6)

    async def readings(route_id):
        out = {}
        for fmt in ("gpx", "tcx", "csv"):
            r = await as_user.get(f"/api/simulator/routes/{route_id}/pace-export?format={fmt}")
            assert r.status_code == 200, (fmt, r.text[:200])
            out[fmt] = r.text
        r = await as_user.get(f"/simulator/routes/{route_id}/print")
        assert r.status_code == 200
        out["print"] = r.text
        return out

    before = await readings(own)
    assert "Temps visé 5h17" in before["print"] or "Plan " in before["print"]
    assert "5h17" in (await as_user.get("/simulator")).text  # « Mes courses »: his objective on the card
    assert before["csv"] != (await readings(plain))["csv"]  # his own plan differs from the estimate's
    assert (await as_user.post(f"/api/simulator/routes/{own}/reset", headers=JSON)).status_code == 200
    after, estimate = await readings(own), await readings(plain)
    assert after["csv"] == estimate["csv"] and after["tcx"] == estimate["tcx"]
    # the print band and the GPX carry the route's id in places; their times are the estimate's
    times = lambda t: re.findall(r"\b\d{1,2}:\d{2}\b", t)  # noqa: E731
    assert times(after["print"]) == times(estimate["print"]) and times(after["gpx"]) == times(estimate["gpx"])

    assert "Estimé " in after["print"] and "Temps visé 5h17" not in after["print"]
    # « Mes courses »: no objective on the card any more
    page = (await as_user.get("/simulator")).text
    assert "5h17" not in page and f'/simulator/routes/{own}"' in page


async def test_coaching_reads_the_race_again_after_a_reset_of_points_alone(as_user: AsyncClient, db_session: AsyncSession,
                                                                           test_user: User):
    """Coaching keeps the race's times for the day unless the race's row changed (coaching.signature): a reset that
    only touches the points (a stop of his own) still marks the row, and the estimate it reads is the page's."""
    from app.services.coaching import signature

    own_stop = [dict(cp) for cp in CPS]
    own_stop[2]["stop_s"] = 40 * 60
    route_id = await _create(as_user, cps=own_stop, objective=False)
    plain = await _create(as_user, objective=False)
    route, _ = await _route(db_session, route_id)
    before_sig = signature(route)
    _, longer = await race_times(db_session, test_user.id, route_id)
    _, estimate = await race_times(db_session, test_user.id, plain)
    assert longer > estimate  # his 40 min stop is in the estimate

    assert (await as_user.post(f"/api/simulator/routes/{route_id}/reset", headers=JSON)).status_code == 200
    route, _ = await _route(db_session, route_id)
    assert signature(route) != before_sig
    assert await race_times(db_session, test_user.id, route_id) == (None, estimate)


async def test_a_plain_form_post_comes_back_to_the_page(as_user: AsyncClient, db_session: AsyncSession):
    """No script (or the phone's WebView posting the form): the reset answers with the page."""
    route_id = await _create(as_user, cps=_own_cps())
    r = await as_user.post(f"/api/simulator/routes/{route_id}/reset")
    assert r.status_code == 303 and r.headers["location"] == f"/simulator/routes/{route_id}"
    route, cps = await _route(db_session, route_id)
    assert route.target_time_s is None and all(cp.target_s is None and cp.stop_s is None for cp in cps)


async def test_only_the_owner_from_this_site(client: AsyncClient, as_user: AsyncClient, db_session: AsyncSession,
                                             test_user: User):
    route_id = await _create(as_user, cps=_own_cps())

    # from another site: refused before it reaches the route (app.middleware.security)
    for headers in ({"Origin": "https://evil.example"}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}):
        r = await as_user.post(f"/api/simulator/routes/{route_id}/reset", headers={**JSON, **headers})
        assert r.status_code == 403, headers

    # another athlete: the route does not exist for him
    other = User(strava_athlete_id=87654321, firstname="Autre", lastname="Coureur")
    db_session.add(other)
    await db_session.flush()
    as_user._transport.app.dependency_overrides[get_current_user] = lambda: other  # type: ignore[attr-defined]
    assert (await as_user.post(f"/api/simulator/routes/{route_id}/reset", headers=JSON)).status_code == 404
    assert (await as_user.post("/api/simulator/routes/999999/reset", headers=JSON)).status_code == 404

    # signed out: sent to sign in
    del as_user._transport.app.dependency_overrides[get_current_user]  # type: ignore[attr-defined]
    r = await as_user.post(f"/api/simulator/routes/{route_id}/reset", headers=JSON)
    assert r.status_code in (303, 307, 401) and r.status_code != 200

    route, cps = await _route(db_session, route_id)
    assert route.target_time_s == 5 * 3600 + 17 * 60  # untouched by all of these
    assert any(cp.target_s for cp in cps) and any(cp.stop_s for cp in cps)
