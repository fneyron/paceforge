"""Santé › Réserve D′: how much of their reserve above critical speed the athlete emptied in their last hard run
(owner, 2026-12-22: one of the science inventory's automatic tracks, computed only from what the watch already sends:
nothing asked of the athlete). Sources and choices: docs/reserve-d-prime.md.

The critical-speed model (Jones & Vanhatalo 2017): above the critical speed (CS) an athlete spends a finite distance,
D′; below it, D′ comes back. The balance is followed through a run with the differential model of Skiba et al.
2015, which over ground running predicted the time to exhaustion of an intermittent test as well as a model fitted
to running, where the older integral model did not (Vassallo et al. 2020):
- above CS, D′ falls by the distance run beyond CS: (v − CS) × dt;
- below CS, it comes back towards D′₀: D′ = D′₀ − (D′₀ − D′) × exp(−(CS − v) × dt / D′₀).
CS and D′₀ are the athlete's own (coaching_pace, Smyth & Muniz-Pumares 2020), those of the run's day.

Where PaceForge departs from the papers (each marked (H) on its constant):
- speed: the distance stream over SMOOTH_S seconds (GPS noise; the papers read a 10 Hz GPS or a power meter);
- only flat runs (no grade adjustment of the speed: an uphill effort would be under-counted);
- a run counts as hard when its balance fell below HARD_SHARE of D′₀; the card shows the latest within WINDOW_DAYS;
- a balance under zero is the model's own signal that the run was faster than the estimate allows: CS or D′ are
  probably higher now (the estimate reads the 16 weeks before). It is said, never hidden by clipping.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from app.services import coaching_pace as cpace

WINDOW_DAYS = 14  # (H) the latest hard run of the last 2 weeks
SMOOTH_S = 10.0  # (H) the speed over 10 s of the distance stream
MAX_GAP_S = 30.0  # (H) a longer gap in the stream (a pause, a lost signal): spent at rest, D′ comes back
HARD_SHARE = 0.60  # (H) a run whose balance fell under 60 % of D′₀ is a hard run (an interval session, a race)
FLAT_DPLUS_PER_KM = 10.0  # (H) as late_speed: a run of 10 m of climb per km at most
MAX_SPEED = cpace.MAX_STEP_SPEED  # a faster 10 s: a GPS jump, the run is left out
CHART_STEP_S = 15.0  # choix pratique: the curve keeps a point every 15 s
MIN_KM = 2.0  # choix pratique: shorter runs are not read
DIP, RISE = 20.0, 10.0  # (H) an effort: the balance down 20 points of D′₀ from its peak; over once 10 back up


@dataclass(frozen=True)
class Balance:
    minutes: list[float]  # from the start
    share: list[float]  # D′ left, % of D′₀
    lowest: float  # %, may be under 0

    @property
    def dips(self) -> int:
        """The efforts that took the balance down by DIP points of D′₀ or more from its last peak (H); one ends when
        the balance comes back RISE points above its lowest."""
        count, peak, low, inside = 0, 100.0, 100.0, False
        for x in self.share:
            if inside:
                low = min(low, x)
                if x >= low + RISE:
                    inside, peak = False, x
            else:
                peak = max(peak, x)
                if peak - x >= DIP:
                    inside, low, count = True, x, count + 1
        return count


def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def speeds(times, distances) -> list[tuple[float, float]] | None:
    """[(dt s, speed m/s)] along a run, each step's speed that of the SMOOTH_S seconds before it; a gap longer than
    MAX_GAP_S is spent at rest. None for a stream that is not usable (too short, going back, a GPS jump)."""
    n = min(len(times or []), len(distances or []))
    raw_t = [_num(x) for x in (times or [])[:n]]
    raw_d = [_num(x) for x in (distances or [])[:n]]
    if n < 2 or None in raw_t or None in raw_d:
        return None
    t = [x for x in raw_t if x is not None]
    d = [x for x in raw_d if x is not None]
    out, j = [], 0
    for i in range(1, n):
        dt = t[i] - t[i - 1]
        if dt <= 0 or d[i] < d[i - 1]:
            return None
        if dt > MAX_GAP_S:
            out.append((dt, 0.0))
            j = i
            continue
        while j < i - 1 and t[i] - t[j + 1] >= SMOOTH_S:
            j += 1
        v = (d[i] - d[j]) / (t[i] - t[j])
        if v > MAX_SPEED:
            return None
        out.append((dt, v))
    return out


def balance(steps, cs: float, d0: float) -> Balance | None:
    """The D′ balance along a run (Skiba et al. 2015, differential form), in % of D′₀."""
    if not steps or cs <= 0 or d0 <= 0:
        return None
    bal, elapsed, mark = d0, 0.0, -CHART_STEP_S
    minutes, share, lowest = [], [], 100.0
    for dt, v in steps:
        if v > cs:
            bal -= (v - cs) * dt
        else:
            bal = d0 - (d0 - bal) * math.exp(-(cs - v) * dt / d0)
        elapsed += dt
        pct = 100 * bal / d0
        lowest = min(lowest, pct)
        if elapsed - mark >= CHART_STEP_S:
            minutes.append(round(elapsed / 60, 2))
            share.append(round(pct, 1))
            mark = elapsed
    return Balance(minutes, share, lowest)


@dataclass(frozen=True)
class Run:
    day: date
    activity_id: int
    km: float
    balance: Balance
    cs: float
    d0: float


def verdict(lowest: float) -> str:
    """What the lowest point says, in the model's own terms."""
    if lowest < 0:
        return ("Ta réserve est passée sous zéro : tu as couru plus vite que ce que ta vitesse critique actuelle "
                "permet. Elle a sans doute progressé depuis son estimation.")
    if lowest <= 10:
        return "Tu as vidé ta réserve presque entièrement : un effort au maximum de ce que le modèle prévoit."
    return f"Il te restait {lowest:.0f} % de ta réserve au plus bas : une sortie dure, sans aller au bout."


