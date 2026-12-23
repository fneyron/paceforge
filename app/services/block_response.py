"""Santé › « Progression par bloc » (owner, 2026-12-21: the science inventory's second track, « Oui vas y »; nothing
asked of the athlete): after each block of the plan (four weeks, the last one lighter: coaching_plan.LIGHT_EVERY), did
the athlete answer to it? Sources and choices: docs/progression-par-bloc.md.

The measure: the heart rate at one same pace, on steady easy running. For 28 weeks in recreational runners, an index
of heart rate against speed computed from all their constant-speed runs moved with their maximal running speed
(r = 0.43 to 0.61: Vesterinen 2014). A lower heart rate at a submaximal speed usually means a better aerobic fitness;
a higher one says nothing sure (Buchheit 2014). Here, each easy run's (heart rate, grade-adjusted speed) is brought to
the athlete's reference pace by one slope (sante_training.theil_sen), and a block is the mean of its runs.

The verdict, against the four weeks before: Montero & Lundby 2017 call « non-response » a change within ± 1 typical
error. The typical error of the difference of two means shrinks with the runs averaged (Buchheit 2014), so:
- PROGRES: lower by more than that error, and by 1 % at least (the smallest worthwhile change, Buchheit 2014);
- STABLE: within it, only when the error is small enough to say so (MAX_ERROR);
- HAUSSE: higher by more than it — unclear by itself: nothing follows;
- FLOU: too few runs, or too noisy: nothing is said nor changed.

What follows a STABLE block (`next_dose`): one more « dose » for the plan (coaching_plan.DOSE_*), only when the block
was really run, without a sign of fatigue. In Montero & Lundby 2017 every non-responder answered once two sessions a
week were added; in Gaskill 1999, skiers who did not answer to volume answered to more intensity.
Every constant marked (H) is PaceForge's, not a study's.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, replace
from datetime import date, timedelta

from app.services import coaching_plan as cp
from app.services import sante_training as st
from app.services.late_speed import FLAT_COST, minetti_cost

PROGRES, STABLE, HAUSSE, FLOU = "progres", "stable", "hausse", "flou"
BLOCK_DAYS = 7 * cp.LIGHT_EVERY  # a block, and what it is compared with: the four weeks before it
MIN_RUNS = 4  # (H) comparable runs in each of the two blocks, at least
MIN_MINUTES = 25  # (H) a shorter run: the heart rate has barely settled (sante_training.EASY_MIN_MIN)
SKIP_MIN = st.STEADY_AFTER_MIN  # the first 10 min left out, as « FC en footing »
STEADY_KM = st.STEADY_MIN_KM  # 2 km of usable splits at least, as « FC en footing »
MAX_GRADE = 0.05  # (H) splits within ± 5 %, brought to the flat by Minetti 2002 (late_speed.MAX_GRADE)
EASY_SHARE = st.EASY_HR_SHARE  # (H) an average HR of 82 % of the reference at most: easy running
SPEED_SPREAD = 0.10  # (H) « constant speed » (Vesterinen 2014): the splits' speeds within 10 % (CV) of each other
NEAR_PACE = 0.20  # (H) a run within 20 % of the reference pace: beyond, the slope would do the talking
TYPICAL_ERROR = 0.03  # Buchheit 2014: the typical error of a submaximal exercise heart rate, about 3 %; never less
SMALLEST = 0.01  # Buchheit 2014: the smallest worthwhile change of that heart rate, about 1 %
MAX_ERROR = 0.02  # (H) an error over 2 % (twice SMALLEST): « stable » cannot be told from « not seen »
SHOWN = 4  # choix pratique: the blocks drawn at most


@dataclass(frozen=True)
class Point:
    """One comparable run: its day, its average heart rate and its speed brought to the flat (m/s)."""
    day: date
    hr: float
    speed: float
    id: int = 0


@dataclass(frozen=True)
class Block:
    """The runs of a span of days, at the reference pace."""
    first: date
    last: date
    values: tuple[float, ...] = ()

    @property
    def ready(self) -> bool:
        return len(self.values) >= MIN_RUNS

    @property
    def bpm(self) -> float | None:
        return statistics.fmean(self.values) if self.ready else None


def _split_point(s, reference: float) -> Point | None:
    flat = bool(s.km) and (s.dplus or 0) <= st.EASY_DPLUS_PER_KM * s.km
    elapsed = minutes = metres = beats = 0.0
    speeds, km_read = [], 0.0
    for m, km, hr, grade in s.splits or ():
        start, elapsed = elapsed, elapsed + (m or 0)
        if start < SKIP_MIN or not m or m <= 0 or not km or km < 0.5 or not hr:
            continue
        if (abs(grade) > MAX_GRADE) if grade is not None else not flat:
            continue
        adjusted = km * 1000 * minetti_cost(grade or 0.0) / FLAT_COST
        minutes, metres, beats, km_read = minutes + m, metres + adjusted, beats + m * hr, km_read + km
        speeds.append(adjusted / (m * 60))
    if km_read < STEADY_KM:
        return None
    if len(speeds) > 1 and statistics.pstdev(speeds) > SPEED_SPREAD * statistics.fmean(speeds):
        return None  # intervals, or a run cut by stops: not a constant speed
    hr = beats / minutes
    return Point(s.day, hr, metres / (minutes * 60), s.id) if hr <= EASY_SHARE * reference else None


def points(sessions, reference: float | None, today: date) -> list[Point]:
    """The comparable runs of the last 12 months, oldest first: outdoor, not hot (heat raises the heart rate at a
    given speed: Racinais 2015), easy, at a constant speed, never a race nor a workout; read from their km splits, or
    — when the athlete's runs have none — from the averages of the flat ones: one method, never both."""
    if not reference:
        return []
    since = today - timedelta(days=st.EASY_FIT_DAYS)
    runs = sorted((s for s in sessions if s.sport in st.RUNS and s.hr and s.minutes >= MIN_MINUTES
                   and since < s.day <= today and not s.indoor and not s.is_race and s.workout_type != 3
                   and not st.is_hot(s)), key=lambda s: s.start)
    if any(s.splits for s in runs):
        return [p for p in (_split_point(s, reference) for s in runs) if p is not None]
    return [Point(s.day, s.hr, s.speed, s.id) for s in runs if s.speed and s.hr <= EASY_SHARE * reference
            and s.dplus <= st.EASY_DPLUS_PER_KM * s.km]


