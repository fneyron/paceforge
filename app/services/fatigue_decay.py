"""Santé › Récupération après l’effort: how long a training load keeps showing in the athlete's own nights, fitted on
them alone (owner, 2026-12-21: the third track of the science inventory; nothing is asked of the athlete). Sources,
choices, simulations and limits: docs/recuperation-apres-effort.md.

Not the classic fitness-fatigue model. Its two components fitted per athlete are not identifiable: the parameters'
confidence intervals are wide and correlated (Hellard 2006), and adding the fatigue component does not improve the
prediction of a performance, in two datasets (Marchal 2025). A performance is also measured a few times a month at best.
What is kept of it: ONE exponential decay (one time constant, one gain), on an outcome measured every night, the
heart-rate variability, as Williams 2018 did (the model fitted on 4 weeks, checked on the next 4):

    ln(HRV of the morning of day d) = c − gain × W(d)     W: the load up to the day before, decaying with a time
                                                          constant tau; both read against their last 60 days

and it is shown only when it proves itself on nights it has not seen (Imbach 2022: generalisation first):
- fitted on the past, scored on the following nights, in 4 steps; it must do better than « no link »;
- and better than the same load history shifted in time (a circular shift: the same weeks, the wrong dates), 95 times
  out of 100: two series that both drift would otherwise look linked;
- with a time constant known within a factor of 6.
Descriptive: it changes no index, no plan. The plan already reads the nights themselves (sante.morning_index); this
load would be the same session counted twice (docs/recovery-cumulative.md). Every (H) is PaceForge's, not a study's.
"""
from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass
from datetime import date, timedelta
from functools import partial

import anyio

TAUS = (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 7.0, 9.0, 11.0, 14.0, 18.0, 21.0)  # (H) days: the constants tried
FIT_DAYS = 365  # (H) the last 12 months
MIN_NIGHTS = 180  # (H) under it, the simulations read a link that is not there too often, and the constant is vague
BASE_NIGHTS, BASE_MIN = 60, 14  # (H) a night against the mean of its 60 days before (nights.BAND_DAYS), 14 at least
WARM_DAYS = 90  # the load read before the first night: e^(−90/21) ≈ 1 % of the start remains
FOLDS = 4  # (H) the second half of the nights, in 4 steps
SHIFTS, ALPHA = 99, 0.05  # the circular shifts, and the share of them allowed to do as well
SHIFT_MIN = 30  # (H) days: a shorter shift would keep part of the real link
MAX_RATIO = 6.0  # (H) the interval of tau: beyond this factor between its ends, nothing worth saying
GONE = 0.8  # (H) « effacée à 80 % »: what the headline counts
CURVE_DAYS = 14
SKIP = frozenset({"altitude", "tz", "jetlag", "alert"})  # nights moved by something else than the load (nights.CONTEXT)


@dataclass(frozen=True)
class Fit:
    tau: float  # days
    low: float
    high: float
    nights: int

    def days(self, tau: float | None = None) -> float:
        """Days until GONE of a load has faded."""
        return -(self.tau if tau is None else tau) * math.log(1 - GONE)


def waves(load: list[float], tau: float) -> list[float]:
    """The decayed load each morning: every day before it, never the day itself."""
    keep, out = math.exp(-1 / tau), []
    level = statistics.fmean(load) if load else 0.0
    for x in load:
        out.append(level)
        level = keep * level + (1 - keep) * x
    return out


def against_usual(wave: list[float]) -> list[float]:
    """Each day's decayed load less its mean over the BASE_NIGHTS days before, as `residuals` reads the nights: the
    slow part taken off one side only would make every constant look shorter than it is."""
    out, total = [], 0.0
    for i, x in enumerate(wave):
        out.append(x - total / min(i, BASE_NIGHTS) if i else 0.0)
        total += x - (wave[i - BASE_NIGHTS] if i >= BASE_NIGHTS else 0.0)
    return out


