"""Coaching › the session drawn (owner, 22 Dec 2026: « Un peu basique non ? Il faut que ce soit visuel avec les cibles
etc »): what the day's detail draws beside the words of « Prévu » (coaching_screen.plan_lines).

- the shape: one block per step across the session's time, as high as its intensity (the plan's four levels);
- the targets of a session of one block, each on its own scale: the pace among the athlete's three (easy, threshold,
  « vite »: coaching_pace), the heart rate on their five zones (heart_rate_zones);
- on a session of several blocks, the zones each block aims at.

No number is computed here that « Prévu » does not already say: the bands are coaching_pace's and coaching_plan's own.
Nothing is drawn for a session whose content is not the plan's (the club's, an event, a declared run) nor for a race."""
from app.services import coaching_pace as pace
from app.services import coaching_plan as cp
from app.services import coaching_view as cv
from app.services import viz

NNBSP = "\u202f"
LANES = ["Vite", "Soutenu", "Facile", "Très facile"]  # the levels 4 to 1, top to bottom
TICK_STEPS = (5, 10, 15, 20, 30, 60, 120)  # choix pratique: the first that leaves at most MAX_TICKS on the axis
MAX_TICKS = 5
TICK_ROOM = 0.21  # choix pratique: a mark nearer the end than this share would touch the end's own
CHAR_W = 2.7  # choix pratique: a mark's width in % of the drawing per character, on a phone


def _segments(structure: dict) -> tuple[list[tuple[float, int]], list[tuple[float, float, str]]]:
    """([(minutes, level)], [(start, end, words)]): every effort and recovery, and one mark per step."""
    segs: list[tuple[float, int]] = []
    marks: list[tuple[float, float, str]] = []
    at = 0.0
    for step in structure.get("steps") or []:
        level, start = int(step.get("level") or 2), at
        if step.get("t") == "bloc":
            reps, effort = int(step.get("reps") or 0), float(step.get("effort") or 0)
            recov = float(step.get("recup") or 0)
            for i in range(reps):
                segs.append((effort, level))
                at += effort
                if i < reps - 1 and recov > 0:
                    segs.append((recov, 1))
                    at += recov
            marks.append((start, at, f"{reps} × {cp.secs(effort * 60)}"))
        elif step.get("min"):
            m = float(step["min"])
            segs.append((m, level))
            at += m
            marks.append((start, at, viz.hm(m) if m == int(m) else cp.secs(m * 60)))
    return [s for s in segs if s[0] > 0], marks


def _ticks(total: float) -> list[dict]:
    step = next((s for s in TICK_STEPS if total / s <= MAX_TICKS), TICK_STEPS[-1])
    at = [x for x in range(0, int(total) + 1, step) if x == 0 or total - x >= TICK_ROOM * total] + [total]
    return [{"at": round(100 * x / total, 2), "label": viz.hm(round(x)) if x else "0"} for x in at]


def zones_of(hr: tuple[int, int] | None, reference: float | None) -> list[int]:
    """The zones a heart-rate range touches."""
    rows = cv.hr_rows(reference) if hr else None
    return [r["number"] for r in rows if r["low"] <= hr[1] and r["high"] >= hr[0]] if hr and rows else []


def _hr_gauge(hr: tuple[int, int], reference: float | None) -> dict | None:
    rows = cv.hr_rows(reference)
    if not rows:
        return None
    lo, hi = rows[0]["low"], rows[-1]["high"]

    def at(bpm: float) -> float:
        return round(100 * (min(max(bpm, lo), hi) - lo) / (hi - lo), 2)
    edges = [r["low"] for r in rows] + [hi]
    end = hr[1] + 1 if hr[1] + 1 in edges else hr[1]  # a zone's last beat: the band ends on the next one's edge
    return {"label": "Cardio", "value": f"{hr[0]}–{hr[1]}", "unit": f"{NNBSP}bpm",
            "zones": [{"n": r["number"], "w": b - a} for r, a, b in zip(rows, edges, edges[1:])],
            "at": at(hr[0]), "w": round(at(end) - at(hr[0]), 2), "ticks": [{"at": at(e), "label": e} for e in edges]}


def _pace_gauge(text: str, level: int, critical) -> dict:
    """`text`: the target as « Prévu » says it (« pas plus vite que 4:40 /km »)."""
    value = text.replace("\u2060", "").split(NNBSP)[0]
    return {"label": "Allure", "value": value[:1].upper() + value[1:], "unit": f"{NNBSP}/km", "cells": [
        {"tone": "easy", "word": "Facile", "value": f"max {cv.pace_label(pace.easy_cap(critical))}", "on": level <= 2},
        {"tone": "mid", "word": "Soutenu", "value": cv.pace_range(*pace.threshold(critical)), "on": level == 3},
        {"tone": "hard", "word": "Vite", "value": cv.pace_range(*pace.vo2max(critical)), "on": level >= 4}]}


def of(row, planned: dict, *, critical=None, reference: float | None = None) -> dict | None:
    """{lanes, blocks: [{x, w, level}], marks, ticks, gauges, notes}, x and w in % of the time; None when there is
    nothing of the plan's to draw. Sets each line's `zones` on `planned`."""
    structure = row.structure or {}
    if row.kind == cp.RACE or planned["fixed"] or cp.is_held(structure):
        return None
    segs, marks = _segments(structure)
    total = sum(m for m, _ in segs)
    if total <= 0:
        return None
    x, blocks = 0.0, []
    for minutes, level in segs:
        blocks.append({"x": round(100 * x / total, 2), "w": round(100 * minutes / total, 2),
                       "level": min(max(level, 1), 4)})
        x += minutes
    lines = planned["lines"]
    for line in lines:
        line["zones"] = zones_of(line.get("hr"), reference)
    gauges: list[dict] = []
    notes: list[str] = []
    if len(lines) == 1:
        line = lines[0]
        for text in line["targets"]:
            if text.endswith("/km") and critical is not None:
                gauges.append(_pace_gauge(text, line["level"], critical))
            elif text.endswith("bpm") and line.get("hr"):
                gauge = _hr_gauge(line["hr"], reference)
                if gauge:
                    gauges.append(gauge)
            elif text.endswith(f"{NNBSP}W"):
                value = text.replace("\u2060", "")[:-2]
                gauges.append({"label": "Puissance", "value": value[:1].upper() + value[1:], "unit": f"{NNBSP}W"})
            else:
                notes.append(text[:1].upper() + text[1:])
    return {"lanes": LANES, "blocks": blocks, "ticks": _ticks(total), "gauges": gauges,
            "notes": notes,
            "marks": [{"at": round(50 * (a + b) / total, 2), "label": label} for a, b, label in marks
                      if 100 * (b - a) / total >= CHAR_W * len(label)] if len(marks) > 1 else []}
