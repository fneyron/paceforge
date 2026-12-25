"""Santé's larger charts (owner, 2026-12-18: « quand je dis graphique je pense à des radars, nuages, courbes de
points, barres »; 2026-12-19: « utilise une vraie bibliothèque pour les graphiques »): the data of each chart, drawn
in the browser by Apache ECharts (static/js/sante-charts.js) on the --pf-* tokens. The `ec` key of each is what the
chart reads; the rest (words, aria) the page prints.

- `weeks`: the 12 last weeks' moving time, split easy / intense at 80 % of the maximal HR (Z4 and Z5, the same
  bounds as Zones de FC), the intensity distribution of endurance athletes (Seiler 2010; Stöggl & Sperlich 2014).
Every constant marked (H) is PaceForge's.
"""
import math
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta

from app.services import nights as nt
from app.services import viz

INTENSE = 0.80  # Z4 and Z5 start at 80 % of the maximal HR (heart_rate_reference, the five-zone model)
WEEKS = 12
MEAN_MIN_WEEKS = 4  # (H) the mean line once 4 complete weeks hold a session


def _intense_minutes(s, max_hr: float) -> float:
    """Minutes at or above 80 % of the maximal HR: its laps or km splits when read (segs), else the whole session
    at its average HR; 0 without a heart rate."""
    limit = INTENSE * max_hr
    if s.segs:
        return sum(m for m, hr in s.segs if hr and hr >= limit)
    return s.minutes if s.hr and s.hr >= limit else 0.0


def weeks(sessions, until: date, max_hr: float | None) -> dict | None:
    """The 12 last Monday-weeks' moving time (the current one so far), each bar split into easy and intense
    minutes when a maximal HR is known; the complete weeks' mean as a dashed line, from the athlete's first session on
    and once 4 of them hold one (as sante_load.usual_weeks): one run in 11 weeks is no « 5 min a week ». None without
    any minute."""
    monday = until - timedelta(days=until.weekday())
    starts = [monday - timedelta(weeks=WEEKS - 1 - i) for i in range(WEEKS)]
    total, hard = [0.0] * WEEKS, [0.0] * WEEKS
    for s in sessions:
        i = (s.day - starts[0]).days // 7
        if 0 <= i < WEEKS and s.day <= until:
            total[i] += s.minutes
            if max_hr:
                hard[i] += min(s.minutes, _intense_minutes(s, max_hr))
    if not any(total):
        return None
    W, H, base = 320, 150, 128
    top = max(max(total), 60.0)
    k = (base - 12) / top
    slot = (W - 34) / WEEKS
    bw = round(slot * 0.68, 1)
    first = min(s.day for s in sessions)
    complete = [t for start, t in zip(starts[:-1], total[:-1]) if start + timedelta(days=6) >= first]
    mean = sum(complete) / len(complete) if sum(1 for t in complete if t) >= MEAN_MIN_WEEKS else 0
    bars = []
    for i, (t, h) in enumerate(zip(total, hard)):
        x = round(i * slot + (slot - bw) / 2, 1)
        bars.append({"x": x, "w": bw, "y": round(base - t * k, 1), "h": round(t * k, 1),
                     "hy": round(base - h * k, 1), "hh": round(h * k, 1), "now": i == WEEKS - 1,
                     "title": f"Semaine du {viz.d_short(starts[i])} : {viz.hm(t)}"
                              + (f", dont {viz.hm(h)} intense" if max_hr and h else "")})
    easy_share = None
    if max_hr and sum(total):
        easy_share = round(100 * (1 - sum(hard) / sum(total)))
    ec = {"labels": ["cette sem." if i == WEEKS - 1 else f"S−{WEEKS - 1 - i}" for i in range(WEEKS)],
          "titles": [b["title"] for b in bars], "easy": [round(t - h) for t, h in zip(total, hard)],
          "hard": [round(h) for h in hard], "split": bool(max_hr), "mean": round(mean) if mean else None,
          "mean_label": viz.hm(round(mean / 5) * 5) if mean else None}
    return {"ec": ec, "W": W, "H": H, "base": base, "bars": bars, "split": bool(max_hr),
            "mean": {"y": round(base - mean * k, 1), "label": viz.hm(round(mean / 5) * 5)} if mean else None,
            "xt": [{"x": round(i * slot + slot / 2, 1), "label": "cette sem." if i == WEEKS - 1 else f"S−{WEEKS - 1 - i}"}
                   for i in range(WEEKS) if i in (0, 4, 8, WEEKS - 1)],
            "easy": easy_share,
            "aria": f"Volume des {WEEKS} dernières semaines, de {viz.hm(min(total))} à {viz.hm(max(total))} par semaine."}


DONUT_R = 42  # the phases ring: its radius and stroke in its own 120-unit box
DONUT_W = 14