def residuals(values: list[float | None]) -> list[float | None]:
    """ln of each night less the mean of ln over the BASE_NIGHTS days before it: only the past is read."""
    logs = [math.log(v) if v and v > 0 else None for v in values]
    out: list[float | None] = []
    total, count = 0.0, 0
    for i, x in enumerate(logs):
        out.append(x - total / count if x is not None and count >= BASE_MIN else None)
        if x is not None:
            total, count = total + x, count + 1
        gone = logs[i - BASE_NIGHTS] if i >= BASE_NIGHTS else None
        if gone is not None:
            total, count = total - gone, count - 1
    return out


def _sums(x: list[float], y: list[float]) -> list[tuple[float, float, float]]:
    """Running (Σx, Σxy, Σx²)."""
    a = b = c = 0.0
    out = [(a, b, c)]
    for u, v in zip(x, y):
        a, b, c = a + u, b + u * v, c + u * u
        out.append((a, b, c))
    return out


def _line(sx: float, sy: float, sxy: float, sxx: float, syy: float, n: int) -> tuple[float, float, float]:
    """(slope, intercept, residual sum of squares), the slope never above 0: a load lowers the HRV or does nothing."""
    vx, cxy = sxx - sx * sx / n, sxy - sx * sy / n
    slope = min(0.0, cxy / vx) if vx > 1e-12 else 0.0
    return slope, (sy - slope * sx) / n, syy - sy * sy / n - 2 * slope * cxy + slope * slope * vx


