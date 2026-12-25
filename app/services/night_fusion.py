"""Every device's nights, cleaned and merged into one night per day (owner, 2026-12-24: « tu prends toutes les
données de tous les devices, tu cleans et tu fusionnes tout »). The stored rows never change: this is a reading.

An athlete with one series of a metric reads it exactly as measured. With several:

1. Clean. A value out of LIMITS goes. When several devices saw the night, the longest one says what the night was; a
   device whose window covers less than WINDOW_SHARE of it (taken off, battery empty) saw a fragment: it goes, with
   the heart values it took. A phone copy of a directly linked device goes that night (never counted twice). From
   three devices, a value far from their median goes.
2. Put on one scale. Two devices never give the same RMSSD or the same night HR (Dial 2025, against an ECG strap:
   −0.8 to −4.7 ms, 0 to −1.4 bpm; Hauguel, Noel et Anctil, SSRN 6569138: labels alike are not interchangeable without a recalibration per
   device). Each series gets its offset to the reference series (the most nights of the last REFERENCE_DAYS), on ln
   for the HRV: a normal prior centred on 0 (spread TAU), updated by the nights both measured, else — a device that
   replaced another — by the means of the two periods, which hold real changes too (DRIFT: a weaker evidence). The
   last 7 days never enter that second mean: the week a trend judges does not set its own scale.
3. Merge. The night's value is the weighted mean of the values on that scale (HRV: the inverse square of each
   device's error in Dial 2025; else equal weights). What remains unknown of the offset (`offset_sd`) widens the
   trend's threshold and holds the alerts (nights._trend, nights.alert_night): a new device gives a score from its
   first night without its own bias reading as fatigue.

Sleep: minutes and stages are the mean of the devices that saw the whole night; times and hypnogram are one
device's. Naps: each once, whichever device saw it. Apple's SDNN is another statistic than the RMSSD: it stays its
own series and only fills a day without RMSSD. (H) marks PaceForge's own figures.
"""
import math
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta

from app.models.health import HealthMetric
from app.services.health_sources import WATCH_PRIORITY, family, phone_family, select_metrics
from app.services.night_measurements import measurement_note, series_source

LIMITS = {"sleep": (1, 16 * 60), "nap": (1, 600), "hrv": (5, 300), "hr_night": (25, 130), "resp_night": (4, 40),
          "skin_temp": (25, 42)}
WINDOW_SHARE = 0.7  # (H)
REFERENCE_DAYS = 90  # (H)
PAIR_DAYS = 180  # (H) the nights an offset is read on
NEAR_DAYS = 30  # (H) the reference nights compared with a device never worn the same night: within 30 days of its own
JUDGED_DAYS = 7  # nights.BASELINE_LAG: the week judged
RHO = 0.3  # nights.TREND_RHO
SERIES_METRIC = {"hrv": "hrv", "hr_night": "hr", "resp_night": "resp", "skin_temp": "temp"}
# per metric (ln units, bpm, breaths/min, °C), all (H), sized on Dial 2025's biases and limits of agreement:
TAU = {"hrv": 0.10, "hr_night": 1.5, "resp_night": 0.7, "skin_temp": 1.0}  # how far two devices usually are
PAIR_SD = {"hrv": 0.12, "hr_night": 2.0, "resp_night": 0.5, "skin_temp": 0.4}  # the scatter of one night's difference between two devices
NIGHT_SD = {"hrv": 0.12, "hr_night": 2.0, "resp_night": 0.5, "skin_temp": 0.4}  # an athlete's own night-to-night spread
DRIFT = {"hrv": 0.10, "hr_night": 2.0, "resp_night": 0.5, "skin_temp": 0.4}  # how much an athlete may change between two periods
OUTLIER_SD = 3
HRV_ERROR = {"Oura": 7.0, "WHOOP": 8.2, "Garmin": 10.5, "Polar": 16.3}  # MAPE, %, Dial 2025
HRV_ERROR_OTHER = 10.5  # (H) a device it did not test


def _ok(row) -> bool:
    lo, hi = LIMITS.get(row.metric, (-math.inf, math.inf))
    return row.value is not None and math.isfinite(row.value) and lo <= row.value <= hi


def _order(source: str) -> tuple:
    f = family(source)
    return (WATCH_PRIORITY.index(f) if f in WATCH_PRIORITY else len(WATCH_PRIORITY), source)


def _brands(sources) -> str:
    """« COROS + WHOOP »: the merged series' name, one for the whole reading."""
    return " + ".join(dict.fromkeys(family(s) for s in sorted(sources, key=_order)))


def _is_sdnn(row) -> bool:
    return row.metric == "hrv" and (row.source or "").startswith("Apple Santé:")


def _windows(row) -> tuple[datetime, datetime] | None:
    from app.services.health import main_window

    return main_window(row.date, row.details)