def card(run: Run | None) -> dict:
    if run is None:
        return {"ready": False}
    b = run.balance
    km = f"{run.km:.1f}".replace(".", ",")
    return {
        "ready": True,
        "lowest": f"{b.lowest:.0f}".replace("-", "−"),
        "day": f"{run.day.day}/{run.day.month}",
        "km": km,
        "dips": b.dips,
        "verdict": verdict(b.lowest).replace(" : ", "\u00a0: ").replace(" %", "\u202f%"),
        "d0": f"{run.d0:.0f}",
        "chart": {"minutes": b.minutes, "share": b.share,
                  "titles": [f"{m:.0f} min · {s:.0f} % de ta réserve".replace("-", "−")
                             for m, s in zip(b.minutes, b.share)]},
    }


# ── the loader ──────────────────────────────────────────────────────────────

CACHE_MAX = 256
_kept: dict[tuple, dict | None] = {}


def forget() -> None:
    _kept.clear()


async def for_athlete(db, user, today: date, version: str | None = None) -> dict | None:
    """The card, or None while the athlete has no critical speed today. Kept per athlete, day and state of their
    data (`version`), as late_speed."""
    key = (user.id, today.toordinal(), version)
    if version is not None and key in _kept:
        return _kept[key]
    result = await _build(db, user, today)
    if version is not None:
        if len(_kept) >= CACHE_MAX:
            _kept.pop(next(iter(_kept)))
        _kept[key] = result
    return result


async def _build(db, user, today: date) -> dict | None:
    from sqlalchemy import select

    from app.models.activity import Activity
    from app.services import sante_training as st

    if await cpace.for_athlete(db, user.id, today) is None:
        return None
    sessions = await st.load_sessions(db, user.id, today)
    since = today - timedelta(days=WINDOW_DAYS)
    runs = sorted((s for s in sessions if s.sport in cpace.RUN_SPORTS and since < s.day <= today and not s.indoor
                   and s.km >= MIN_KM and (s.dplus or 0) <= FLAT_DPLUS_PER_KM * s.km),
                  key=lambda s: s.start, reverse=True)
    lo = datetime.combine(since, time(), timezone.utc)
    for s in runs:  # the most recent first: the first hard one is the card's
        row = (await db.execute(select(Activity.streams_data).where(
            Activity.id == s.id, Activity.user_id == user.id, Activity.start_date >= lo - timedelta(days=1)))).first()
        stream = row.streams_data if row and isinstance(row.streams_data, dict) else None
        if not stream:
            continue
        crit = await cpace.for_athlete(db, user.id, s.day)
        steps = speeds(stream.get("time"), stream.get("distance"))
        if crit is None or not steps:
            continue
        found = balance(steps, crit.cs, crit.d_prime)
        if found and found.lowest <= 100 * HARD_SHARE:
            return card(Run(s.day, s.id, s.km, found, crit.cs, crit.d_prime))
    return card(None)
