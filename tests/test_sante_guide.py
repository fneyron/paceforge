"""Santé's explanations with the athlete's own numbers (services/sante_guide.py; owner, 2026-12-25: « Fait comme
withings pour les infos sur l’app »)."""
from datetime import date, timedelta

import pytest

from app.services import sante_guide as sg
from app.services import nights as nt
from tests.test_sante import as_user as as_user
from tests.test_sante import no_commit as no_commit
from tests.test_sante import on_owner_day as on_owner_day

DAY = date(2026, 12, 25)


def _card(key, *, mean, night, lo, hi, status, provisional=False):
    title = {"vfc": "VFC", "fc": "FC de nuit"}[key]
    return {"title": title, "ec": {"v": [None, night], "mean": [None, mean], "lo": [None, lo], "hi": [None, hi]},
            "status": {"key": status, "text": "Une référence apparaît bientôt."},
            "reference": {"n": 40, "provisional": provisional}}


@pytest.mark.parametrize("key, status, tone", [("vfc", "in", "ok"), ("vfc", "below", "warn"), ("vfc", "above", None),
                                               ("fc", "in", "ok"), ("fc", "above", "warn"), ("fc", "below", None)])
def test_a_night_signal_wears_the_status_of_its_card(key, status, tone):
    g = sg.build({key: _card(key, mean=70, night=70, lo=60, hi=80, status=status)})[key]
    assert g["rows"][0]["name"] == "7 jours" and g["rows"][0]["tone"] == tone
    assert g["scale"]["tone"] == (tone or "none")


def test_one_night_out_of_the_range_never_concludes():
    g = sg.build({"vfc": _card("vfc", mean=70, night=55, lo=60, hi=80, status="in")})["vfc"]
    night = next(r for r in g["rows"] if r["name"] == "Cette nuit")
    assert night["tone"] == "warn" and "ne suffit pas" in night["text"]
    assert g["scale"]["lo"] < g["scale"]["at"] < g["scale"]["hi"]  # the week's mean, not the night, on the line


def test_without_usual_values_nothing_is_placed():
    g = sg.build({"vfc": _card("vfc", mean=None, night=55, lo=None, hi=None, status="none")})["vfc"]
    assert g["scale"] is None and all(r["tone"] is None for r in g["rows"])


def test_the_phases_are_compared_with_the_athletes_own_nights():
    def night(k, deep):
        return nt.Night(day=DAY - timedelta(days=k), stages={"deep": deep, "light": 240, "rem": 90, "awake": 10})
    few = {n.day: n for n in (night(k, 60) for k in range(1, 5))}
    assert sg.phase_usual(few, DAY) == {}
    nights = {n.day: n for n in [night(0, 20)] + [night(k, 60) for k in range(1, 11)]}
    assert sg.phase_usual(nights, DAY)["deep"] == 60  # last night never in its own reference


def test_a_narrow_range_keeps_its_two_ends_apart():
    s = sg._scale(94, 94, 96, low="94", high="96", now="94 %", span=(80, 102))
    assert s["high_at"] - s["low_at"] >= sg.END_GAP - .2 and 0 <= s["low_at"] and s["high_at"] <= 100


def test_the_own_cards_never_change_the_kept_page():
    kept = {"vfc": {"lead": "x", "rows": []}}
    runner = {"pace": "4:12", "tone": "up", "change_text": "+1 %", "times": [{"label": "5 km", "time": "19:50"}]}
    assert "forme-coureur" in sg.own(kept, runner=runner) and list(kept) == ["vfc"]
    assert sg.own(kept) == kept
    assert sg.build({}) == {}


async def test_the_page_explains_with_its_own_numbers_and_logs_no_failure(as_user, db_session, test_user, on_owner_day, caplog):
    """The real page end to end (the page survives a broken explanation, so its log is what tells)."""
    from tests.owner_v4 import seed_owner_v4

    await seed_owner_v4(db_session, test_user)
    html = (await as_user.get("/sante")).text
    assert "guide failed" not in caplog.text
    guide = html.split('<dialog id="sante-guide"', 1)[1].split("</dialog>", 1)[0]
    assert guide.count("Comment c’est calculé") == guide.count('class="pf-guide-page"') >= 4
    # one place for an explanation: the chart's own (i) (owner, 2026-12-25), no list of them all behind the page's title
    assert "pf-guide-open" not in html and "pf-guide-list" not in html and guide.count("pf-guide-sketch") == 1
    assert 'class="pf-guide-rows"' in guide


async def test_a_broken_explanation_never_takes_the_page_down(as_user, db_session, test_user, on_owner_day, monkeypatch):
    from tests.owner_v4 import seed_owner_v4

    def broken(*a, **k):
        raise KeyError("x")
    monkeypatch.setattr(sg, "build", broken)
    monkeypatch.setattr(sg, "own", broken)
    await seed_owner_v4(db_session, test_user)
    html = (await as_user.get("/sante")).text
    assert 'class="pf-dials"' in html and 'class="pf-guide-page"' in html and 'class="pf-guide-rows"' not in html