def donut(phases: dict | None) -> dict | None:
    """The night's phases as a ring (owner, 2026-12-18: « encore plus visuel »): each phase an arc as long as its
    minutes, in its calm colour (never a good/bad one), drawn clockwise from the top in the night's order of the
    legend (Éveil, Léger, Profond, Paradoxal: shares, not their sequence)."""
    parts = [p for p in (phases or {}).get("parts") or [] if p.get("min")]
    total = sum(p["min"] for p in parts)
    if not total:
        return None
    c = round(2 * math.pi * DONUT_R, 2)
    gap = 1.5 if len(parts) > 1 else 0.0
    arcs, at = [], 0.0
    for p in parts:
        length = c * p["min"] / total
        arcs.append({"key": p["key"], "name": p["name"], "hm": p["hm"], "min": p["min"],
                     "pct": round(100 * p["min"] / total),
                     "dash": f"{max(length - gap, 0.5):.2f} {c:.2f}", "offset": f"{-at:.2f}"})
        at += length
    return {"r": DONUT_R, "w": DONUT_W, "c": c, "arcs": arcs}


ORBIT_DAYS = 30


def hrv_trend(card: dict | None) -> dict:
    """What the VFC card draws, by day: {"mean": {day: 7-night mean}, "watch": {day: its series}, "bad": the side that
    turns orange}. « 30 jours » draws the same line with the same colours: judged night by night there and over 7 nights
    in the card, one VFC read good on one and bad on the other (owner, 2026-12-25)."""
    if not card:
        return {"mean": {}, "watch": {}, "bad": None}
    ec, days = card["ec"], list(card["by_day"])
    return {"mean": dict(zip(days, ec["mean"])), "watch": dict(zip(days, ec["mgroups"] or [None] * len(days))),
            "bad": ec["bad"]}


def _side(v: float | None, band) -> str | None:
    if v is None:
        return None
    return "none" if not band else "below" if v < band[0] else "above" if v > band[1] else "in"


def orbit(nights, hrv_days: dict, trend: dict, sessions, today: date) -> dict | None:
    """The 30 last days on one time line (owner, 2026-12-18: « un truc qui fusionne toutes les données »; 2026-12-19:
    « met un meilleur graph »): the night's sleep (24 h, as the Sommeil ring, its 8 h reference), the VFC's
    7-night mean against its usual band (the VFC card's own line, band and colours: hrv_trend) with each night as a
    dot that is never judged alone, the day's moving time. One touch reads the
    three for a day. Values only, no new score. `hrv_days`: {day: (value, band)}
    from the VFC card, `trend`: hrv_trend. `side` is where the mean stands. None without anything on 7 days."""
    minutes: dict[date, float] = {}
    for s in sessions:
        minutes[s.day] = minutes.get(s.day, 0.0) + s.minutes
    days = [today - timedelta(days=ORBIT_DAYS - 1 - i) for i in range(ORBIT_DAYS)]
    sleep, hrv, mean, lo, hi, side, load, filled = [], [], [], [], [], [], [], 0
    for d in days:
        tst = nt.night_value(nights, d, "tst24") if d in nights else None
        v, band = hrv_days.get(d, (None, None))
        m = minutes.get(d, 0.0)
        sleep.append(round(tst / 60, 2) if tst else None)
        hrv.append(round(v, 1) if v is not None else None)
        mean.append(trend["mean"].get(d))
        lo.append(round(band[0], 1) if band else None)
        hi.append(round(band[1], 1) if band else None)
        side.append(_side(trend["mean"].get(d), band))
        load.append(round(m))
        filled += bool(tst or v is not None or m)
    if filled < 7:
        return None
    watch = viz.carried([trend["watch"].get(d) for d in days], mean)
    ec = {"labels": [viz.d_short(d) for d in days], "ticks": [f"{d.day}/{d.month}" for d in days],
          "sleep": sleep, "hrv": hrv, "mean": mean, "lo": lo, "hi": hi, "side": side, "load": load,
          "bad": trend["bad"], "mgroups": watch, "bridges": viz.mean_bridges(mean, watch),
          "sleep_hm": [viz.hm(round(h * 60)) if h else None for h in sleep],
          "load_hm": [viz.hm(m) if m else None for m in load]}
    return {"ec": ec, "aria": f"Les {ORBIT_DAYS} derniers jours, jour par jour : le sommeil de chaque nuit, ta VFC sur 7 nuits face "
                              f"à tes valeurs habituelles et le temps d’entraînement du jour."}


INSIGHT_DAYS = 90  # (H) the window the insights compare nights in
HARD_DAY = 75  # (H) minutes of moving time that make a « grosse journée »
LONG_NIGHT, SHORT_NIGHT = 450, 390  # (H) 7h30 and 6h30 of sleep (24 h)
MIN_PAIRS = 4  # (H) nights in each group before a difference is said


