"""« Modifier » › « Simple »: the intensity and the pace of a session (owner, 23 Dec 2026: « On ne peut pas modifier
allure et intensité ? »), read by « Prévu », the calendar's target and the watch."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N

import pytest

from app.connectors import garmin_training as gt
from app.models.coaching import CoachingSession
from app.services import coaching as co
from app.services import coaching_pace as pace
from app.services import coaching_plan as cp
from app.services import coaching_screen as cs
from app.services import coaching_view as cv
from app.services import coros_watch as cw
from tests.test_coaching import HTMX, _as, _plan, _rows, beta, people  # noqa: F401

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
C = pace.Critical(3.7, 150.0, (), 30)


def _row(kind=cp.FOOTING, minutes=50, structure=None):
    return CoachingSession(id=1, day=date(2026, 12, 25), kind=kind, minutes=minutes, status="planned", seq=0,
                           structure=structure or cp.default_structure(kind, minutes))


def _edit(row, **more):
    co.edit(row, NOW, **{"kind": row.kind, "minutes": row.minutes, "origin": "athlete", **more})
    return row


def _said(row):
    return [t.replace("\u2060", "") for t in cs.plan_lines(row, critical=C, reference=186)["lines"][0]["targets"]]


def test_a_pace_chosen_is_the_session_s_target_until_given_back():
    row = _edit(_row(), level="2", pace="290")
    assert row.structure["cible"] == {"pace": [290, 290]} and row.seq == 1 and row.pinned
    assert _said(row)[0].startswith("4:50") and "108" not in _said(row)[0]
    assert cv.target(row.kind, row.structure, critical=C)["vals"][0]["value"] == "4:50"
    again = dict(row.structure)
    _edit(row, level="2", pace="290")
    assert row.structure == again and row.seq == 1, "nothing changed: nothing is sent again"
    _edit(row, level="2", pace="")
    assert "cible" not in row.structure and _said(row)[0].startswith("pas plus vite que")


def test_a_single_pace_leaves_the_watch_some_room():
    row = _edit(_row(), pace="290")
    step = cw.course(row, reference=186, critical=C)["sections"][0]
    assert (step["intensityValueStart"], step["intensityValueEnd"]) == (285, 295)
    assert "4:50 /km" in gt.steps(row, reference=186, critical=C)[0]["description"]


def test_the_intensity_moves_the_zones_and_the_pace():
    easy, hard = _said(_row()), _said(_edit(_row(), level="3"))
    lo, hi = pace.threshold(C)
    assert hard[0].startswith(cv.pace_range(lo, hi)) and hard[1] != easy[1]
    row = _edit(_row(), level="3")
    assert cp.hard_minutes(row.structure) == 50
    assert cv.target(row.kind, row.structure, critical=C)["vals"][0]["value"] == cv.pace_range(lo, hi)
    assert cw.course(row, reference=186, critical=C)["sections"][0]["intensityType"] == cw.BY_PACE
    assert cp.main_level(row.kind, _edit(_row(), level="1").structure) == 1


def test_a_quality_session_takes_the_format_of_its_intensity():
    row = _edit(_row(cp.QUALITY, 55), level="4")
    assert row.structure["key"] == "intervalles" and row.minutes == 55
    assert _edit(row, level="3").structure["key"] == "seuil"
    ride = _edit(_row(cp.QUALITY, 60, cp.default_structure(cp.QUALITY, 60, cp.BIKE)), level="4", pace="290")
    assert ride.structure["key"] == "v_pma" and cp.is_bike(ride.structure) and "cible" not in ride.structure


def test_what_does_not_fit_the_type():
    with pytest.raises(co.Invalid, match="une heure"):
        _edit(_row(minutes=70), level="3")
    for bad in ({"pace": "20"}, {"pace": "vite"}, {"level": "9"}):
        with pytest.raises(co.Invalid):
            _edit(_row(), **bad)
    assert cp.main_level(cp.RECUP, _edit(_row(), kind=cp.RECUP, level="3").structure) == 1, "the type's own"
    assert "cible" not in _edit(_row(), kind=cp.HILLS, level="4", pace="290").structure, "no pace on a climb"


def test_a_page_from_before_keeps_what_the_session_had():
    row = _edit(_row(cp.LONG, 90, {**cp.steady(90, 2), "climb": 600}), level="1")
    assert row.structure["climb"] == 600 and cp.main_level(row.kind, row.structure) == 1
    _edit(row)  # neither field sent
    assert cp.main_level(row.kind, row.structure) == 1 and row.seq == 1


def test_an_easy_block_keeps_easy_zones():
    minutes, structure = cp.custom_session(None, 0, [cp.Bloc(3, 600, 60, 2)], 0, 0)
    row = _row(cp.FOOTING, minutes, structure)
    lo, hi = cs._hr_level(2, 186)
    assert cs.plan_lines(row, reference=186)["lines"][0]["hr"] == (lo, hi)
    assert gt.steps(row, reference=186)[0]["steps"][0]["targetValueHigh"] == hi


def test_the_form_offers_the_type_s_intensities_and_paces_around_the_athlete_s():
    form = cs.edit_form(_edit(_row(), pace="290"), C, False)
    assert [n for n, _w, ok in form["levels"] if ok] == [1, 2, 3] and form["pace"] == "290"
    assert "290" in dict(form["paces"]) and len(form["paces"]) < 80
    ai = N(kind=cp.FOOTING, structure={**cp.steady(40, 2), "cible": {"pace": [301, 312]}})
    assert cs.edit_form(ai, C, False)["pace"] == "301-312", "a range the adjustment had set is sent back as it was"
    assert cs.edit_form(_row(), None, True)["paces"] == []


async def test_the_form_saves_both(client, people, beta, db_session, same_today):
    athlete = people.athlete
    _as(client, athlete)
    await _plan(client, db_session, athlete, days=[str(i) for i in range(6)], long_day="5", base="240")
    row = next(r for r in await _rows(db_session, athlete)
               if r.kind == cp.FOOTING and r.day > same_today + timedelta(days=1))
    url = f"/coaching/sessions/{row.id}/edit"
    page = (await client.post(url, data={"kind": "footing", "minutes": "45", "level": "1", "pace": "330",
                                         "back": row.day.isoformat()}, headers=HTMX)).text
    assert f'id="coach-level-{row.id}"' in page and '<option value="330" selected>' in page
    await db_session.refresh(row)
    assert row.structure["cible"] == {"pace": [330, 330]} and row.structure["steps"][0]["level"] == 1
    await client.post(url, data={"kind": "footing", "minutes": "45", "level": "1", "pace": ""}, headers=HTMX)
    await db_session.refresh(row)
    assert "cible" not in row.structure, "« Automatique »: the plan's own again"
    r = await client.post(url, data={"kind": "footing", "minutes": "90", "level": "3", "pace": ""}, headers=HTMX)
    assert "une heure au plus" in r.text