def _is_copy(row, brands: set[str]) -> bool:
    """A phone row written by the app of a device whose own row is there that night."""
    writer = str((row.details or {}).get("writer") or "").lower()
    return phone_family(row.source) is not None and any(b.lower() in writer for b in brands)


def clean(rows) -> list:
    """The rows left once the impossible values, the fragments of a night and the phone's copies are gone."""
    by_night = defaultdict(list)
    for r in rows:
        if _ok(r):
            by_night[r.date].append(r)
    out = []
    for night in by_night.values():
        brands = {metric: {r.source for r in night if r.metric == metric and phone_family(r.source) is None}
                  for metric in LIMITS}
        night = [r for r in night if not _is_copy(r, brands.get(r.metric, set()))]
        seen = {r.source: w for r in night if r.metric == "sleep" and (w := _windows(r))}
        fragments = set()
        if len(seen) > 1:
            a, b = max(seen.values(), key=lambda w: w[1] - w[0])
            fragments = {s for s, (x, y) in seen.items()
                         if (min(b, y) - max(a, x)) / (b - a) < WINDOW_SHARE}
        out += [r for r in night if r.source not in fragments or r.metric == "nap"]
    return out


# ── the heart values and the breathing: one scale ───────────────────────────

def offsets(series: dict[str, dict[date, float]], metric: str, until: date) -> tuple[str, dict[str, tuple[float, float]]]:
    """(the reference series, {series: (offset to it, its standard deviation)}), on the values as given (ln for HRV)."""
    def recent(s):
        return sum(1 for d in series[s] if d > until - timedelta(days=REFERENCE_DAYS))

    ref = min(series, key=lambda s: (-recent(s), -len(series[s]), _order(s)))
    base = {d: v for d, v in series[ref].items() if d > until - timedelta(days=PAIR_DAYS)}
    out = {ref: (0.0, 0.0)}
    for s, own in series.items():
        if s == ref:
            continue
        own = {d: v for d, v in own.items() if d > until - timedelta(days=PAIR_DAYS)} or own
        precision, total = 1 / TAU[metric] ** 2, 0.0
        pairs = [own[d] - base[d] for d in own if d in base]
        if pairs:
            p = len(pairs) / PAIR_SD[metric] ** 2
            precision, total = precision + p, total + p * statistics.fmean(pairs)
        else:
            alone = {d: v for d, v in own.items() if d <= until - timedelta(days=JUDGED_DAYS)}
            if alone:
                lo, hi = min(alone) - timedelta(days=NEAR_DAYS), max(alone) + timedelta(days=NEAR_DAYS)
                near = [v for d, v in series[ref].items() if lo <= d <= hi]
                if near:
                    var = NIGHT_SD[metric] ** 2 * (1 + RHO) / (1 - RHO) * (1 / len(alone) + 1 / len(near))
                    p = 1 / (var + DRIFT[metric] ** 2)
                    precision += p
                    total += p * (statistics.fmean(alone.values()) - statistics.fmean(near))
        out[s] = (total / precision, math.sqrt(1 / precision))
    return ref, out


def _weight(metric: str, source: str) -> float:
    return HRV_ERROR.get(family(source), HRV_ERROR_OTHER) ** -2 if metric == "hrv" else 1.0


def _fuse_values(rows, metric: str, until: date) -> dict[date, tuple]:
    """{day: (value, details, source)} of a metric several series measured."""
    log = metric == "hrv"
    series: dict[str, dict[date, float]] = defaultdict(dict)
    nights: dict[date, dict[str, HealthMetric]] = defaultdict(dict)
    for r in rows:
        name = series_source(r.source, r.details, SERIES_METRIC[metric]) or ""
        series[name][r.date] = math.log(r.value) if log else r.value
        nights[r.date][name] = r
    _, shift = offsets(series, metric, until)
    label = _brands({r.source for r in rows})
    out = {}
    for d, got in nights.items():
        vals = {s: series[s][d] - shift[s][0] for s in got}
        if len(vals) > 2:
            mid = statistics.median(vals.values())
            vals = {s: v for s, v in vals.items() if abs(v - mid) <= OUTLIER_SD * PAIR_SD[metric]} or {
                s: v for s, v in vals.items() if v == mid} or vals
        w = {s: _weight(metric, got[s].source) for s in vals}
        whole = sum(w.values())
        x = sum(w[s] * v for s, v in vals.items()) / whole
        sd = math.sqrt(sum((w[s] / whole * shift[s][1]) ** 2 for s in vals))
        used = [got[s] for s in sorted(vals, key=lambda s: _order(got[s].source))]
        dets = [r.details or {} for r in used]
        first = {k: next((x_[k] for x_ in dets if x_.get(k) is not None), None) for k in ("tz", "n", "min", "max")}
        coros = next((x_ for x_ in dets if x_.get("nap_day")), None)  # its nap-day rule holds (nights.alert_night)
        brands = _brands({r.source for r in used})
        note = (f"moyenne de {brands.replace(' + ', ' et ')}, mis à la même échelle" if len(used) > 1
                else measurement_note(used[0].source, used[0].details, SERIES_METRIC[metric]))
        out[d] = (math.exp(x) if log else x,
                  {**{k: v for k, v in first.items() if v is not None}, "fused": True, "devices": brands,
                   "offset_sd": sd, "note": note, "method": (coros or dets[0]).get("method"), "nap_day": bool(coros)},
                  label)
    return out