MIN_GAP = 3  # (H) % under which two groups' means are said alike (RMSSD's night-to-night noise is larger)


def _pct(a: list[float], b: list[float]) -> int | None:
    if len(a) < MIN_PAIRS or len(b) < MIN_PAIRS:
        return None
    p = round(100 * (sum(a) / len(a) / (sum(b) / len(b)) - 1))
    return p if abs(p) >= MIN_GAP else None


def insights(nights, hrv_days: dict, trend: dict, sessions, today: date) -> list[dict]:
    """What the athlete's own data says when its series are put side by side (owner, 2026-12-18: « on n'arrive pas
    à avoir de vraies informations à partir des données »), each a number and a few words, only from their own nights
    and never a cause: the night's VFC after a big training day against after a rest day (a hard day lowers the next
    night's RMSSD on average: Plews 2013, Stanley 2013); after a long night against a short one (sleep and HRV move
    together: Sammito 2024); the share of the 30 last days whose 7-night mean is
    not low (the days the VFC card draws without orange). A comparison is said only with
    MIN_PAIRS nights in each group and a gap of MIN_GAP % at least (RMSSD only: an SDNN night is another measure)."""
    minutes: dict[date, float] = {}
    for s in sessions:
        minutes[s.day] = minutes.get(s.day, 0.0) + s.minutes
    hard: list[float] = []
    rest: list[float] = []
    long_: list[float] = []
    short: list[float] = []
    for k in range(INSIGHT_DAYS):
        d = today - timedelta(days=k)
        n = nights.get(d)
        hrv = n.value("hrv") if n else None
        if hrv is None or "(SDNN" in (n.source_of("hrv") or ""):
            continue
        before = minutes.get(d - timedelta(days=1), 0.0)  # the night ending on d follows the day before
        (hard if before >= HARD_DAY else rest if not before else []).append(hrv)
        tst = nt.night_value(nights, d, "tst24")
        if tst:
            (long_ if tst >= LONG_NIGHT else short if tst < SHORT_NIGHT else []).append(hrv)
    out = []
    p = _pct(hard, rest)
    if p is not None:
        out.append({"key": "load", "big": f"{p:+d} %".replace("-", "−"), "text": "de VFC après 1h15+ d’entraînement",
                    "sub": "face aux jours de repos", "tone": "load", "n": (len(hard), len(rest))})
    p = _pct(long_, short)
    if p is not None:
        out.append({"key": "sleep", "big": f"{p:+d} %".replace("-", "−"), "text": "de VFC après 7h30+ de sommeil",
                    "sub": "face aux nuits sous 6h30", "tone": "sleep", "n": (len(long_), len(short))})
    last = [side for d, (_, b) in hrv_days.items() if today - d < timedelta(days=ORBIT_DAYS)
            and (side := _side(trend["mean"].get(d), b)) not in (None, "none")]
    if len(last) >= 7 and trend["bad"]:
        fine = len(last) - last.count("below")
        out.append({"key": "usual", "big": f"{fine}/{len(last)}", "text": "jours sans baisse de VFC",
                    "sub": f"moyenne sur 7 nuits, {ORBIT_DAYS} derniers jours", "tone": "hrv", "n": (fine, len(last))})
    return out


# ── three more numbers for « 30 jours » (owner, 2026-12-19: « vas y lance tout ») ──────────────────────────────

STABILITY_DAYS = 7  # (H) Plews 2012: the CV of lnRMSSD over a rolling week
STABILITY_NEED = 5  # (H) nights of the week before a CV is said
STABILITY_USUAL = 60  # (H) days the usual CV is taken over (the median of its rolling weeks)
SRI_DAYS = 14  # (H) days the Sleep Regularity Index compares (Phillips 2017)
SRI_PAIRS = 7  # (H) pairs of consecutive measured days before it is said
SRI_EPOCH = 5  # minutes per epoch
MONOTONY_DAYS = 7  # Foster 1998: a week's daily load, rest days at 0
MONOTONY_TRAINED = 3  # (H) training days in the week before it is said
MONOTONY_HIGH = 2.0  # Foster 1998: above 2, a uniform week (with a high load, more illness in his skaters)


def _fr1(v: float) -> str:
    return f"{v:.1f}".replace(".", ",")


def _cv(vals: list[float]) -> float | None:
    if len(vals) < STABILITY_NEED:
        return None
    logs = [math.log(v) for v in vals if v > 0]
    if len(logs) < STABILITY_NEED:
        return None
    mean = sum(logs) / len(logs)
    return 100 * statistics.stdev(logs) / mean if mean else None


