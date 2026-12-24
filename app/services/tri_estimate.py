"""A triathlon's possible time, from the athlete's form today (docs/page-de-course.md › « Le temps d'un triathlon »).

Owner, 24 Dec 2026: « récupérer des données d'estimations en fonction de la forme ». The results sites forbid the collecting
of their pages; the figures below are those published from the same results, in aggregate. No athlete's result is held.

- Run: the critical speed Coaching reads (services/coaching_pace, services/runner_form) gives the run alone; run after
  the bike it is slower: 12 min run flat out cover 5.8 % less ground after a sprint's bike (PMC6572577, 10 triathletes),
  and 184 amateurs whose best marathon was 193.9 min ran the Ironman's in 257 min (Rüst 2011). (H) in between, a line on
  the logarithm of the distance.
- Swim, bike: the athlete's best outing of 16 weeks brought to the distance by Riegel 1981's law, with his exponents for
  swimming and cycling (his records are 4–16 min and 4–128 min long: beyond, an extension).
- Without such an outing: the Ironman's mean times (687 696 age-group finishers, 2002–2022: PMC11458036), moved to the
  athlete's level by their run, then to the distance by the same law.
- The range: each leg's own error, added as independent errors. Flat course, no weather, a regular race.
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select

from app.models.activity import Activity
from app.services import coaching_pace as cpace
from app.services import runner_form as rf

SWIM_B, BIKE_B = 1.02977, 1.04834  # Riegel 1981, Table 1 (men; swimming, women: 1.03256)
RUN_AFTER_SHORT = (10.0, 1 / (1 - 0.058))
RUN_AFTER_LONG = (42.195, 257 / 193.9)
# (swim, bike, run) minutes, mean and SD, of the Ironman's finishers (3.8 / 180 / 42.2 km)
FINISHERS = {"M": ((77.35, 13.95), (374.7, 48.45), (290.08, 56.57)), "F": ((81.68, 14.35), (406.27, 46.6), (307.47, 53.17))}
IRON = (3.8, 180.0, 42.195)
# (H) how closely the swim and the bike follow the run: the finish times' SD (107 min) needs ≈ 0.7 between bike and run
# when the swim is given 0.5
FOLLOWS = (0.5, 0.7)
Z_MAX = 2.5  # (H) no level read beyond the finishers'
RUN_ERROR = 0.077  # Smyth & Muniz-Pumares 2020, on the marathon
OWN_ERROR = 0.10  # (H) a training outing is not a race
CHANGE_ERROR = 0.3  # (H)
WINDOW_DAYS = 16 * 7
RIDE_MIN_KM, SWIM_MIN_KM = 20.0, 0.4  # (H) shorter says little
PART = 0.25  # (H) … and at least a quarter of the leg
FLAT = 10.0  # (H) metres climbed per km: a hillier ride says little of a flat course
RIDE_KMH, SWIM_KMH = (12.0, 50.0), (1.2, 6.0)  # (H) outside, a wrong recording


def transitions_s(bike_km: float) -> int:
    """T1 + T2. 180 km: what the finishers' mean total leaves (15 min 41 s); shorter: (H) usual times."""
    return 60 * (4 if bike_km < 30 else 6 if bike_km < 60 else 10 if bike_km < 150 else 16)


def _between(x: float, a: tuple[float, float], b: tuple[float, float]) -> float:
    share = min(1.0, max(0.0, math.log(x / a[0]) / math.log(b[0] / a[0])))
    return a[1] + share * (b[1] - a[1])


def run_alone_s(c: cpace.Critical, km: float) -> float:
    five = (5000 - c.d_prime) / c.cs
    if km <= 5:
        return five * km / 5
    if km <= 21.1:
        return five * (km / 5) ** rf.RIEGEL
    half, full = five * (21.1 / 5) ** rf.RIEGEL, rf.marathon_s(c.cs)
    return math.exp(_between(km, (21.1, math.log(half)), (42.195, math.log(full))))


def run_s(c: cpace.Critical, km: float) -> float:
    """The run off the bike."""
    return run_alone_s(c, km) * _between(max(km, 0.1), RUN_AFTER_SHORT, RUN_AFTER_LONG)


def own_s(marks, km: float, b: float, least_km: float, kmh: tuple[float, float]) -> float | None:
    """The best of the athlete's outings (km, seconds), brought to `km`."""
    times = [s * (km / d) ** b for d, s in marks
             if d >= max(least_km, PART * km) and s > 0 and kmh[0] <= d / s * 3600 <= kmh[1]]
    return min(times, default=None)


def _finishers(sex: str | None):
    if sex in FINISHERS:
        return FINISHERS[sex]
    return tuple(tuple((a + b) / 2 for a, b in zip(m, f)) for m, f in zip(FINISHERS["M"], FINISHERS["F"]))


def compute(legs, c: cpace.Critical, rides, swims, sex: str | None = None) -> dict:
    """`legs`: km swum, ridden, run. `rides`, `swims`: (km, seconds)."""
    table = _finishers(sex)
    level = (run_s(c, IRON[2]) / 60 - table[2][0]) / table[2][1]
    level = max(-Z_MAX, min(Z_MAX, level))

    def leg(i: int, key: str, marks, b: float, least_km: float, kmh: tuple[float, float]) -> dict:
        own = own_s(marks, legs[i], b, least_km, kmh)
        if own is not None:
            return {"key": key, "s": own, "own": True, "error": OWN_ERROR}
        mean, sd = table[i]
        minutes = mean + FOLLOWS[i] * level * sd
        return {"key": key, "s": 60 * minutes * (legs[i] / IRON[i]) ** b, "own": False,
                "error": sd * math.sqrt(1 - FOLLOWS[i] ** 2) / mean}

    out = [leg(0, "swim", swims, SWIM_B, SWIM_MIN_KM, SWIM_KMH), leg(1, "bike", rides, BIKE_B, RIDE_MIN_KM, RIDE_KMH)]
    out.append({"key": "run", "s": run_s(c, legs[2]), "own": True, "error": RUN_ERROR})
    change = transitions_s(legs[1])
    total = sum(x["s"] for x in out) + change
    margin = math.sqrt(sum((x["s"] * x["error"]) ** 2 for x in out) + (change * CHANGE_ERROR) ** 2)
    return {"legs": out, "change_s": change, "total_s": total, "low_s": total - margin, "high_s": total + margin}


def rounded(seconds: float) -> int:
    """To the minute under 2 h, to 5 min beyond: no more precise than it is."""
    step = 60 if seconds < 7200 else 300
    return int(round(seconds / step) * step)


async def for_athlete(db, user, legs, today: date) -> dict | None:
    """None without enough runs to read a form (services/coaching_pace)."""
    c = await cpace.for_athlete(db, user.id, today)
    if c is None:
        return None
    since = datetime.combine(today - timedelta(days=WINDOW_DAYS), time(), timezone.utc)
    rows = (await db.execute(select(Activity.sport_type, Activity.distance, Activity.moving_time, Activity.total_elevation_gain)
                             .where(Activity.user_id == user.id, Activity.sport_type.in_(("Ride", "Swim")),
                                    Activity.start_date >= since))).all()
    rides = [(r.distance / 1000, r.moving_time) for r in rows if r.sport_type == "Ride" and r.distance and r.moving_time
             and (r.total_elevation_gain or 0) <= FLAT * r.distance / 1000]
    swims = [(r.distance / 1000, r.moving_time) for r in rows if r.sport_type == "Swim" and r.distance and r.moving_time]
    return compute(legs, c, rides, swims, user.sex)
