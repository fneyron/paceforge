"""Santé › Fin de sortie longue: the speed the athlete still holds, working hard, after 90 minutes of a long run, as a
share of their fresh critical speed (owner, 2026-12-21: the first of the science inventory's new tracks, computed only
from what the watch already sends: nothing asked of the athlete). Sources and choices: docs/fin-de-sortie-longue.md.

Why not the heart-rate drift (athlete_profile.decoupling): in 18 marathoners, the drift of HR against speed in the race
did not predict the marathon time (r = −0.06), whereas the fall of the speed at the lactate threshold after 90 min run
at that threshold did: the smaller the fall, the faster the marathon (r = 0.68; −5.5 % on average; Hunter &
Muniz-Pumares 2025). In 14 sub-3 h marathoners it fell by 3.6 % after 90 min and 7.1 % after 120 min (Zanini 2025).
From training data, a durability is read by comparing efforts made fresh with efforts made after accumulating work
(Hunter 2025, review). Here:
- the fresh reference is the critical speed Coaching already reads (coaching_pace, Smyth & Muniz-Pumares 2020), that
  of the long run's own day;
- the late effort: the fastest stretch of 2 km of consecutive km splits that start after 90 minutes of moving time,
  run hard (an average HR in the « Soutenue » zone or above: 80 % of the HR reference, heart_rate_zones), each split's
  speed grade-adjusted by the energy cost of running uphill and downhill (Minetti 2002) between −5 % and +5 %;
- the value: its speed over the critical speed, in %. A long run without such an effort gives none (never a guess).
Every constant marked (H) is PaceForge's, not a study's.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date, timedelta

from app.services import coaching_pace as cpace

LATE_AFTER_MIN = 90.0  # the work before the effort: 90 min (Hunter & Muniz-Pumares 2025; Zanini 2025)
LONG_MIN = 90.0 + 8.0  # (H) a long run that leaves room for the effort after its first 90 min
EFFORT_KM = 2.0  # (H) the effort: 2 km, about 8 min near the threshold (coaching_pace.THRESHOLD's « soutenu », 8 min)
HARD_SHARE = 0.80  # (H) « run hard »: the « Soutenue » zone's floor, 80 % of the HR reference (heart_rate_zones)
MAX_GRADE = 0.05  # (H) a split steeper than ± 5 %: left out (a walk uphill, a brake downhill)
FLAT_DPLUS_PER_KM = 10.0  # (H) splits without a grade (COROS laps): only in a run of 10 m of climb per km at most
SPLIT_MIN_KM = 0.5  # (H) a shorter split (the last one, a lap) is left out (athlete_profile.SPLIT_MIN_KM)
WINDOW_DAYS = cpace.WINDOW_DAYS  # 16 weeks, the critical speed's window
STEADY = 2.0  # (H) points of %: a change of the median smaller than this is « stable » (km splits are noisy)
LAST = 3  # (H) the median of the 3 most recent measures, against that of the 3 before


def minetti_cost(grade: float) -> float:
    """The energy cost of running at a grade (J/kg/m; Minetti et al. 2002, J Appl Physiol 93:1039)."""
    i = grade
    return 155.4 * i ** 5 - 30.4 * i ** 4 - 43.3 * i ** 3 + 46.3 * i ** 2 + 19.5 * i + 3.6


FLAT_COST = minetti_cost(0.0)  # 3.6 J/kg/m


@dataclass(frozen=True)
class Measure:
    day: date
    activity_id: int
    speed: float  # m/s, grade-adjusted
    cs: float  # m/s, the critical speed of that day
    hr: float  # bpm, the effort's average

    @property
    def share(self) -> float:
        """The speed held, in % of the fresh critical speed."""
        return 100 * self.speed / self.cs


def late_effort(splits, hr_floor: float, flat_run: bool = False) -> tuple[float, float] | None:
    """(grade-adjusted speed m/s, average HR) of the fastest EFFORT_KM of consecutive km splits that start after
    LATE_AFTER_MIN minutes, at an average HR of `hr_floor` or more; None without one. `splits`: ((minutes, km, HR,
    grade or None), …) in order (sante_training.Session.splits). A split without a grade counts only in a `flat_run`."""
    rows, elapsed = [], 0.0
    for minutes, km, hr, grade in splits or ():
        start, elapsed = elapsed, elapsed + (minutes or 0)
        if start < LATE_AFTER_MIN:
            continue
        usable = (minutes and minutes > 0 and km and km >= SPLIT_MIN_KM and hr
                  and (abs(grade) <= MAX_GRADE if grade is not None else flat_run))
        # an unusable split breaks the stretch: the effort is consecutive km
        rows.append((minutes, km * minetti_cost(grade or 0.0) / FLAT_COST, km, hr) if usable else None)
    best = None
    for a in range(len(rows)):
        minutes = adjusted = km = beats = 0.0
        for row in rows[a:]:
            if row is None:
                break
            minutes, adjusted, km, beats = minutes + row[0], adjusted + row[1], km + row[2], beats + row[0] * row[3]
            if km >= EFFORT_KM - 1e-9:
                hr = beats / minutes
                speed = adjusted * 1000 / (minutes * 60)
                if hr >= hr_floor and (best is None or speed > best[0]):
                    best = (speed, hr)
                break
    return best


def long_runs(sessions, today: date) -> list:
    """The outdoor runs of the window long enough for a late effort, not hot (heat slows a hard effort: Racinais
    2015; sante_training.is_hot), the oldest first."""
    from app.services import sante_training as st

    since = today - timedelta(days=WINDOW_DAYS)
    return sorted((s for s in sessions if s.sport in st.RUNS and s.minutes >= LONG_MIN and since < s.day <= today
                   and s.hr and not s.indoor and not st.is_hot(s)), key=lambda s: s.start)


def measures(runs, reference: float | None, cs_of) -> list[Measure]:
    """The measures of `runs` (their splits read), oldest first. `reference`: the HR reference (bpm); `cs_of(day)`:
    the critical speed of a day (m/s) or None."""
    if not reference:
        return []
    out = []
    for s in runs:
        flat = bool(s.km) and (s.dplus or 0) <= FLAT_DPLUS_PER_KM * s.km
        found = late_effort(getattr(s, "splits", None), HARD_SHARE * reference, flat)
        cs = cs_of(s.day) if found else None
        if found and cs:
            out.append(Measure(s.day, s.id, found[0], cs, found[1]))
    return out


def _pct(x: float) -> str:
    return f"{x:.0f}"


def card(found: list[Measure]) -> dict:
    """What the card shows: the latest measure, the change of the median, the points."""
    if not found:
        return {"ready": False}
    last = found[-1]
    change = None
    if len(found) >= LAST + 1:
        now = statistics.median(m.share for m in found[-LAST:])
        before = statistics.median(m.share for m in found[-2 * LAST:-LAST])
        change = now - before
    if change is None:
        change_text, tone = f"{len(found)} mesure{'s' if len(found) > 1 else ''} en 16 semaines", "flat"
    elif abs(change) < STEADY:
        change_text, tone = "stable", "flat"
    else:
        change_text = f"{'+' if change > 0 else '−'}{abs(change):.0f} pts".replace(".", ",")
        tone = "up" if change > 0 else "down"
    return {
        "ready": True,
        "share": _pct(last.share),
        "pace": cpace_label(last.speed),
        "day": f"{last.day.day}/{last.day.month}",
        "change_text": change_text,
        "tone": tone,
        "chart": {"labels": [f"{m.day.day}/{m.day.month}" for m in found],
                  "days": [m.day.isoformat() for m in found],  # placed at their date, not side by side
                  "share": [round(m.share, 1) for m in found],
                  "titles": [f"{m.day.day}/{m.day.month} · {_pct(m.share)} % de ta vitesse critique · "
                             f"{cpace_label(m.speed)} /km · {round(m.hr)} bpm" for m in found]},
    }


def cpace_label(speed: float) -> str:
    s = round(1000 / speed)
    return f"{s // 60}:{s % 60:02d}"


# ── the loader ──────────────────────────────────────────────────────────────

CACHE_MAX = 256
_kept: dict[tuple, dict | None] = {}


def forget() -> None:
    _kept.clear()


async def for_athlete(db, user, today: date, version: str | None = None) -> dict | None:
    """The card, or None while the athlete has no critical speed today (then nothing to compare with). Kept per
    athlete, day and state of their data (`version`), as runner_form."""
    key = (user.id, today.toordinal(), version, getattr(user, "max_heart_rate", None), getattr(user, "birth_year", None),
           getattr(user, "birth_date", None))
    if version is not None and key in _kept:
        return _kept[key]
    result = await _build(db, user, today)
    if version is not None:
        if len(_kept) >= CACHE_MAX:
            _kept.pop(next(iter(_kept)))
        _kept[key] = result
    return result


async def _build(db, user, today: date) -> dict | None:
    from app.services import heart_rate_reference as hrr
    from app.services import sante_training as st

    if await cpace.for_athlete(db, user.id, today) is None:
        return None
    sessions = await st.load_sessions(db, user.id, today)
    runs = long_runs(sessions, today)
    await st.load_hr_segments(db, user.id, runs, today - timedelta(days=WINDOW_DAYS))
    reference = hrr.resolve(sessions, today, hrr.profile(user))["reference"]
    # the critical speed of the days that hold an effort only (each estimate reads the runs of 16 weeks)
    days: dict[date, float | None] = {}
    for s in measures(runs, reference, lambda day: 1.0):
        if s.day not in days:
            c = await cpace.for_athlete(db, user.id, s.day)
            days[s.day] = c.cs if c else None
    return card(measures(runs, reference, days.get))