def _skill(xs: list[list[float]], y: list[float]) -> float:
    """1 − the squared error on unseen nights over that of « no link » (the past mean): above 0, it predicts."""
    n = len(y)
    sy, syy = [0.0], [0.0]
    for v in y:
        sy.append(sy[-1] + v)
        syy.append(syy[-1] + v * v)
    sums = [_sums(x, y) for x in xs]
    edges = [n // 2 + (n - n // 2) * k // FOLDS for k in range(FOLDS + 1)]
    model = null = 0.0
    for a, b in zip(edges, edges[1:]):
        k, (slope, c, _) = min(((j, _line(*(s[a][0], sy[a], s[a][1], s[a][2], syy[a]), a)) for j, s in enumerate(sums)),
                               key=lambda f: f[1][2])
        m, s = b - a, sums[k]
        dx, dxy, dxx = (s[b][i] - s[a][i] for i in range(3))
        dy, dyy = sy[b] - sy[a], syy[b] - syy[a]
        model += dyy - 2 * c * dy - 2 * slope * dxy + m * c * c + 2 * c * slope * dx + slope * slope * dxx
        mean = sy[a] / a
        null += dyy - 2 * mean * dy + m * mean * mean
    return 1 - model / null if null > 0 else 0.0


def fit(load: list[float], values: list[float | None], seed: int = 0) -> Fit | None:
    """The athlete's own decay, or None when their nights do not show it. `load`: a figure a day; `values`: the HRV
    (ms) of the night that ended that morning, None without one; `load` starts WARM_DAYS or more before the first."""
    if len(load) != len(values):
        raise ValueError("a load and a night (or None) a day")
    z = residuals(values)
    kept = [(i, v) for i, v in enumerate(z) if v is not None]
    if len(kept) < MIN_NIGHTS or not any(load):
        return None
    index, y = [i for i, _ in kept], [v for _, v in kept]
    all_waves = [against_usual(waves(load, tau)) for tau in TAUS]
    xs = [[w[i] for i in index] for w in all_waves]
    real = _skill(xs, y)
    if real <= 0:
        return None
    rng, as_good, days = random.Random(seed), 0, len(load)
    for _ in range(SHIFTS):
        by = rng.randrange(SHIFT_MIN, days - SHIFT_MIN)
        as_good += _skill([[w[i - by] for i in index] for w in all_waves], y) >= real
        if (1 + as_good) / (SHIFTS + 1) > ALPHA:
            return None
    n = len(y)
    sy, syy = sum(y), sum(v * v for v in y)
    lines = [_line(sum(x), sy, sum(u * v for u, v in zip(x, y)), sum(u * u for u in x), syy, n) for x in xs]
    best = min(range(len(TAUS)), key=lambda k: lines[k][2])
    slope, c, rss = lines[best]
    if slope >= 0:
        return None
    left = [v - c - slope * u for u, v in zip(xs[best], y)]
    rho = max(0.0, sum(a * b for a, b in zip(left, left[1:])) / rss)  # nights in a row look alike: fewer than n say it
    own = max(10.0, n * (1 - rho) / (1 + rho))
    inside = [tau for tau, f in zip(TAUS, lines) if f[2] <= rss * math.exp(3.84 / own)]  # the likelihood's 95 % interval
    if inside[-1] / inside[0] > MAX_RATIO or inside[-1] == TAUS[-1]:
        return None
    return Fit(TAUS[best], inside[0], inside[-1], n)


def card(found: Fit | None, nights: int) -> dict | None:
    """What the card shows: the days, their range, the curve; how many nights are missing; or that no link is seen."""
    if found is None:
        if nights < BASE_MIN:
            return None  # no HRV to speak of
        # the first BASE_MIN nights only make the reference
        need = MIN_NIGHTS + BASE_MIN
        return {"ready": False, "nights": nights if nights < need else None, "need": need}
    days = range(CURVE_DAYS + 1)

    def left(tau: float) -> list[int]:
        return [round(100 * math.exp(-d / tau)) for d in days]

    mid, low, high = left(found.tau), left(found.low), left(found.high)
    return {
        "ready": True,
        "days": max(1, round(found.days())),
        "low": max(1, round(found.days(found.low))),
        "high": max(1, round(found.days(found.high))),
        "chart": {"left": mid, "low": low, "high": high,
                  "titles": [f"{'Le jour même' if d == 0 else f'{d} jour' + ('s' if d > 1 else '') + ' après'} : "
                             f"il en reste {m} %" + (f" ({a} à {b} %)" if a != b else "")
                             for d, m, a, b in zip(days, mid, low, high)]},
    }


# ── the loader ──────────────────────────────────────────────────────────────

CACHE_MAX = 256
_kept: dict[tuple, dict | None] = {}


def forget() -> None:
    _kept.clear()


async def for_athlete(db, user, today: date, version: str | None = None) -> dict | None:
    """The card, None without nights. Kept per athlete, day and state of their data (`version`), as late_speed."""
    key = (user.id, today.toordinal(), version, getattr(user, "max_heart_rate", None), getattr(user, "sex", None))
    if version is not None and key in _kept:
        return _kept[key]
    result = await _build(db, user, today)
    if version is not None:
        if len(_kept) >= CACHE_MAX:
            _kept.pop(next(iter(_kept)))
        _kept[key] = result
    return result


def read(nights, sessions, load: dict, today: date) -> tuple[list[float], list[float | None]]:
    """(the load of each day, the HRV of each morning) up to `today`: one series of nights (never two watches'), the
    nights moved by altitude, a time zone or an alert left out."""
    from app.services import nights as nt, sante_load

    start = today - timedelta(days=FIT_DAYS + WARM_DAYS - 1)
    days = [start + timedelta(days=k) for k in range(FIT_DAYS + WARM_DAYS)]
    source = nt._latest_source(nights, "hrv", today)
    per = sante_load.daily(sessions, load, start, today)
    values: list[float | None] = []
    for k, d in enumerate(days):
        n = nights.get(d)
        usable = k >= WARM_DAYS and n is not None and n.hrv and n.hrv_source == source and not SKIP & n.tags
        values.append(n.hrv if n is not None and usable else None)
    # a history shorter than the window starts at its first session: the days before it are not rest
    first = min((d for d in per), default=None)
    cut = (first - start).days if first is not None else len(days)
    return [per.get(d, 0.0) for d in days[cut:]], values[cut:]


async def _build(db, user, today: date) -> dict | None:
    from app.services import nights as nt, sante, sante_training as st

    zone = await st.athlete_clock(db, user.id, user)
    sessions, peak, _alt, nights = await sante._read(db, user.id, today, user, zone)
    loads = st.loads(sessions, today, nt.rest_hr(nights, today), peak, getattr(user, "sex", None))
    load, values = read(nights, sessions, loads, today)
    found = await anyio.to_thread.run_sync(partial(fit, load, values, user.id))
    return card(found, sum(v is not None for v in values))