def hrv_stability(nights, today: date) -> dict | None:
    """How steady the VFC was this week: the coefficient of variation of lnRMSSD over 7 nights, against the
    athlete's own usual (the median of the same over the 60 days before). A week getting irregular often comes
    before its mean drops, with accumulated fatigue (Plews 2012, Plews 2013). RMSSD only."""
    def rmssd(d: date) -> float | None:
        n = nights.get(d)
        v = n.value("hrv") if n else None
        return None if v is None or "(SDNN" in (n.source_of("hrv") or "") else v

    def week(end: date) -> float | None:
        return _cv([v for k in range(STABILITY_DAYS) if (v := rmssd(end - timedelta(days=k))) is not None])

    now = week(today)
    if now is None:
        return None
    past = [c for k in range(STABILITY_DAYS, STABILITY_USUAL + 1) if (c := week(today - timedelta(days=k))) is not None]
    usual = statistics.median(past) if len(past) >= STABILITY_DAYS else None
    return {"key": "stability", "big": f"{_fr1(now)} %", "text": "de variation de ta VFC sur 7 nuits",
            "sub": f"d’habitude {_fr1(usual)} %" if usual is not None else "plus bas = plus stable", "tone": "hrv",
            "value": round(now, 2), "usual": round(usual, 2) if usual is not None else None}


def _asleep_epochs(nights, d: date) -> set[int] | None:
    """The epochs asleep from noon the day before to noon on `d`: the main window of the night ending on `d` (its
    bed-to-wake window: a proxy, the awakenings inside it are not removed, Phillips scored actigraphy epochs) and
    every nap that overlaps that window, whichever day stores it. None without a measured night."""
    n = nights.get(d)
    if not n or n.start is None or n.end is None or not n.asleep:
        return None
    noon = datetime.combine(d - timedelta(days=1), datetime.min.time()) + timedelta(hours=12)
    naps = [nap for k in (-1, 0, 1) if (m := nights.get(d + timedelta(days=k))) for nap in (m.naps or [])]
    spans = [(n.start, n.end)] + [(a, b) for a, b, _ in naps if a and b]
    out: set[int] = set()
    for a, b in spans:
        lo = int((a.replace(tzinfo=None) - noon).total_seconds() // 60 // SRI_EPOCH)
        hi = int((b.replace(tzinfo=None) - noon).total_seconds() // 60 // SRI_EPOCH)
        out.update(range(max(lo, 0), min(hi, 1440 // SRI_EPOCH)))
    return out


def sleep_regularity(nights, today: date) -> dict | None:
    """The Sleep Regularity Index of the 14 last days (Phillips 2017), from bed-to-wake windows and naps (a proxy
    of its actigraphy epochs, see _asleep_epochs): the chance of being in the same state,
    asleep or awake, at the same time 24 h apart, from −100 to 100 (100: the same hours every day). Main nights
    and naps, by 5-minute epochs, from noon to noon; only pairs of consecutive measured days. Higher regularity
    goes with better health and lower mortality, beyond the hours slept (Windred 2024)."""
    days = [_asleep_epochs(nights, today - timedelta(days=k)) for k in range(SRI_DAYS)]
    same = total = pairs = 0
    per = 1440 // SRI_EPOCH
    for a, b in zip(days, days[1:]):
        if a is None or b is None:
            continue
        pairs += 1
        total += per
        same += per - len(a ^ b)
    if pairs < SRI_PAIRS:
        return None
    sri = round(200 * same / total - 100)
    return {"key": "regularity", "big": f"{sri}/100", "text": f"régularité du sommeil sur {SRI_DAYS} jours",
            "sub": "100 = mêmes heures chaque jour", "tone": "sleep", "value": sri}


def monotony(sessions, load: dict, until: date) -> dict | None:
    """Foster's training monotony of the 7 last days: the mean daily load over its standard deviation, rest days
    at 0 (the page's heart-rate load). Above 2, the days look alike; with a high load, Foster 1998 saw more
    illness. Said with 3 training days at least."""
    per: dict[date, float] = defaultdict(float)
    for s in sessions:
        if until - timedelta(days=MONOTONY_DAYS) < s.end_day <= until:  # by its end day, as the page's charge
            per[s.end_day] += (load.get(s.id) or (s.minutes, False))[0] or 0.0
    vals = [per.get(until - timedelta(days=k), 0.0) for k in range(MONOTONY_DAYS)]
    if sum(1 for v in vals if v > 0) < MONOTONY_TRAINED:
        return None
    sd = statistics.pstdev(vals)
    if not sd:
        return None
    m = sum(vals) / len(vals) / sd
    high = m > MONOTONY_HIGH
    return {"key": "monotony", "big": _fr1(m), "text": "monotonie de l’entraînement",
            "sub": "sur 7 jours · au-dessus de 2 : trop uniforme" if high else "sur 7 jours · sous 2 : varié",
            "tone": "warn" if high else "load", "value": round(m, 2)}
