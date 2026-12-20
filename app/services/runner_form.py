"""Santé › Forme de coureur (owner, 2026-12-20: « Votre forme de coureur dans le temps : courbe de vitesse critique
sur 16 semaines et temps possibles »). The critical speed Coaching already reads for its targets
(services/coaching_pace, Smyth & Muniz-Pumares 2020), shown: its pace week after week, and the race times it gives.

- The curve: one point a week, the critical speed of the 16 weeks before that day (the same estimate as Coaching's,
  same window, same rules); a week without enough runs has no point.
- 5 km: the athlete's own distance-time line, t = (d − D′) / CS. The line describes efforts of about 2 to 30 min
  (Jones & Vanhatalo 2017); a 5 km sits inside it.
- 10 km and semi-marathon: from that 5 km by Riegel's endurance law, t₂ = t₁ × (d₂ / d₁)^1.06 (Riegel 1981). The
  critical-speed line is not used past 30 min: it would hold CS for ever.
- Marathon: Smyth & Muniz-Pumares 2020 measured it on the same estimate, in 25 000 recreational runners: the marathon
  is run at 93.0 % of CS for a 2h30 finish and 78.9 % for 6 h and over, in a straight line between (R² ≥ 0.98); the
  time is the one that agrees with its own share. Their error on the time: 7.7 %.
A possible time is never a promise: it assumes a flat course, a fresh athlete and a race run at an even pace.
"""
from __future__ import annotations

from datetime import date, timedelta

from app.services import coaching_pace as cpace

WEEKS = 16  # the curve's weeks (the estimate's own window)
TREND_WEEKS = 8  # the change is read against 8 weeks ago (the earliest point when later)
RIEGEL = 1.06  # Riegel 1981
# Smyth & Muniz-Pumares 2020, Figure 3: marathon speed as a share of CS against the finish time (minutes)
MARATHON_FAST = (150.0, 0.930)
MARATHON_SLOW = (360.0, 0.789)
DISTANCES = ((5000, "5 km"), (10000, "10 km"), (21097.5, "Semi"), (42195, "Marathon"))
CACHE_MAX = 256
_kept: dict[tuple, dict | None] = {}


def forget() -> None:
    _kept.clear()


def pace(speed: float) -> str:
    """« 4:12 » (min:s per km)."""
    s = round(1000 / speed)
    return f"{s // 60}:{s % 60:02d}"


def clock(seconds: float) -> str:
    """« 21:30 » under an hour, « 1h40 » beyond."""
    s = round(seconds)
    if s < 3600:
        return f"{s // 60}:{s % 60:02d}"
    m = round(s / 60)
    return f"{m // 60}h{m % 60:02d}"


def marathon_share(minutes: float) -> float:
    (t0, p0), (t1, p1) = MARATHON_FAST, MARATHON_SLOW
    if minutes <= t0:
        return p0
    if minutes >= t1:
        return p1
    return p0 + (p1 - p0) * (minutes - t0) / (t1 - t0)


def marathon_s(cs: float) -> float:
    """The marathon time that agrees with its own share of CS (a fixed point, reached in a few steps)."""
    t = 42195 / (0.85 * cs)
    for _ in range(50):
        nxt = 42195 / (marathon_share(t / 60) * cs)
        if abs(nxt - t) < 0.5:
            return nxt
        t = nxt
    return t


def times(c: cpace.Critical) -> list[dict]:
    five = (5000 - c.d_prime) / c.cs
    out = []
    for d, label in DISTANCES:
        if d == 5000:
            s = five
        elif d == 42195:
            s = marathon_s(c.cs)
        else:
            s = five * (d / 5000) ** RIEGEL
        out.append({"label": label, "time": clock(s), "seconds": round(s)})
    return out


async def runner_form(db, user_id: int, today: date, version: str | None = None) -> dict | None:
    """The card, or None while the estimate of today has no value (fewer than 24 runs in 16 weeks, or not the
    distances it needs). Kept per athlete, day and state of their data (`version`)."""
    key = (user_id, today.toordinal(), version)
    if version is not None and key in _kept:
        return _kept[key]
    now = await cpace.for_athlete(db, user_id, today)
    card = None
    if now is not None:
        days = [today - timedelta(weeks=k) for k in range(WEEKS - 1, -1, -1)]
        points = []
        for day in days[:-1]:
            c = await cpace.for_athlete(db, user_id, day)
            points.append(c.cs if c else None)
        points.append(now.cs)
        # the earliest estimate of the last 8 weeks, before today: none yet, no trend (not « stable »)
        then = next((v for d, v in zip(days[:-1], points[:-1]) if v and (today - d).days <= TREND_WEEKS * 7), None)
        change = round((now.cs / then - 1) * 100, 1) if then else None
        if change is None:
            change_text, tone = "pas encore d'historique sur 8 semaines", "flat"
        elif abs(change) < 1:
            change_text, tone = "stable sur 8 semaines", "flat"
        else:
            change_text = f"{'+' if change > 0 else '−'}{abs(change):.1f}".replace(".", ",") + " % en 8 semaines"
            tone = "up" if change > 0 else "down"
        card = {
            "pace": pace(now.cs),
            "change": change,
            "change_text": change_text,
            "tone": tone,
            "times": times(now),
            "chart": {"labels": [f"{d.day}/{d.month}" for d in days],
                      "pace": [round(1000 / v) if v else None for v in points],
                      "titles": [f"Semaine du {d.day}/{d.month} · " + (f"{pace(v)} /km" if v else "pas assez de sorties")
                                 for d, v in zip(days, points)]},
        }
    if version is not None:
        if len(_kept) >= CACHE_MAX:
            _kept.pop(next(iter(_kept)))
        _kept[key] = card
    return card