# ── the sleep and the naps ──────────────────────────────────────────────────

def _fuse_sleep(night: list) -> tuple[float, dict, str]:
    """One main night from the devices that saw it whole (clean): its times and hypnogram from one of them (one with
    real stage intervals first), its minutes and its stages the mean of all."""
    from app.services.nights import stages_of

    night = sorted(night, key=lambda r: (not (r.details or {}).get("timeline"), _order(r.source)))
    anchor = night[0]
    if len(night) == 1:
        return anchor.value, dict(anchor.details or {}), anchor.source
    asleep = round(statistics.fmean(r.value for r in night))
    det = {**(anchor.details or {}), "devices": _brands({r.source for r in night})}
    staged = [s for r in night if (s := stages_of((r.details or {}).get("stages")))]
    if staged:
        mean = {k: statistics.fmean(s[k] for s in staged) for k in staged[0]}
        ratio = asleep / (mean["light"] + mean["deep"] + mean["rem"])
        det["stages"] = {k: round(v if k == "awake" else v * ratio) for k, v in mean.items()}
    return asleep, det, anchor.source


def _fuse_naps(day: date, naps: list, sleep: tuple | None) -> tuple[float, dict, str] | None:
    """The day's naps, each once: the main night's device first, then what the others alone saw, away from it."""
    from app.services.health import NAP_JOIN, iso_min, main_window
    from app.services.nights import _nap_parts

    anchor = sleep[2] if sleep else None
    naps = sorted(naps, key=lambda r: (r.source != anchor, _order(r.source)))
    main = main_window(day, sleep[1]) if sleep else None
    kept: list[tuple] = []
    for r in naps:
        for a, b, m in _nap_parts(day, r.value, r.details):
            if a is None or b is None:
                if not kept:
                    kept.append((a, b, m))
                continue
            if any(x is None or (a < y and b > x) for x, y, _ in kept):
                continue
            if r.source != anchor and main and a < main[1] and b > main[0] - NAP_JOIN:
                continue  # another device's idea of when the night began: the night has its times
            kept.append((a, b, m))
    if not kept:
        return None
    timed = [(a, b, m) for a, b, m in kept if a is not None]
    det: dict = {"windows": [[iso_min(a), iso_min(b)] for a, b, _ in timed]}
    if timed:
        det["asleep_windows"] = [[iso_min(a), iso_min(b), m] for a, b, m in timed]
    return sum(m for *_, m in kept), det, naps[0].source


def fuse(rows, until: date) -> dict[str, dict[date, tuple]]:
    """{metric: {day: (value, details, source)}} of the nightly rows (sleep, nap, hrv, hr_night, resp_night,
    skin_temp), every device merged. A metric on one series is returned as stored."""
    rows = clean(rows)
    out: dict[str, dict[date, tuple]] = defaultdict(dict)
    for metric, name in SERIES_METRIC.items():
        own = [r for r in rows if r.metric == metric and not _is_sdnn(r)]
        if len({series_source(r.source, r.details, name) for r in own}) > 1:
            out[metric] = _fuse_values(own, metric, until)
        else:
            out[metric] = {r.date: (r.value, r.details or {}, r.source) for r in own}
        for (d, _), r in select_metrics([r for r in rows if r.metric == metric and _is_sdnn(r)]).items():
            out[metric].setdefault(d, (r.value, r.details or {}, r.source))
    sleep: dict[date, list] = defaultdict(list)
    naps: dict[date, list] = defaultdict(list)
    for r in rows:
        if r.metric in ("sleep", "nap"):
            (sleep if r.metric == "sleep" else naps)[r.date].append(r)
    sources = {r.source for r in rows if r.metric in ("sleep", "nap")}
    label = _brands(sources) if len(sources) > 1 else None
    for d, night in sleep.items():
        out["sleep"][d] = _fuse_sleep(night)
    for d, day in naps.items():
        if label is None:
            out["nap"][d] = (day[0].value, day[0].details or {}, day[0].source)
        elif (merged := _fuse_naps(d, day, out["sleep"].get(d))) is not None:
            out["nap"][d] = merged
            if d in out["sleep"] and {r.source for r in day} != {out["sleep"][d][2]}:
                out["sleep"][d][1].pop("daily", None)  # that device's own total knows nothing of the others' naps
    if label:
        for metric in ("sleep", "nap"):
            for d, (v, det, src) in out[metric].items():
                out[metric][d] = (v, {**det, "series": label}, src)
    return {m: dict(sorted(days.items())) for m, days in out.items() if days}
