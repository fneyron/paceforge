"""Coaching › the session drawn (owner, 22 Dec 2026: « Un peu basique non ? Il faut que ce soit visuel avec les cibles
etc »): what the day's detail draws beside the words of « Prévu » (coaching_screen.plan_lines).

- a session of several blocks: its duration and distance large on its colour, its shape, one block per step across
  its time, as high as its intensity (the plan's four levels), then one card per block with its figures (owner,
  25 Dec 2026: « continue sur la visualisation »);
- a session of one block has no shape to show: its duration and distance large, then each target as one figure with
  its step on a rising scale — the pace among the athlete's three, the heart rate among their five zones (owner,
  22 Dec 2026, evening: « Simplifie […] Rend plus visuel »: no lanes, axis nor other paces' figures).

No number is computed here that « Prévu » does not already say: the bands are coaching_pace's and coaching_plan's own.
Nothing is drawn for a session whose content is not the plan's (the club's, an event, a declared run) nor for a race."""
from app.services import coaching_plan as cp
from app.services import coaching_view as cv
from app.services import viz

NNBSP = "\u202f"
PACES = ("Facile", "Soutenu", "Vite")
CAPPED = "pas plus vite que"
CLIMB = "à l’effort, vise "
REST = "Récup"  # coaching_screen.plan_lines' line between two efforts
CHAR_W = 2.7  # choix pratique: a mark's width in % of the drawing per character, on a phone


def _segments(structure: dict) -> tuple[list[tuple[float, int]], list[tuple[float, float, str]]]:
    """([(minutes, level)], [(start, end, words)]): every effort and recovery, and one mark per step."""
    segs: list[tuple[float, int]] = []
    marks: list[tuple[float, float, str]] = []
    at = 0.0
    for step in structure.get("steps") or []:
        level, start = int(step.get("level") or 2), at
        if step.get("t") == "bloc":
            reps, parts = int(step.get("reps") or 0), cp.parts_of(step)
            for minutes, lvl, _rest in cp.run_of(step):  # each effort at its own level, each recovery
                segs.append((minutes, lvl))
                at += minutes
            one = parts[0]
            size = f"{int(one['m'])} m" if one.get("m") else cp.secs(one["s"])
            sizes = [f"{int(p['m'])} m" if p.get("m") else cp.secs(p["s"]) for p in parts]
            marks.append((start, at, f"{reps} × {size}" if len(parts) == 1 else
                          f"{reps} × ({' + '.join(sizes)})" if len(parts) < 4 else f"{reps} × {len(parts)} efforts"))
        elif step.get("min"):
            m = float(step["min"])
            segs.append((m, level))
            at += m
            marks.append((start, at, viz.hm(m) if m == int(m) else cp.secs(m * 60)))
    return [s for s in segs if s[0] > 0], marks


def zones_of(hr: tuple[int, int] | None, reference: float | None) -> list[int]:
    """The zones a heart-rate range touches."""
    rows = cv.hr_rows(reference) if hr else None
    return [r["number"] for r in rows if r["low"] <= hr[1] and r["high"] >= hr[0]] if hr and rows else []


def _hr_gauge(hr: tuple[int, int], reference: float | None, late: bool = False) -> dict | None:
    """`late`: a range reached by the end of the effort (« en fin d'effort »), said beside it."""
    on = zones_of(hr, reference)
    if not on:
        return None
    word = f"Zone {on[0]}" if len(on) == 1 else f"Zones {on[0]}–{on[-1]}"
    return {"label": "Cardio en fin d’effort" if late else "Cardio", "value": f"{hr[0]}–{hr[1]}",
            "unit": f"{NNBSP}bpm", "steps": 5, "on": on, "word": word, "late": late}


def _pace_gauge(text: str, level: int) -> dict:
    """`text`: the target as « Prévu » says it (« pas plus vite que 4:40 /km »)."""
    value = text.replace("\u2060", "").split(NNBSP)[0]
    capped = value.startswith(CAPPED)
    step = min(max(level, 2), 4) - 1  # easy, threshold, « vite »
    return {"label": "Allure max" if capped else "Allure", "value": value.removeprefix(CAPPED).strip(),
            "unit": f"{NNBSP}/km", "steps": 3, "on": [step], "word": PACES[step - 1], "capped": capped}


def _aims(line: dict, critical, reference: float | None) -> tuple[list[dict], list[str]]:
    """One line of « Prévu » as figures: ([a gauge per target with a number], [the other targets, as said])."""
    gauges: list[dict] = []
    notes: list[str] = []
    for text in line["targets"]:
        bare = text.replace("\u2060", "")
        if text.endswith("/km") and critical is not None:
            gauges.append(_pace_gauge(text, line.get("level") or 2))
            continue
        if f"{NNBSP}bpm" in bare and line.get("hr"):
            gauge = _hr_gauge(line["hr"], reference, late=not bare.endswith("bpm"))
            if gauge:
                gauges.append(gauge)
                continue
        if text.endswith(f"{NNBSP}W"):
            value = bare[:-2]
            gauges.append({"label": "Puissance", "value": value[:1].upper() + value[1:], "unit": f"{NNBSP}W"})
        elif text.startswith(CLIMB):
            gauges.append({"label": "Dénivelé", "value": text.removeprefix(CLIMB).removesuffix(f"{NNBSP}m"),
                           "unit": f"{NNBSP}m", "icon": "mountain", "word": "À l’effort"})
        else:
            notes.append(text[:1].upper() + text[1:])
    return gauges, notes


def _steps(lines: list[dict], critical, reference: float | None) -> list[dict]:
    """A session of several blocks as cards (owner, 25 Dec 2026: « continue sur la visualisation »): one per block,
    its figures large; the recovery between two efforts is said on the efforts' card, not as a card of its own."""
    out: list[dict] = []
    for line in lines:
        if line["what"] == REST and out and out[-1]["effort"] and not out[-1]["rest"]:
            out[-1]["rest"] = " ".join(x for x in ("récup", line["dur"], "·", " · ".join(line["targets"])) if x)
            continue
        gauges, notes = _aims(line, critical, reference)
        out.append({"what": line["what"], "dur": line["dur"], "level": line.get("level") or 2,
                    "effort": bool(line.get("effort")), "gauges": gauges, "notes": notes, "rest": ""})
    return out


def of(row, planned: dict, *, critical=None, reference: float | None = None) -> dict | None:
    """{blocks: [{x, w, level}], marks, gauges, notes, steps}, x and w in % of the time; None when there is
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
    gauges, notes = _aims(lines[0], critical, reference) if len(lines) == 1 else ([], [])
    steps = _steps(lines, critical, reference) if len(lines) > 1 else []
    return {"blocks": blocks, "gauges": gauges, "notes": notes, "steps": steps,
            "marks": [{"at": round(50 * (a + b) / total, 2), "label": label} for a, b, label in marks
                      if 100 * (b - a) / total >= CHAR_W * len(label)] if len(marks) > 1 else []}
