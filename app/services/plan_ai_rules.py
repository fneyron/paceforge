"""Coaching › the AI adjustment's envelope and its validator (docs/coaching.md › « L’ajustement par une IA »). Pure:
no database, no clock, no network — the same frame and the same proposal always keep the same changes.

« The AI chooses, the rules bound. » The rule-based plan (coaching_plan) stays the floor and the envelope: the AI
proposes changes to the next 14 days, and every change is checked here against the plan's own rules before anything
is written. A change that breaks one is dropped (with its code, logged); nothing valid left, the rule-based plan
stands as it is. No new training rule is made here: each bound below is one of coaching_plan's constants or rules,
named on its line; the few numbers of this module's own are marked (H) or « choix pratique », as coaching_plan's.

What the AI may touch: a session the rules may rewrite and nobody touched (coaching.replaceable: generated, still
planned, not pinned, not changed by a low morning or a run's answer), never the fixed session, never the race —
so a session is never adjusted twice, by the rules and by the AI.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from app.services import coaching_plan as cp

# ── this module's own numbers ───────────────────────────────────────────────
HORIZON_DAYS = 14  # choix pratique: the AI sees and changes the next 14 days (two weeks of the plan)
MAX_CHANGES = 6  # choix pratique: at most 6 changes kept per call — the plan stays the rules' plan, adjusted
REASON_MAX = 140  # choix pratique: one sentence, read on a phone
PACE_TOL = 0.03  # (H) chiffre: a pace target may stray 3 % outside the athlete's own band (the bands are H too)
HR_TOL = 3  # (H) chiffre: a heart-rate target may stray 3 bpm outside the zone of its level
PACE_SLOWEST = 15 * 60  # choix pratique: no pace slower than 15:00 /km is a running target
UNDONE_DAYS = 14  # choix pratique: a session whose adjustment the athlete took back is not changed again for 14 days
FORBIDDEN_WORDS = ("coach",)  # the word is never shown (docs/coaching.md)

ACTIONS = ("keep", "move", "duration", "kind", "targets", "cancel", "add")
ADD_KINDS = (cp.FOOTING, cp.RECUP)  # « add an easy run », nothing harder


@dataclass(frozen=True)
class Slot:
    """A session as the validator reads it. `ref`: its reference in this call (« S1 »…, never a database id);
    `free`: the AI may change it (see the module); `why`: why not, in a word, for the dossier."""
    ref: str
    id: int | None
    day: date
    kind: str
    minutes: int
    structure: dict | None
    status: str  # planned | done | missed | cancelled
    free: bool = False
    why: str | None = None


@dataclass(frozen=True)
class WeekBound:
    """One week of the plan as the rules wrote it (coaching_plan.Week): its target minutes, the longest a session
    may be (`limit`, Frandsen 2025's rule, session_limit), its phase, the quality sessions it may hold
    (week_quality, two at most: Seiler & Tønnessen 2009)."""
    monday: date
    target: int
    limit: int | None
    phase: str
    quality: int


@dataclass(frozen=True)
class Paces:
    """The athlete's paces, s/km, as coaching_pace reads them from their critical speed: easy « pas plus vite
    que », threshold (fast, slow), « vite » efforts of 3 min or more (fast, slow)."""
    easy_cap: float
    threshold: tuple[float, float]
    vo2max: tuple[float, float]


@dataclass(frozen=True)
class Frame:
    """What every change is checked against: today, the 14 days, the days the plan writes on (days_used: the days
    available and the fixed session's, NOVICE_MAX_DAYS for a « débutant »), the days the athlete is not available
    (« Je ne suis pas disponible », the agenda's absences), the race day, the weeks, the long run's cap
    (long_cap_of), the « débutant »'s easy weeks, the athlete's paces and heart-rate bounds by level (None: no
    target of that kind may be set), the sessions whose adjustment was taken back."""
    today: date
    days: tuple[int, ...]
    weeks: dict[date, WeekBound]
    long_cap: int
    unavailable: frozenset[date] = frozenset()
    race_day: date | None = None
    easy_until: date | None = None  # a « débutant »: no quality session before this Monday (NOVICE_EASY_WEEKS)
    paces: Paces | None = None
    hr: dict[int, tuple[int, int]] | None = None  # level → (low, high) bpm
    undone: frozenset[int] = frozenset()
    trail: bool = True  # the race is a trail (its Spécifique phase's templates: BY_PHASE["specifique_trail"])

    @property
    def horizon(self) -> date:
        return self.today + timedelta(days=HORIZON_DAYS - 1)


@dataclass
class Outcome:
    """What the validator kept — (the slot before, the slot after, the change) in order — and what it dropped,
    (the change, the code of the bound it broke)."""
    kept: list[tuple[Slot | None, Slot, object]] = field(default_factory=list)
    dropped: list[tuple[object, str]] = field(default_factory=list)


# ── the envelope, as the dossier says it to the AI ─────────────────────────

def envelope(frame: Frame, beginner: bool) -> dict:
    """The moves allowed and the bounds the validator enforces, in numbers: what the AI is told (and the exact
    same values this module checks)."""
    return {
        "actions": {
            "keep": "rien à changer (inutile de le dire)",
            "move": "déplacer une séance à une autre date (champ date)",
            "duration": "changer la durée (champ minutes)",
            "kind": "changer le type (champ kind ; pour seance/cotes, champ template et reps)",
            "targets": "changer les cibles : reps (même template), pace_fast_s/pace_slow_s (s/km), hr_low/hr_high",
            "cancel": "annuler une séance",
            "add": "ajouter un footing ou une récup sur un jour libre (champs date, kind, minutes)",
        },
        "bounds": {
            "only_changeable_sessions": "seulement les séances marquées changeable=true",
            "window": [frame.today.isoformat(), frame.horizon.isoformat()],
            "max_changes": MAX_CHANGES,
            "running_weekdays": list(frame.days),
            "unavailable_days": sorted(d.isoformat() for d in frame.unavailable),
            "race_day_untouchable": frame.race_day.isoformat() if frame.race_day else None,
            "one_session_per_day": True,
            "max_running_days_per_week": 6,
            "min_session_minutes": cp.MIN_SESSION,
            "minutes_step": cp.STEP,
            "max_session_minutes_per_week": {m.isoformat(): w.limit for m, w in sorted(frame.weeks.items())},
            "long_run_cap_minutes": frame.long_cap,
            "no_long_run_days_before_race": cp.NO_LONG_BEFORE_RACE,
            "week_minutes_never_above": {m.isoformat(): w.target for m, w in sorted(frame.weeks.items())},
            "hard_share_max": cp.HARD_SHARE,
            "quality_sessions_max_per_week": {m.isoformat(): w.quality for m, w in sorted(frame.weeks.items())},
            "never_two_hard_days_in_a_row": sorted(cp.HARD),
            "taper_weeks_only_lighter": sorted(m.isoformat() for m, w in frame.weeks.items() if w.phase == "affutage"),
            "beginner_easy_only_until": frame.easy_until.isoformat() if beginner and frame.easy_until else None,
            "templates": {k: {"kind": v[0], "effort_min": v[1], "recovery_min": v[2], "reps": [v[4], v[5]]}
                          for k, v in cp.TEMPLATES.items()},
            "templates_by_week": {m.isoformat(): list(dict.fromkeys(phase_templates(w.phase, frame.trail)))
                                  for m, w in sorted(frame.weeks.items())},
            "pace_tolerance": PACE_TOL,
            "hr_tolerance_bpm": HR_TOL,
            "pace_targets_allowed": frame.paces is not None,
            "hr_targets_allowed": frame.hr is not None,
            "no_pace_on_hills": True,
            "no_hr_on_efforts_under_minutes": cp.LAG_MIN,
            "reason_max_chars": REASON_MAX,
        },
    }


# ── helpers ─────────────────────────────────────────────────────────────────

def is_hard(slot: Slot) -> bool:
    """A hard day as the rules count it (coaching_plan.HARD: quality, hills, long run, race); the fixed session and a
    run declared « une séance intense » are quality sessions."""
    return slot.status in ("planned", "done") and slot.kind in cp.HARD


def live(slot: Slot) -> bool:
    return slot.status in ("planned", "done")


def bloc(structure: dict | None) -> dict | None:
    return next((s for s in (structure or {}).get("steps", []) if s.get("t") == "bloc"), None)


def level_of(slot: Slot) -> int:
    b = bloc(slot.structure)
    return int(b.get("level", 3)) if b else cp.main_level(slot.kind, slot.structure)


def pairs(slots: list[Slot]) -> set[tuple[date, date]]:
    """The pairs of consecutive hard days (Stanley 2013: never two in a row)."""
    hard = {s.day for s in slots if is_hard(s)}
    return {(d, d + timedelta(days=1)) for d in hard if d + timedelta(days=1) in hard}


def week_stats(slots: list[Slot], monday: date) -> dict:
    """A week's training minutes (the race left out), hard minutes, quality sessions and running days."""
    mine = [s for s in slots if live(s) and cp.monday_of(s.day) == monday]
    return {"minutes": sum(s.minutes for s in mine if s.kind != cp.RACE),
            "long": sum(1 for s in mine if s.kind == cp.LONG),
            "hard": sum(cp.hard_minutes(s.structure) for s in mine),
            "quality": sum(1 for s in mine if s.kind in (cp.QUALITY, cp.HILLS)),
            "days": len({s.day for s in mine})}


def _reason_ok(reason: str) -> bool:
    text = " ".join(str(reason or "").split())
    return bool(text) and len(text) <= REASON_MAX and not any(w in text.lower() for w in FORBIDDEN_WORDS)


def _date(value) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _within(value: float, lo: float, hi: float, tol: float) -> bool:
    return lo - tol <= value <= hi + tol


# ── the targets ─────────────────────────────────────────────────────────────

def pace_band(frame: Frame, slot: Slot) -> tuple[float, float] | None:
    """The band a pace target of this session must sit in (s/km, fast then slow), as coaching_view.target gives
    paces: the threshold band for « soutenu » efforts, the V̇O2max band for « vite » ones, « not faster than the easy
    cap » for easy runs; None where the plan gives no pace (hills, a long run with a climb, the fixed session, the
    race) or without the athlete's critical speed."""
    p = frame.paces
    if p is None or cp.is_held(slot.structure) or slot.kind in (cp.RACE, cp.HILLS):
        return None
    level, b = level_of(slot), bloc(slot.structure)
    if b is not None and slot.kind == cp.QUALITY:
        return p.vo2max if level >= 4 else p.threshold if level == 3 else None
    if b is None and slot.kind in (cp.FOOTING, cp.RECUP, cp.LONG) and level <= 2 \
            and not (slot.structure or {}).get("climb"):
        return (p.easy_cap, PACE_SLOWEST)
    return None


def hr_band(frame: Frame, slot: Slot) -> tuple[int, int] | None:
    """The band a heart-rate target must sit in: the zone of the session's level (coaching_plan.HR_ZONES, the app's
    zones), 90–95 % for « vite » efforts (HR_FAST); None for efforts under LAG_MIN (the heart rate lags), the fixed
    session, the race, or without a known maximum."""
    if frame.hr is None or cp.is_held(slot.structure) or slot.kind == cp.RACE:
        return None
    b = bloc(slot.structure)
    if b is not None and float(b.get("effort") or 0) < cp.LAG_MIN:
        return None
    level = level_of(slot)
    if level >= 4 and b is None:
        return None
    return frame.hr.get(min(level, 4))


def check_targets(frame: Frame, slot: Slot, cible: dict) -> str | None:
    """A target set by the AI against the athlete's own bands, with PACE_TOL / HR_TOL; the error code or None."""
    pace = cible.get("pace")
    if pace is not None:
        band = pace_band(frame, slot)
        if band is None:
            return "pace_not_allowed"
        fast, slow = pace
        if not 0 < fast <= slow <= PACE_SLOWEST:
            return "pace_order"
        lo, hi = band[0] * (1 - PACE_TOL), band[1] * (1 + PACE_TOL)
        easy = band[1] == PACE_SLOWEST
        if fast < lo or (not easy and slow > hi):
            return "pace_outside_zone"
    hr = cible.get("hr")
    if hr is not None:
        band_hr = hr_band(frame, slot)
        if band_hr is None:
            return "hr_not_allowed"
        low, high = hr
        if not 0 < low < high:
            return "hr_order"
        if not (_within(low, *band_hr, HR_TOL) and _within(high, *band_hr, HR_TOL)):
            return "hr_outside_zone"
    return None


# ── one change ──────────────────────────────────────────────────────────────

def phase_templates(phase: str, trail: bool) -> tuple[str, ...]:
    """The quality sessions the rules write in a phase (coaching_plan.BY_PHASE; Spécifique by the race's ground)."""
    if phase == "specifique":
        return cp.BY_PHASE["specifique_trail" if trail else "specifique_route"]
    return cp.BY_PHASE.get(phase, ())


def _quality(key: str | None, reps: int | None, phase: str | None, trail: bool) -> tuple[str, int, dict] | str:
    """A quality session of `key` (a template of the week's phase, coaching_plan.BY_PHASE; `phase` None: the
    session's own template, kept) with `reps` (within the template's fewest and most); the error code otherwise."""
    if key not in cp.TEMPLATES:
        return "template_unknown"
    if phase is not None and key not in phase_templates(phase, trail):
        return "template_not_in_phase"
    lo, hi = cp.TEMPLATES[key][4], cp.TEMPLATES[key][5]
    n = lo if reps is None else int(reps)
    if not lo <= n <= hi:
        return "reps_outside_template"
    return cp.quality_session(key, n)


def build(frame: Frame, slots: list[Slot], change) -> tuple[Slot | None, Slot] | str:
    """The session a change asks for — (before, after) — or the code of the first bound it breaks on its own."""
    action = getattr(change, "action", None)
    if action not in ACTIONS or action == "keep":
        return "nothing"
    if not _reason_ok(getattr(change, "reason", "")):
        return "reason"
    today = frame.today
    if action == "add":
        day = _date(change.date)
        kind = change.kind
        if day is None or kind not in ADD_KINDS or change.minutes is None:
            return "add_fields"
        minutes = int(change.minutes)
        after = Slot(f"N{len(slots) + 1}", None, day, kind, minutes, cp.steady(minutes, 1 if kind == cp.RECUP else 2),
                     "planned")
        return None, after
    before = next((s for s in slots if s.ref == change.ref), None)
    if before is None:
        return "unknown_session"
    if not before.free or before.status != "planned":
        return "not_changeable"
    if before.id is not None and before.id in frame.undone:
        return "undone_by_athlete"
    if not today <= before.day <= frame.horizon:
        return "outside_window"
    week = frame.weeks.get(cp.monday_of(before.day))
    phase = week.phase if week else ""
    if action == "move":
        day = _date(change.date)
        if day is None or day == before.day:
            return "move_date"
        return before, replace(before, day=day)
    if action == "duration":
        if change.minutes is None:
            return "duration_fields"
        minutes = int(change.minutes)
        if before.kind in (cp.QUALITY, cp.HILLS) and bloc(before.structure) is not None:
            return "duration_of_quality"  # its length follows its repetitions (« targets »)
        level = cp.main_level(before.kind, before.structure)
        structure = {**cp.steady(minutes, level), **{k: v for k, v in (before.structure or {}).items()
                                                      if k in ("climb", "cible")}}
        return before, replace(before, minutes=minutes, structure=structure)
    if action == "kind":
        kind = change.kind
        if kind not in cp.EDITABLE or kind == before.kind and kind not in (cp.QUALITY, cp.HILLS):
            return "kind_fields"
        if kind in (cp.QUALITY, cp.HILLS):
            made = _quality(change.template, change.reps, phase, frame.trail)
            if isinstance(made, str):
                return made
            made_kind, minutes, structure = made
            if made_kind != kind:
                return "template_kind"
            return before, replace(before, kind=kind, minutes=minutes, structure=structure)
        minutes = int(change.minutes) if change.minutes is not None else before.minutes
        level = 1 if kind == cp.RECUP else 2
        return before, replace(before, kind=kind, minutes=minutes, structure=cp.steady(minutes, level))
    if action == "targets":
        structure = dict(before.structure or {})
        minutes = before.minutes
        if change.reps is not None:
            key = structure.get("key")
            if key not in cp.TEMPLATES or bloc(structure) is None:
                return "reps_without_repetitions"
            made = _quality(key, change.reps, None, frame.trail)
            if isinstance(made, str):
                return made
            _kind, minutes, rebuilt = made
            structure = {**rebuilt, **{k: v for k, v in structure.items() if k in ("climb", "cible")}}
        pace = None
        if change.pace_fast_s is not None or change.pace_slow_s is not None:
            if change.pace_fast_s is None or change.pace_slow_s is None:
                return "pace_fields"
            pace = [int(change.pace_fast_s), int(change.pace_slow_s)]
        hr = None
        if change.hr_low is not None or change.hr_high is not None:
            if change.hr_low is None or change.hr_high is None:
                return "hr_fields"
            hr = [int(change.hr_low), int(change.hr_high)]
        if change.reps is None and pace is None and hr is None:
            return "targets_fields"
        if pace is not None or hr is not None:
            cible = dict(structure.get("cible") or {})
            if pace is not None:
                cible["pace"] = pace
            if hr is not None:
                cible["hr"] = hr
            structure["cible"] = cible
        after = replace(before, minutes=minutes, structure=structure)
        error = check_targets(frame, after, {"pace": pace, "hr": hr})
        return error or (before, after)
    if action == "cancel":
        return before, replace(before, status="cancelled")
    return "nothing"


def check(frame: Frame, slots: list[Slot], before: Slot | None, after: Slot) -> str | None:
    """The bounds a change must keep once applied to `slots` (the plan as the changes kept so far left it); the code
    of the first one broken, or None."""
    today = frame.today
    rest = [s for s in slots if not (before is not None and s.ref == before.ref)]
    new = rest + [after]
    if after.status == "cancelled":
        week = cp.monday_of(after.day)
        if frame.weeks.get(week) is None:
            return "outside_plan"
        return _week_rules(frame, slots, new, {week})
    # the day: in the window, never the race's, a day the plan writes on that the athlete keeps free, alone
    if not today <= after.day <= frame.horizon:
        return "outside_window"
    if frame.race_day is not None and after.day == frame.race_day:
        return "race_day"
    moved = before is None or before.day != after.day
    if moved:
        if after.day in frame.unavailable:
            return "unavailable_day"
        if after.day.weekday() not in frame.days:
            return "not_a_running_day"
    if any(live(s) and s.day == after.day for s in rest):
        return "one_session_per_day"
    bound = frame.weeks.get(cp.monday_of(after.day))
    if bound is None:
        return "outside_plan"
    # the session's length: in steps of 5, no shorter than 30 min (Garber 2011), no longer than the week's limit
    # (Frandsen 2025) unless it was already and gets no longer, the long run under its cap and never from J-3
    if after.minutes % cp.STEP or after.minutes < cp.MIN_SESSION or after.minutes > 600:
        return "minutes"
    grows = before is None or after.minutes > before.minutes
    if bound.limit is not None and after.minutes > bound.limit and grows:
        return "longer_than_limit"
    if after.kind == cp.LONG:
        if after.minutes > frame.long_cap and grows:
            return "long_cap"
        if frame.race_day is not None and 0 < (frame.race_day - after.day).days <= cp.NO_LONG_BEFORE_RACE:
            return "long_before_race"
    # a « débutant »: easy only for the plan's first weeks (NOVICE_EASY_WEEKS)
    harder = after.kind in (cp.QUALITY, cp.HILLS) and (before is None or before.kind not in (cp.QUALITY, cp.HILLS))
    if harder and frame.easy_until is not None and cp.monday_of(after.day) < frame.easy_until:
        return "beginner_easy_weeks"
    # Affûtage: only lighter — never longer, never harder, nothing added (Bosquet 2007)
    if bound.phase == "affutage":
        if before is None:
            return "taper_add"
        if grows or (after.kind in cp.HARD and before.kind not in cp.HARD) or \
                cp.hard_minutes(after.structure) > cp.hard_minutes(before.structure):
            return "taper_heavier"
    weeks = {cp.monday_of(after.day)} | ({cp.monday_of(before.day)} if before is not None else set())
    return _week_rules(frame, slots, new, weeks)


def _week_rules(frame: Frame, old: list[Slot], new: list[Slot], weeks: set[date]) -> str | None:
    """The week's rules, each against what the week held before the change (a week the athlete or the rules already
    took past a bound is never refused for it, only never made worse): six running days at most, never above the
    week's target (the progression: GROWTH, LIGHT_FACTOR, the adaptations), the hard share (HARD_SHARE), the quality
    sessions it may hold, and never two hard days in a row (Stanley 2013)."""
    for monday in weeks:
        week = frame.weeks.get(monday)
        if week is None:
            return "outside_plan"
        a, b = week_stats(old, monday), week_stats(new, monday)
        if b["days"] > max(6, a["days"]):
            return "six_days"
        if b["minutes"] > max(week.target, a["minutes"]):
            return "week_above_target"
        if b["hard"] > max(cp.HARD_SHARE * b["minutes"], a["hard"]) + 1e-9 and b["hard"] > a["hard"]:
            return "hard_share"
        if b["quality"] > max(week.quality, a["quality"]):
            return "quality_count"
        if b["long"] > max(1, a["long"]):  # one long run a week, as week_sessions writes it
            return "long_count"
    if not pairs(new) <= pairs(old):
        return "two_hard_days"
    return None


def validate(frame: Frame, slots: list[Slot], changes: list) -> Outcome:
    """Every change in order, each against the plan as the changes kept before it left it; at most MAX_CHANGES kept,
    one change per session."""
    out = Outcome()
    work = list(slots)
    touched: set[str] = set()
    for change in changes:
        if getattr(change, "action", None) == "keep":
            continue
        if len(out.kept) >= MAX_CHANGES:
            out.dropped.append((change, "too_many"))
            continue
        made = build(frame, work, change)
        if isinstance(made, str):
            out.dropped.append((change, made))
            continue
        before, after = made
        if before is not None and before.ref in touched:
            out.dropped.append((change, "one_change_per_session"))
            continue
        error = check(frame, work, before, after)
        if error:
            out.dropped.append((change, error))
            continue
        work = [s for s in work if not (before is not None and s.ref == before.ref)] + [after]
        touched.add(after.ref)
        out.kept.append((before, after, change))
    return out


def hr_levels(rows: list[dict] | None, reference: float | None) -> dict[int, tuple[int, int]] | None:
    """The heart-rate bounds by level from the app's five zones (heart_rate_zones.running_zones rows): levels 1–3 by
    coaching_plan.HR_ZONES, level 4 at HR_FAST of the maximum — what coaching_view.hr_range shows."""
    if not rows or not reference:
        return None
    out = {level: (rows[a - 1]["low"], rows[b - 1]["high"]) for level, (a, b) in cp.HR_ZONES.items()}
    out[4] = (math.ceil(reference * cp.HR_FAST[0] / 100), math.ceil(reference * cp.HR_FAST[1] / 100))
    return out