class Reader:
    """The heart rate at one pace: the reference (the median speed of the runs read, to 5 s/km) and its slope."""

    def __init__(self, found: list[Point]):
        self.found = found
        self.pace: int | None = None
        self.slope = 0.0
        if len(found) >= st.MIN_FIT_RUNS:
            self.pace = round(1000 / statistics.median(p.speed for p in found) / 5) * 5
            self.slope = max(0.0, st.theil_sen([p.speed for p in found], [p.hr for p in found])[1])

    def block(self, first: date, last: date) -> Block:
        """The runs from `first` to `last`, both included."""
        if self.pace is None:
            return Block(first, last)
        ref = 1000 / self.pace
        return Block(first, last, tuple(
            p.hr - self.slope * (p.speed - ref) for p in self.found
            if first <= p.day <= last and abs(p.speed - ref) <= NEAR_PACE * ref))


def error(before: Block, after: Block) -> float | None:
    """The typical error of the difference of the two means (bpm): the runs' own spread, never under
    TYPICAL_ERROR, over the runs averaged."""
    if not (before.ready and after.ready):
        return None
    n, k = len(before.values), len(after.values)
    spread = ((n - 1) * statistics.variance(before.values) + (k - 1) * statistics.variance(after.values)) / (n + k - 2)
    level = statistics.fmean(before.values)
    return max(spread ** 0.5, TYPICAL_ERROR * level) * (1 / n + 1 / k) ** 0.5


def verdict(before: Block, after: Block) -> str:
    e = error(before, after)
    if e is None or before.bpm is None or after.bpm is None:
        return FLOU
    change = after.bpm - before.bpm
    if change < -max(e, SMALLEST * before.bpm):
        return PROGRES
    if change > max(e, SMALLEST * before.bpm):
        return HAUSSE
    return STABLE if e <= MAX_ERROR * before.bpm else FLOU


# ── what follows ────────────────────────────────────────────────────────────

