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
    assert speed["value"] == "Pas plus vite que 5:10" and [c["on"] for c in speed["cells"]] == [True, False, False]
    # zones 2 and 3 exactly, from the edge of one to the edge of the other: the numbers of « Prévu »
    assert heart["value"].replace("–", "\u2060–\u2060") + "\u202fbpm" == planned["lines"][0]["targets"][1]
    assert heart["at"] == heart["ticks"][1]["at"] and round(heart["at"] + heart["w"], 1) == round(heart["ticks"][3]["at"], 1)
    assert pic["ticks"][0]["label"] == "0" and pic["ticks"][-1] == {"at": 100, "label": "1h10"}


def test_repetitions_are_drawn_one_by_one_and_each_line_has_its_zones():
    pic, planned = _draw(cp.QUALITY, 45, [{"t": "echauffement", "min": 15, "level": 2},
                                          {"t": "bloc", "reps": 4, "effort": 3, "recup": 2, "level": 4},
                                          {"t": "retour", "min": 12, "level": 1}])
    assert [b["level"] for b in pic["blocks"]] == [2, 4, 1, 4, 1, 4, 1, 4, 1]
    assert round(sum(b["w"] for b in pic["blocks"])) == 100 and pic["gauges"] == []
    assert [m["label"] for m in pic["marks"]] == ["15 min", "4 × 3 min", "12 min"]
    assert [x["zones"] for x in planned["lines"]] == [[2, 3], [5], [], [1, 2]]


def test_without_a_maximum_nor_a_critical_speed_only_the_shape_is_drawn():
    pic, planned = _draw(cp.FOOTING, 40, [{"t": "continu", "min": 40, "level": 2}], critical=None, reference=None)
    assert pic["blocks"] and pic["gauges"] == [] and planned["lines"][0]["zones"] == []


def test_a_session_whose_content_is_not_the_plan_s_is_not_drawn():
    assert _draw(cp.QUALITY, 75, [{"t": "club", "min": 75, "level": 4}], key="fixe")[0] is None
    row = SimpleNamespace(kind=cp.RACE, minutes=240, structure={"steps": [{"t": "course", "min": 240, "level": 3}]})
    assert picture.of(row, {"fixed": False, "lines": []}) is None
