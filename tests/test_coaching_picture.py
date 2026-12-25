"""Coaching › the session drawn (services/coaching_picture): the shape and the targets on their scales."""
from types import SimpleNamespace

from app.services import coaching_pace as pace
from app.services import coaching_picture as picture
from app.services import coaching_plan as cp
from app.services import coaching_screen as cs

CRITICAL = pace.Critical(3.9, 150, (), 20)


def _draw(kind, minutes, steps, *, critical=CRITICAL, reference=190, **structure):
    row = SimpleNamespace(kind=kind, minutes=minutes, structure={"steps": steps, **structure})
    planned = cs.plan_lines(row, critical=critical, reference=reference)
    return picture.of(row, planned, critical=critical, reference=reference), planned


def test_an_easy_run_is_one_block_with_its_pace_and_its_heart_rate_on_their_scales():
    pic, planned = _draw(cp.FOOTING, 70, [{"t": "continu", "min": 70, "level": 2}])
    assert [(b["x"], b["w"], b["level"]) for b in pic["blocks"]] == [(0, 100, 2)] and pic["marks"] == []
    speed, heart = pic["gauges"]
    assert (speed["label"], speed["value"], speed["word"], speed["on"]) == ("Allure max", "5:10", "Facile", [1])
    assert (heart["word"], heart["on"], heart["steps"]) == ("Zones 2–3", [2, 3], 5)
    assert heart["value"].replace("–", "\u2060–\u2060") + "\u202fbpm" == planned["lines"][0]["targets"][1]


def test_repetitions_are_drawn_one_by_one_and_each_line_has_its_zones():
    pic, planned = _draw(cp.QUALITY, 45, [{"t": "echauffement", "min": 15, "level": 2},
                                          {"t": "bloc", "reps": 4, "effort": 3, "recup": 2, "level": 4},
                                          {"t": "retour", "min": 12, "level": 1}])
    assert [b["level"] for b in pic["blocks"]] == [2, 4, 1, 4, 1, 4, 1, 4, 1]
    assert round(sum(b["w"] for b in pic["blocks"])) == 100 and pic["gauges"] == []
    assert [m["label"] for m in pic["marks"]] == ["15 min", "4 × 3 min", "12 min"]
    assert [x["zones"] for x in planned["lines"]] == [[2, 3], [5], [], [1, 2]]
    # one card per block, its targets as figures; the recovery is said on the efforts' card
    warm, efforts, cool = pic["steps"]
    assert (warm["what"], warm["dur"], [g["label"] for g in warm["gauges"]]) == ("Échauffement", "15 min", ["Allure max", "Cardio"])
    assert (efforts["what"], efforts["effort"], efforts["rest"]) == ("4 × 3\u00a0min", True, "récup 2\u00a0min · trot")
    speed, heart = efforts["gauges"]
    assert (speed["word"], speed["capped"], heart["late"], heart["word"]) == ("Vite", False, True, "Zone 5")
    assert heart["label"] == "Cardio en fin d’effort" and efforts["notes"] == [] and cool["what"] == "Retour au calme"


def test_short_efforts_keep_their_words_and_a_single_effort_its_figures():
    pic, _ = _draw(cp.QUALITY, 40, [{"t": "echauffement", "min": 15, "level": 2},
                                    {"t": "bloc", "reps": 8, "effort": 1, "recup": 1, "level": 4},
                                    {"t": "retour", "min": 10, "level": 1}])
    efforts = pic["steps"][1]
    assert [g["label"] for g in efforts["gauges"]] == ["Allure"] and len(efforts["notes"]) == 1, "no heart rate under 3 min"
    one, _ = _draw(cp.FOOTING, 40, [{"t": "continu", "min": 40, "level": 2}])
    assert one["steps"] == []


def test_without_a_maximum_nor_a_critical_speed_only_the_shape_is_drawn():
    pic, planned = _draw(cp.FOOTING, 40, [{"t": "continu", "min": 40, "level": 2}], critical=None, reference=None)
    assert pic["blocks"] and pic["gauges"] == [] and planned["lines"][0]["zones"] == []


def test_a_session_whose_content_is_not_the_plan_s_is_not_drawn():
    assert _draw(cp.QUALITY, 75, [{"t": "club", "min": 75, "level": 4}], key="fixe")[0] is None
    row = SimpleNamespace(kind=cp.RACE, minutes=240, structure={"steps": [{"t": "course", "min": 240, "level": 3}]})
    assert picture.of(row, {"fixed": False, "lines": []}) is None