SUIVI, FATIGUE, REGLES = "suivi", "fatigue", "regles"  # why a stable block adds nothing


def next_dose(inp: cp.Inputs, start: date, following: date, targets: dict[date, dict], facts: list[cp.Fact],
              done: dict[date, float], planned: dict[date, float], low: list[date] | tuple = ()) -> str | None:
    """Whether the plan may add a dose after the block `start` → `following` (excluded) that changed nothing: None,
    it may; else why not — REGLES: a plan that never adds (coaching_plan.may_add), or the taper next; SUIVI: under
    SHORT_SHARE of its minutes run (the block says nothing of its dose); FATIGUE: a week eased, an easy session felt
    hard, or low mornings (more load is not the answer to fatigue: Meeusen 2013)."""
    weeks = [start + timedelta(weeks=i) for i in range((following - start).days // 7)]
    if not cp.may_add(inp, following) or any((targets.get(m) or {}).get("reason") == cp.RECOVERY for m in weeks):
        return REGLES  # … nor a block opened by the recovery after a race: compared with a taper, it says little
    meant = sum(planned.get(m, 0) for m in weeks)
    if meant <= 0 or sum(done.get(m, 0) for m in weeks) < cp.SHORT_SHARE * meant:
        return SUIVI
    if (any((targets.get(m) or {}).get("easy") for m in [*weeks, following])
            or any(start <= f.day < following for f in cp.signals(facts))
            or cp.form_week(list(low), following)):
        return FATIGUE
    return None


def _changes(inp: cp.Inputs, following: date) -> bool:
    """Whether a dose from `following` on writes a different plan (its repetitions, its volume)."""
    def drawn(x: cp.Inputs) -> list:
        return [(s.day, s.kind, s.minutes, s.structure) for w in cp.build(x, following) for s in w.sessions]
    return drawn(inp) != drawn(replace(inp, doses=(*inp.doses, following)))


async def _reader(db, user, today: date, zone) -> Reader:
    from app.services import heart_rate_reference as hrr

    sessions = await st.load_sessions(db, user.id, today, zone=zone)
    await st.load_hr_segments(db, user.id, sessions, today - timedelta(days=st.EASY_FIT_DAYS))
    return Reader(points(sessions, hrr.resolve(sessions, today, hrr.profile(user))["reference"], today))


async def settle(db, plan, user, inp: cp.Inputs, facts, done, planned, low, clock) -> bool:
    """On the week that follows a block, its verdict is read and kept on the plan (`block_responses`: {that Monday:
    {"verdict", "dose", "why"}}; never a heart rate), once: a run that arrives late can still settle a FLOU during
    that week. The blocks behind are never judged again: a plan's past never changes its weeks. True when it changed."""
    if inp.sport != cp.RUN:
        return False
    monday = cp.monday_of(clock.today)
    kept = dict(plan.block_responses or {})
    old = kept.get(monday.isoformat())
    if old and old.get("verdict") != FLOU:
        return False
    block = next(((a, b) for a, b in cp.blocks(inp, monday) if b == monday), None)
    if block is None:
        return False
    start, following = block
    reader = await _reader(db, user, clock.today, clock.zone)
    after = reader.block(start, following - timedelta(days=1))
    before = reader.block(start - timedelta(days=BLOCK_DAYS), start - timedelta(days=1))
    new: dict = {"verdict": verdict(before, after), "dose": False}
    if new["verdict"] == STABLE:
        why = next_dose(inp, start, following, cp.week_targets(inp, following), facts, done, planned, low)
        if why is None and not _changes(inp, following):
            why = REGLES  # already at every limit: never said when nothing would move
        new.update({"dose": True} if why is None else {"why": why})
    if new == old:
        return False
    plan.block_responses = {**kept, monday.isoformat(): new}
    return True


# ── the card ────────────────────────────────────────────────────────────────

SAID = {
    PROGRES: "Ton dernier bloc t’a fait progresser : le plan continue comme prévu.",
    HAUSSE: "Cardio plus haut qu’au bloc d’avant : le plan n’ajoute rien.",
    FLOU: "Pas assez de footings comparables pour juger ton dernier bloc : le plan ne change pas.",
}
STABLE_SAID = {
    None: "Pas de progrès net sur ton dernier bloc : le plan monte d’un cran.",
    SUIVI: "Pas de progrès net, mais le bloc a été trop peu couru pour en tenir compte : le plan ne change pas.",
    FATIGUE: "Pas de progrès net, avec des signes de fatigue : le plan n’ajoute rien.",
    REGLES: "Pas de progrès net sur ton dernier bloc : le plan ne change pas.",
}


def pace_label(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def sentence(kept: dict | None) -> str | None:
    if not kept:
        return None
    v = kept.get("verdict")
    if v == STABLE:
        return STABLE_SAID[None if kept.get("dose") else kept.get("why") or REGLES]
    return SAID.get(v or "")


def build_card(reader: Reader, inp: cp.Inputs, today: date, kept: dict | None) -> dict | None:
    """The plan's blocks side by side, « Avant » first: each one's heart rate at the reference pace and its change
    from the one before it. None without a block measured."""
    monday = cp.monday_of(today)
    ended = [(a, b) for a, b in cp.blocks(inp, monday)]
    now = ended[-1][1] if ended else inp.start_monday
    spans = [("Avant", inp.start_monday - timedelta(days=BLOCK_DAYS), inp.start_monday - timedelta(days=1))]
    spans += [(f"Bloc {i}", a, b - timedelta(days=1)) for i, (a, b) in enumerate(ended, start=1)]
    if now <= today:
        spans.append((f"Bloc {len(ended) + 1}", now, today))
    stored = (kept or {}).get(now.isoformat()) if ended else None
    tiles: list[dict] = []
    previous: Block | None = None
    for i, (name, first, last) in enumerate(spans):
        block = reader.block(first, last)
        running = i == len(spans) - 1 and now <= today
        v = verdict(previous, block) if previous is not None and not running else None
        if ended and first == ended[-1][0] and stored:
            v = stored.get("verdict")  # the verdict the plan followed, not a later reading of it
        change = (round(block.bpm) - round(previous.bpm) if block.bpm and previous and previous.bpm else None)
        tiles.append({
            "name": name, "running": running, "bpm": round(block.bpm) if block.bpm else None,
            "change": None if change is None else "=" if change == 0 else f"{'+' if change > 0 else '−'}{abs(change)}",
            "tone": {PROGRES: "up", HAUSSE: "down"}.get(v or "", "flat"),
            "runs": None if block.ready else len(block.values)})
        previous = block
    if reader.pace is None or not any(t["bpm"] for t in tiles):
        return None
    while not tiles[0]["bpm"] and not tiles[0]["running"]:  # nothing to compare with before the first block measured
        tiles.pop(0)
    return {"pace": pace_label(reader.pace), "need": MIN_RUNS, "tiles": tiles[-SHOWN:],
            "text": sentence(stored), "ids": [p.id for p in reader.found]}


CACHE_MAX = 256
_kept: dict[tuple, dict | None] = {}


def forget() -> None:
    _kept.clear()


async def for_athlete(db, user, clock, version: str | None = None) -> dict | None:
    """Santé's card for the athlete's running plan, from the same reading as `settle`; None without one. Read only:
    the verdicts are the ones the plan kept. Kept per athlete, day, state of their data (`version`) and of the plan."""
    from app.services import coaching

    plan = await coaching.get_plan(db, user.id)
    if plan is None or plan.start_monday > clock.today or coaching.plan_sport(plan) != cp.RUN:
        return None
    inp = coaching.inputs(plan, await coaching.goal_light(db, plan))
    key = (user.id, clock.today, version, repr(inp), repr(plan.block_responses))
    if version is not None and key in _kept:
        return _kept[key]
    result = build_card(await _reader(db, user, clock.today, clock.zone), inp, clock.today, plan.block_responses)
    if result is not None:
        result["coros"] = await _from_coros(db, result.pop("ids"))
    if version is not None:
        if len(_kept) >= CACHE_MAX:
            _kept.pop(next(iter(_kept)))
        _kept[key] = result
    return result


async def _from_coros(db, ids: list[int]) -> bool:
    from sqlalchemy import select

    from app.models.activity import Activity

    return (await db.scalar(select(Activity.id).where(
        Activity.id.in_(ids), Activity.coros_activity_id.is_not(None)).limit(1))) is not None
