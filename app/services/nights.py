"""PaceForge's own nightly values, read back once per page (Santé, the race page).

One `Night` per wake-up day, from the rows the watches' syncs write
(health.py docstring): the main window and minutes asleep, the day's naps, the
24-h total (main night + naps), nightly HR, HRV and respiration, and the
context that keeps a night from firing the illness alert. Pure functions on
those rows; `load_nights` reads them.

Rules, with where they come from (evidence_final.md; (H) = a PaceForge
heuristic, never shown as a finding; the dated decisions behind them:
docs/decisions.md):
- Naps count in the 24-h total only, never in timing, regularity, nightly
  HR/HRV or the hypnogram (Mollicone 2008; Romyn 2018). A nap is stored under
  the day it ends, and each nap is counted by one morning only (day_naps, H;
  Craven 2022 counts sleep per 24 h): a morning counts its own naps that
  ended before its wake, its « rendormi » ones (part of its night) and those
  without times; a later nap of the day (an afternoon nap) is the next
  morning's, its minutes inside the 24 h before that wake. What no next
  morning counts (more than 24 h before its wake, or that morning has no
  main night) stays its own day's, never lost (main counted it there); while
  the next morning is not in the data yet (today's afternoon nap) no morning
  counts it: the Sommeil card shows it « comptée dans ta prochaine nuit ».
  Each day's bar, its readout and table row, the Sommeil ring, the score,
  the < 6 h rule, the bands and the sleep owed read that one figure
  (day_tst24). A day with naps but no main episode has no 24-h total
  (« sieste seule, pas de nuit mesurée »): the next morning counts its naps
  (on that morning's bar), the rest stays drawn on its own bar.
- A « nap » that overlaps the main window or ends ≤ 30 min before it starts
  is the night's start (H, health.fold_naps): folded into the night when read
  (build_nights), whichever watch stored it (health.nap_guard keeps it for
  COROS and Garmin
  alike; only COROS's sync deletes its stale rows, never Garmin's): its start
  is the bedtime, its minutes asleep outside the window are added once,
  never over the watch's own daily total (COROS's « Daily Sleep », plus a
  nap folded from the day before: fold_naps). The rows keep the watch's own
  night and nap, so a later sync that misses the nap's day never shortens
  the night. A nap starting after the wake stays a nap.
- Sleep stages (Night.stages, minutes of the main night: deep, light, rem,
  awake): the watch's estimate, shown, never judged (watches classify 50–70 %
  of the night correctly: de Zambotti 2024; deep or REM off by about an hour
  on one night: Chinoy 2021; no ideal amount: Ohayon 2017).
- Times are the watch's detection, approximate: printed rounded to 5 min
  (de Zambotti 2024).
- « Rendormi » (H): a nap starting ≤ 3 h after the main wake leaves that wake
  out of the wake median and spread, with no wake-shift word.
- « Après sieste tardive »: a nap ending after min(the usual bedtime − 7 h,
  16:00) on the evening before a night annotates it (H; Mograss 2022 for the
  7 h; Walsh 2021's 13:00–16:00 window); it does not exclude it and never
  judges the nap (Ohayon 2017).
- Every measured night counts (like WHOOP's and Oura's rolling baselines):
  in the bands, the 7-night means and the timing. The
  context tags only keep a night from firing the illness alert (a rise is
  expected there), and the nights' table names them (H): a session ≥ 90 min
  the day before (Myllymäki 2012), a vigorous session ending ≤ 2 h before
  sleep onset (« sortie intense le soir »: average HR ≥ 80 % of the
  heart-rate reserve, or ≥ 20 min above it in its laps or km splits; Stutz
  2019's ≤ 1 h and Myllymäki 2012's vigorous evening session, the 2 h and
  the 80 % are H: an easy evening run never mutes the alert), sleeping at
  altitude (Latshang 2013: ≥ 1 600 m where the athlete slept, H:
  night_altitude, for every user; carried to the next nights without any
  activity, 3 at most, H; a summit day from a valley is no night at
  altitude), a time zone change (Janse van Rensburg 2021; a step of more
  than 1 h, so a clock change at home is none; from the night it shows,
  ⌈1 night per zone⌉ eastwards, ⌈0.5⌉ westwards, « décalage horaire » from
  3 zones, H), the nights after an effort by its duration (H,
  sante_training.NIGHT_TAGS: night D+1 after a Longue; D+1 → D+3 after a
  Très longue, « après grosse sortie »: Hynynen 2010, nightly HR at 130 %
  after a marathon; D+1 → D+4 after an Ultra, « après ultra »: Fachan 2026,
  Kishi 2024; D is the day before the first morning after it, H:
  anchor_efforts). The nights of an alert episode are « FC de nuit haute »
  in the table (H; heart rate alone is never a diagnosis: evidence row 3).
  Nothing else is read: no planned race, no self-report (owner, 2026-10-31:
  the manual feel is gone; a stored check-in's « alcool hier » and « malade »
  tag no night, the race page's included). The nights after the race page's
  race never fire the alert.
- COROS nightly HR on a day with a nap counts like any night, but never fires
  the illness alert until it is shown that COROS leaves the nap out of its
  « Sleep HR » line (docs/sante-v3-data-notes.md: consistent with the main
  sleep only).
- Baselines: one series per (metric,
  watch, method), the nights from day −67 to day −8 (60 days; the 7 nights a
  trend judges are never in its own baseline: a design choice, H, so a week is
  not compared to a mean that holds it), every measured night whatever its
  tags; full from 14 nights, « provisoire » from 7 (drawn dashed, read and said so
  by the daily state). Centre: the mean of ln RMSSD (HRV), the mean (night HR:
  the trend compares a mean; its illness alert keeps the median), the median
  (breathing). Spread σ̂ = √((n·s² + 7·σ0²)/(n + 7)) (an individual range drawn
  towards a prior: Hecksteden 2017; Kellmann 2018), s the SD (HRV, night HR)
  or 1.4826·MAD (the HR alert's, breathing), σ0 = 0.10 ln units (HRV; nocturnal
  RMSSD CV 9.5–12.4 %: Mishica 2022), 4 % of the centre (HR; Mishica 2022),
  0.5 /min (breathing; Miller 2020). 24-h sleep (the race page only):
  median ± 30 min.
- Trends (Vesterinen 2016; Javaloyes 2019; Nuuttila 2022): the mean of the
  nights measured in the last 7 days on the series (ln for HRV), last night
  measured and 3 nights at least; z = (mean − centre)/σ̂; « outside » from
  |z| ≥ T = max(0.5, 1.28·√(Σᵢⱼ ρ^|tᵢ−tⱼ|/n7² + (1+ρ)/((1−ρ)·n_b))), ρ = 0.3
  (H): the 0.5 SD band of HRV-guided training (Vesterinen 2016; Javaloyes
  2019: daily values against a 4-week reference — Buchheit 2014 notes that no
  fraction of the CV is proven meaningful), widened to 1.28 standard errors of
  the week's mean against the baseline's for nights correlated from one to
  the next: T ≈ 0.67 for 7 nights in a row, 0.84 for 3; a stable athlete reads
  « outside » on about 10–11 % of mornings at ρ = 0.3 (≈ 5 % at 0, 15 % at 0.5).
- Several devices: their nights are merged on one scale when read (night_fusion), so the rules below read one
  series; what follows chooses between series only where that is not possible (Apple's SDNN against an RMSSD).
- Which series (_series_source): among the devices measured in the last 7 days,
  the one with the most nights in the 28; within it, among its series measured
  in the last 7 days, the one with the most nights in the 28; ties: the larger
  baseline, the series of the day before, a fixed order — never the latest
  night. Two devices taking turns keep one series; one night of another
  calculation is no upgrade.
- 7-night means (the charts): every measured night of the last 7, 3 at least
  (Plews 2014; Lau 2022).
- Illness alert (C4, H): 2 nights in a row, both on the series, neither
  context-tagged, each ≥ median + max(2 σ̂, 5 bpm) of the full baseline
  (Alavi 2022: 2 nights at + 4 bpm over the median; ours stricter, specific,
  not sensitive: Quer 2021). Context-tagged nights (the nights after an
  effort included) never fire it; it re-arms by itself after them
  (Schwellnus 2016); on the race page, the nights after its race never fire
  it. Breathing: the 2 nights' mean ≥ median + max(1 /min, 2 σ̂) of its full
  baseline (Miller 2020), an illness signal, never a recovery one.
"""
import copy
import math
import statistics
from bisect import bisect_left
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.apple_nights import supported_hrv, usable as apple_usable
from app.models.health import HealthMetric
from app.services.health import fold_naps, main_window, nap_windows
from app.services.night_measurements import measurement_note, series_source

BAND_DAYS = 60  # (H)
# the baseline stops 7 days before the day read: the 7 nights its trend judges are never in it (a week is not
# compared to a mean holding it); a design choice, not a published rule
BASELINE_LAG = 7  # (H)
MIN_BAND_NIGHTS = 14  # (H) a full normal
MIN_PROVISIONAL_NIGHTS = 7  # (H) a « provisoire » normal, until 14: dashed, said so
MIN_MEAN_NIGHTS = 3  # of the last 7 (Plews 2014; Lau 2022)
WEEK_DAYS = 7
# the 0.5 SD band of HRV-guided training (Vesterinen 2016; Javaloyes 2019), for night HR too, widened to SWC_Z
# standard errors (threshold)
SWC = 0.5
SWC_Z = 1.28  # the standard errors the trend's threshold spans (threshold: ≈ 10 % false « outside » at ρ = 0.3)
SERIES_DAYS, SERIES_ACTIVE_DAYS = 28, 7  # (H) the most measured device of the last 7 days, over 28 (_series_source)
SERIES_LOOKBACK = 400  # days a tie between series reads back for the one used the day before (the history read)
DEVICE_ORDER = ("COROS", "Garmin")  # (H) the last tie: these watches first, then the others by name
TREND_RHO = 0.3  # (H) the lag-1 correlation of a stable athlete's nights the trend's threshold assumes
# the band's SD is shrunk towards a prior, √((n·s² + k·σ0²)/(n + k)): the Bayesian individualisation of reference
# ranges (Kellmann 2018), which matters most at 7–13 nights (an SD from 7 nights is 0.64–2.20 × the true one)
PRIOR_NIGHTS = 7  # (H) k: the prior weighs as much as 7 nights
HRV_SD_PRIOR = 0.10  # (H) σ0 in ln units (nocturnal RMSSD CV 9.5–12.4 %: Mishica 2022; ≈ 12 %: Buchheit 2014)
HR_SD_PRIOR = 0.04  # (H) σ0 as a share of the median (nocturnal HR CV ≈ 4.1 %: Mishica 2022)
SLEEP_BAND_MIN = 30  # (H) the race page's 24-h sleep band
ALERT_SD, ALERT_MIN_BPM = 2, 5  # (H)
ALERT_END_BPM = 3  # (H) an alert episode ends on a night at or under the median + 3 bpm (the old ± 3 bpm band's top)
# the breathing rate's usual line (research_ind_sleep_resp.md B3): its night-to-night SD is small (0.51 ± 0.20 /min:
# Miller 2020, 25,000 WHOOP members), so the line is the median + the larger of 1 /min and 2 SD, the SD shrunk
# towards 0.5 /min (H); one-sided, never a lower one
RESP_UP_MIN = 1.0  # (H) breaths/min
RESP_UP_SD = 2  # (H)
RESP_SD_PRIOR = 0.5  # (H) σ0, breaths/min (Miller 2020)
# the skin temperature's usual range: its median ± the larger of 0.5 °C and 2 SD, the SD shrunk towards 0.3 °C, all (H).
# Oura's finger reading rose by 0.63 ± 1 °C with a fever (Smarr 2020, 50 adults); a cold room, a hand out of the
# blanket or the menstrual cycle move it as much: it never flags a day alone, it only adds to the night-HR alert
TEMP_RANGE_MIN = 0.5  # (H) °C
TEMP_RANGE_SD = 2  # (H)
TEMP_SD_PRIOR = 0.3  # (H) σ0, °C
SHORT_DAY_MIN = 6 * 60  # ≤ 6 h per 24 h (Craven 2022)
REGULARITY_NIGHTS = 8  # of 28 days, any order (H; « 1 week or more » of the main sleep: ANSI/CTA/NSF-2052.1-A)
REGULAR_WINDOW = 60  # minutes: a bedtime « à moins d'1 h » of the usual one (the RU-SATED item: Ravyts 2021)
RESETTLE_H = 3  # (H) a nap starting this soon after the wake: « rendormi »
LATE_NAP_H = 7  # (H) a nap ending < 7 h before the usual bedtime (Mograss 2022, observational)
NAP_LATEST = time(16)  # (H) and never later than 16:00: the end of Walsh 2021's 13:00–16:00 nap window
USUAL_BED_NIGHTS, USUAL_BED_DAYS = 5, 28  # (H) the usual bedtime: the median of 28 days, 5 nights at least
LONG_SESSION_MIN = 90  # Myllymäki 2012
LATE_SESSION_GAP = timedelta(hours=2)  # (H) a vigorous session ending this soon before sleep onset (Stutz 2019: ≤ 1 h)
VIGOROUS_HRR = 0.8  # (H) average HR ≥ 80 % of the heart-rate reserve: vigorous (Myllymäki 2012); easy is ≈ 60–70 %
VIGOROUS_MIN = 20  # (H) or this many minutes above it in its laps, else its km splits (an interval session)
ALTITUDE_M = 1600  # (H) Latshang 2013 studied 1 630–2 590 m
ALTITUDE_CARRY = 3  # (H) nights an altitude night carries to while no activity says where the athlete is
TZ_CHANGE_MIN = 60  # (H) a step of MORE than this: a 1-h clock change (DST) at home is no time zone change
# nights per zone crossed, from the night the change shows: 1 eastwards, 0.5 westwards, rounded up, 1 at least
# (Janse van Rensburg 2021: natural alignment ≈ 1 day per zone east, 0.5 west; the same rate under 3 zones, H)
TZ_EAST, TZ_WEST = 1.0, 0.5
JETLAG_ZONES = 3  # « décalage horaire » from 3 zones (Janse van Rensburg 2021), « fuseau changé » under
TZ_LOOKBACK = 10  # days (H)
RACE_WINDOW = 7  # (H) the race page: the nights up to J+7 never fire the alert
ILL_MAX = 14  # days an alert episode can run (H)
AXIS = (time(20, 0), time(12, 0))  # the timing chart's local axis
# whether COROS's « Sleep HR » line leaves a nap out: not shown (no HR curve), see the data notes
COROS_SLEEP_HR_NAP_VERIFIED = False

# context words, as the readouts print them (glyph ◇)
# « alert » an alert episode, never worded as a diagnosis (row 3)
TAG_WORDS = {"long": "après une sortie longue", "late": "sortie intense le soir", "altitude": "en altitude",
             "tz": "fuseau changé", "jetlag": "décalage horaire", "big": "après grosse sortie",
             "ultra": "après ultra", "alert": "FC de nuit haute", "late_nap": "après sieste tardive"}
# the context nights: they count like any night (in the bands, the means, the timing), but never fire the alert
CONTEXT = ("long", "late", "altitude", "tz", "jetlag", "big", "ultra")


def tag_words(tags, words=None) -> list[str]:
    """A night's tags as the readouts print them, each word once (`words`, which replaces some of TAG_WORDS, may
    say several tags alike: Santé's table, sante_sleep.WORDS)."""
    w = {**TAG_WORDS, **(words or {})}
    return list(dict.fromkeys(w[t] for t in sorted(tags)))
_VALUE = {"hr": "hr", "hrv": "hrv", "resp": "resp", "temp": "temp"}
_SOURCE = {"hr": "hr_source", "hrv": "hrv_source", "tst24": "source", "resp": "resp_source", "temp": "temp_source"}


def round5(t: datetime) -> datetime:
    """To the nearest 5 min (the watch's times are approximate)."""
    m = round((t.hour * 60 + t.minute + t.second / 60) / 5) * 5
    return datetime.combine(t.date(), time(0)) + timedelta(minutes=m)


def clock_min(t: datetime) -> int:
    """Minutes after 18:00 of the evening before, so midnight never breaks a median."""
    return (t.hour * 60 + t.minute - 18 * 60) % 1440


def clock5(m: float) -> str:
    """Minutes after 18:00 → « 23:35 », rounded to 5 min."""
    t = (int(round(m / 5)) * 5 + 18 * 60) % 1440
    return f"{t // 60:02d}:{t % 60:02d}"


@dataclass
class Night:
    day: date  # the wake-up day
    source: str | None = None  # the watch of the main night
    start: datetime | None = None  # main window, local
    end: datetime | None = None
    asleep: int | None = None  # minutes asleep in the main episode
    naps: list = field(default_factory=list)  # [(start, end, minutes asleep)] ending on this day
    sleep_series: str | None = None  # « COROS + WHOOP » when several devices measure the sleep (night_fusion)
    nap_source: str | None = None
    hr: float | None = None
    hr_min: float | None = None
    hr_method: str | None = None
    hr_nap_day: bool = False
    hr_source: str | None = None
    hrv: float | None = None
    hrv_n: int | None = None
    hrv_source: str | None = None
    resp: float | None = None
    resp_source: str | None = None
    temp: float | None = None  # skin temperature, °C
    temp_source: str | None = None
    measurement_notes: dict[str, str] = field(default_factory=dict)
    offset_sd: dict[str, float] = field(default_factory=dict)  # what is unknown of its scale (night_fusion)
    tz: int | None = None  # minutes east of UTC
    timeline: bool = False  # real stage intervals stored (Garmin)
    stages: dict | None = None  # minutes of the main night per stage {deep, light, rem, awake}, the watch's estimate
    tags: set = field(default_factory=set)
    resettled: bool = False  # « rendormi »

    @property
    def nap_min(self) -> int:
        """Minutes asleep in the naps stored under this day (those that end on it); its 24 h: day_tst24."""
        return sum(m for _, _, m in self.naps)

    @property
    def bed5(self) -> datetime | None:
        return round5(self.start) if self.start else None

    @property
    def wake5(self) -> datetime | None:
        return round5(self.end) if self.end else None

    def value(self, metric: str):
        """hr, hrv or resp (read on every night of every band: no dict built per call); the 24-h sleep needs the
        day before: night_value. A measured value counts in the bands and the 7-night means, whatever the night's
        tags."""
        return getattr(self, _VALUE[metric])

    def source_of(self, metric: str) -> str | None:
        if metric == "tst24" and self.sleep_series:
            return self.sleep_series
        return getattr(self, _SOURCE[metric])

    def in_axis(self, a: datetime, b: datetime) -> bool:
        """A segment that fits the timing chart's 20:00 → 12:00 axis of this night."""
        lo = datetime.combine(self.day - timedelta(days=1), AXIS[0])
        return lo <= a and b <= datetime.combine(self.day, AXIS[1])


# ── building the nights ─────────────────────────────────────────────────────

STAGES = ("awake", "light", "deep", "rem")  # Éveil · Léger · Profond · Paradoxal (WHOOP's order)


def stages_of(value) -> dict | None:
    """{awake, light, deep, rem} minutes (ints) from a `sleep` row's
    details["stages"], or None when it is missing or odd (no sleep stage, a
    negative or implausible value). « awake » may be missing: 0."""
    if not isinstance(value, dict):
        return None
    out = {}
    for k in STAGES:
        v = value.get(k, 0 if k == "awake" else None)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not 0 <= v <= 16 * 60:
            return None
        out[k] = int(round(v))
    return out if out["light"] + out["deep"] + out["rem"] > 0 else None


def _nap_parts(day: date, value: float, details: dict | None) -> list[tuple[datetime, datetime, int]]:
    """Each window with its share of the minutes asleep (in proportion to its length)."""
    if details and details.get("asleep_windows"):
        # iOS measures each nap separately, including its awake intervals.
        # Preserve those minutes rather than distributing a daily sum by span.
        return [(datetime.fromisoformat(a), datetime.fromisoformat(b), round(m))
                for a, b, m in details["asleep_windows"]]
    wins = nap_windows(day, details)
    total = sum((b - a).total_seconds() for a, b in wins)
    if not wins or total <= 0:
        return [(None, None, round(value))] if value else []
    return [(a, b, round(value * (b - a).total_seconds() / total)) for a, b in wins]


def build_nights(rows: dict[str, dict[date, tuple]], today: date) -> dict[date, Night]:
    """{day: Night} from {metric: {day: (value, details, source)}} (metrics sleep,
    nap, hrv, hr_night, resp_night), days ≤ today. Rows of the watch's own HRV
    average (no PaceForge method) are left out."""
    out: dict[date, Night] = {}

    def night(d):
        return out.setdefault(d, Night(d))

    for d, (v, det, src) in rows.get("sleep", {}).items():
        win = main_window(d, det)
        if d > today or v is None or win is None:
            continue
        n = night(d)
        n.start, n.end, n.asleep, n.source = win[0], win[1], round(v), src
        n.tz, n.timeline = (det or {}).get("tz"), bool((det or {}).get("timeline"))
        n.stages = stages_of((det or {}).get("stages"))
        n.sleep_series = (det or {}).get("series")
    for d, (v, det, src) in rows.get("nap", {}).items():
        if d <= today and v:
            night(d).naps = [p for p in _nap_parts(d, v, det)]
            night(d).nap_source = None if (det or {}).get("series") else src  # merged: any night may count them
    for d, (v, det, src) in rows.get("hrv", {}).items():
        if d <= today and supported_hrv(src, det):
            n = night(d)
            n.hrv, n.hrv_n, n.hrv_source = v, (det or {}).get("n"), series_source(src, det, "hrv")
            n.measurement_notes["hrv"] = measurement_note(src, det, "hrv")
            n.offset_sd["hrv"] = (det or {}).get("offset_sd", 0.0)
            if n.tz is None and (det or {}).get("tz") is not None:
                n.tz = det["tz"]
    for d, (v, det, src) in rows.get("hr_night", {}).items():
        if d <= today:
            n = night(d)
            n.hr, n.hr_min, n.hr_source = v, (det or {}).get("min"), series_source(src, det, "hr")
            n.measurement_notes["hr"] = measurement_note(src, det, "hr")
            n.offset_sd["hr"] = (det or {}).get("offset_sd", 0.0)
            n.hr_method, n.hr_nap_day = (det or {}).get("method"), bool((det or {}).get("nap_day"))
    for d, (v, det, src) in rows.get("resp_night", {}).items():
        if d <= today:
            n = night(d)
            # Garmin's own night average (no readings of ours) makes its own band, never mixed with ours (H)
            n.resp, n.resp_source = v, series_source(src, det, "resp")
            n.offset_sd["resp"] = (det or {}).get("offset_sd", 0.0)
    for d, (v, det, src) in rows.get("skin_temp", {}).items():
        if d <= today:
            n = night(d)
            n.temp, n.temp_source = v, series_source(src, det, "temp")
            n.offset_sd["temp"] = (det or {}).get("offset_sd", 0.0)
    # the « naps » that are a night's start (H, health.fold_naps), whichever watch stored them: folded into it
    for d in sorted(out):
        n = out[d]
        days = [x for x in (d - timedelta(days=1), d) if x in out]
        cands = [p for x in days if not out[x].nap_source or out[x].nap_source == n.source for p in out[x].naps]
        if n.start is None or n.asleep is None or not cands:
            continue
        daily = (rows.get("sleep", {}).get(d, (None, None, None))[1] or {}).get("daily")
        daily = daily if isinstance(daily, (int, float)) and not isinstance(daily, bool) else None
        start, end, asleep, joined, _ = fold_naps(n.start, n.end, n.asleep, cands, daily, n.naps)
        if joined:
            n.start, n.end, n.asleep = start, end, asleep
            for x in days:
                out[x].naps = [p for p in out[x].naps if p not in joined]
    # « rendormi »: a nap starting ≤ 3 h after the main wake (H)
    for n in out.values():
        if n.end:
            n.resettled = any(a and n.end <= a <= n.end + timedelta(hours=RESETTLE_H) for a, _, _ in n.naps)
    return dict(sorted(out.items()))


# ── context tags ────────────────────────────────────────────────────────────

def _local(s, t: datetime) -> datetime:
    offset = s.offset if s.offset is not None else getattr(s, "zone_offset", 0.0)
    return (t + timedelta(seconds=offset or 0)).replace(tzinfo=None)


def vigorous(s, rest: float, peak: float | None) -> bool:
    """A vigorous session (H): its average HR ≥ 80 % of the heart-rate reserve,
    or ≥ 20 min above that in its laps (else its km splits: `s.segs`, loaded
    by load_segments for the sessions that could tag a night). « late » reads
    it; an easy evening run (≈ 60–70 %) is not one. Without a cardiac reference,
    the heart-rate data cannot establish this context tag."""
    if not s.hr or peak is None:
        return False
    hard = rest + VIGOROUS_HRR * (peak - rest)
    return s.hr >= hard or sum(m for m, hr in (getattr(s, "segs", None) or ()) if hr >= hard) >= VIGOROUS_MIN


def tag_nights(nights: dict[date, Night], sessions=(), rest: float = 50.0, peak: float | None = None,
               day_alt: dict[date, float] | None = None) -> None:
    """Context tags on each night (see the module docstring), in place.
    `sessions`: sante_training.Session; `rest`/`peak`: the athlete's HR
    bounds; `day_alt`: {day: Garmin's average altitude that day} (day_altitudes)."""
    by_day = defaultdict(list)
    for s in sessions:
        by_day[s.day].append(s)
    for d, n in nights.items():
        before = by_day.get(d - timedelta(days=1), [])
        if any(s.minutes >= LONG_SESSION_MIN for s in before):
            n.tags.add("long")
        if any(vigorous(s, rest, peak) for s in late_candidates(n, before + by_day.get(d, []))):
            n.tags.add("late")
    _tag_altitude(nights, sessions, day_alt or {})
    _tag_timezones(nights, sessions)
    _tag_late_naps(nights)


def late_candidates(n: Night, sessions) -> list:
    """The sessions (of the day before and of the day) that tag night `n`
    « late » when they are vigorous: those ending ≤ 2 h before its sleep onset
    (H; Stutz 2019: ≤ 1 h). A night without a known onset has none."""
    if not n.start:
        return []
    out = []
    for s in sessions:
        end = _local(s, s.start) + timedelta(minutes=s.elapsed or s.minutes)
        if timedelta(0) <= n.start - end <= LATE_SESSION_GAP:
            out.append(s)
    return out


def _end(s) -> datetime:
    """A session's end on its local clock (naive), as late_candidates reads it."""
    return _local(s, s.start) + timedelta(minutes=s.elapsed or s.minutes)


def night_altitude(n: Night | None, d: date, by_end, day_alt: dict[date, float]) -> tuple[float | None, bool]:
    """Where the athlete slept the night that wakes on `d` (R2, H): (altitude in m or None, whether that day
    knew something: Garmin's altitude or an activity). First available of: (1) Garmin's average altitude of
    the day before (`day_alt`); (2) the ground altitude where the last outdoor activity that ended before
    sleep onset, the day before or that day (`by_end`: by the local day it ended; the day before only without
    a known onset), ended: looked up in the sync (Session.alt); (3) that activity's lowest point (Strava
    elev_low). An activity that cannot place the athlete (indoor, no position, a failed lookup) leaves the
    night untagged, and nothing carries across it."""
    if (a := day_alt.get(d - timedelta(days=1))) is not None:
        return a, True
    onset = n.start if n is not None else None
    days = (d - timedelta(days=1), d) if onset else (d - timedelta(days=1),)
    done = [s for x in days for s in by_end.get(x, ()) if onset is None or _end(s) <= onset]
    outdoor = [s for s in done if (s.located or s.elev_low is not None) and not s.indoor]
    if not outdoor:
        return None, bool(done)
    last = max(outdoor, key=_end)
    return (last.alt if last.alt is not None else last.elev_low), True


def _tag_altitude(nights: dict[date, Night], sessions, day_alt: dict[date, float]) -> None:
    """« en altitude » on each night slept at ≥ 1 600 m (night_altitude, H; Latshang 2013), carried to the
    following nights without any activity, 3 at most (H): a rest day up there is still a night up there. A
    summit reached from a valley is not one (the old highest-point rule): the end of the day says where the
    athlete slept."""
    if not nights:
        return
    by_end = defaultdict(list)
    for s in sessions:
        by_end[_end(s).date()].append(s)
    d, last, carry_until = min(nights), max(nights), None
    while d <= last:
        n = nights.get(d)
        alt, placed = night_altitude(n, d, by_end, day_alt)
        if alt is not None and alt >= ALTITUDE_M:
            carry_until = d + timedelta(days=ALTITUDE_CARRY)
            high = True
        elif placed:  # lower down, or somewhere unknown (indoors, a failed lookup): no carry across it
            carry_until, high = None, False
        else:
            high = carry_until is not None and d <= carry_until
        if high and n is not None:
            n.tags.add("altitude")
        d += timedelta(days=1)


def hr_segments(laps, splits) -> tuple:
    """((minutes, average HR), …) of an activity's laps, else of its km splits
    (Strava's shapes): what « ≥ 20 min above » and the Entraînement dial's
    load (sante_training.session_load) read; () without them."""
    for rows in (laps, splits):
        if not isinstance(rows, list):
            continue
        out = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            try:
                hr = float(r.get("average_heartrate") or 0)
                sec = float(r.get("moving_time") or r.get("elapsed_time") or 0)
            except (TypeError, ValueError):
                continue
            if hr > 0 and sec > 0:
                out.append((sec / 60, hr))
        if out:
            return tuple(out)
    return ()


def km_splits(laps, splits) -> tuple:
    """((minutes, km, average HR, grade or None), …) of an activity's km splits (Strava's splits_metric: their
    elevation difference over their distance is the grade), else of its laps that carry a distance (COROS's auto
    laps, no grade): what « FC en footing » reads (sante_training.comparable); () without them."""
    for rows, graded in ((splits, True), (laps, False)):
        if not isinstance(rows, list):
            continue
        out = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            try:
                hr = float(r.get("average_heartrate") or 0)
                sec = float(r.get("moving_time") or r.get("elapsed_time") or 0)
                m = float(r.get("distance") or 0)
                rise = r.get("elevation_difference")
                grade = float(rise) / m if graded and rise is not None and m > 0 else None
            except (TypeError, ValueError):
                continue
            if sec > 0 and m > 0:
                out.append((sec / 60, m / 1000, hr if hr > 0 else None, grade))
        if out:
            return tuple(out)
    return ()


async def read_segments(db: AsyncSession, sessions) -> None:
    """Each of `sessions` with an average HR and no `segs` yet gets its laps'
    (else its splits') HR segments (hr_segments) and its km splits (km_splits), in one read; () without
    them. The laps are Strava's, or COROS's auto laps stored in Strava's
    shape (coros.apply_details)."""
    from app.models.activity import Activity

    want = {}
    for s in sessions:
        if s.hr and getattr(s, "segs", None) is None:
            want.setdefault(s.id, []).append(s)
    if not want:
        return
    rows = (await db.execute(select(Activity.id, Activity.laps, Activity.splits_metric)
                             .where(Activity.id.in_(list(want))))).all()
    found = {i: (hr_segments(laps, splits), km_splits(laps, splits)) for i, laps, splits in rows}
    for i, ss in want.items():
        for s in ss:
            s.segs, kms = found.get(i, ((), ()))
            if hasattr(s, "splits"):
                s.splits = kms


async def load_segments(db: AsyncSession, nights: dict[date, Night], sessions) -> None:
    """Each session that could tag a night « late » (late_candidates) gets its
    laps' (else its splits') HR segments as `segs` (read_segments); the others
    keep None (their average alone is read)."""
    by_day = defaultdict(list)
    for s in sessions:
        by_day[s.day].append(s)
    await read_segments(db, [s for d, n in nights.items()
                             for s in late_candidates(n, by_day.get(d - timedelta(days=1), []) + by_day.get(d, []))])


def tz_nights(step: float) -> tuple[str, int]:
    """(tag, nights) of a UTC-offset step of `step` minutes (east > 0), the
    shorter way round: « décalage horaire » from 3 zones, else « fuseau
    changé », for ⌈1 × zones⌉ nights eastwards, ⌈0.5 × zones⌉ westwards, 1 at
    least (Janse van Rensburg 2021; the same rate under 3 zones, H)."""
    step = (step + 720) % 1440 - 720  # −12 h → +12 h
    zones = abs(step) / 60
    rate = TZ_EAST if step > 0 else TZ_WEST
    return ("jetlag" if zones >= JETLAG_ZONES else "tz"), max(1, math.ceil(rate * zones - 1e-9))


def _tag_timezones(nights: dict[date, Night], sessions) -> None:
    """« fuseau changé » / « décalage horaire » (tz_nights) on the night a new
    UTC offset shows (the night's own, else that of the sessions of the day
    before or that day) and the nights after it, by the zones crossed and the
    direction (Janse van Rensburg 2021)."""
    offset = {}
    for s in sorted(sessions, key=lambda s: s.start):
        if s.offset is not None:  # a session without a known offset says nothing about the time zone
            offset[s.day] = round(s.offset / 60)
    track = {}
    for d in sorted(set(nights) | set(offset)):
        n = nights.get(d)
        tz = n.tz if n and n.tz is not None else offset.get(d, offset.get(d - timedelta(days=1)))
        if tz is not None:
            track[d] = tz
    days = sorted(track)
    for i, d in enumerate(days):
        prev = next((days[j] for j in range(i - 1, -1, -1) if (d - days[j]).days <= TZ_LOOKBACK), None)
        if prev is not None and abs((track[d] - track[prev] + 720) % 1440 - 720) > TZ_CHANGE_MIN:
            tag, count = tz_nights(track[d] - track[prev])
            for k in range(count):
                if d + timedelta(days=k) in nights:
                    nights[d + timedelta(days=k)].tags.add(tag)


def _onsets(nights: dict[date, Night]) -> tuple[list[date], list[int]]:
    """The main nights' days and onsets (minutes after 18:00), by day: every night counts (as in timing)."""
    pairs = sorted((x, clock_min(m.start)) for x, m in nights.items() if m.start)
    return [x for x, _ in pairs], [v for _, v in pairs]


def nap_cutoff(nights: dict[date, Night], d: date, onsets=None) -> datetime | None:
    """When a nap becomes « tardive » for the night that wakes on `d`: on the
    evening before, min(the usual bedtime − 7 h, 16:00) (H; Mograss 2022 for
    the 7 h, Walsh 2021's 13:00–16:00 window); the usual bedtime is the median
    onset of the 28 days before (5 nights at least, every night counted), else
    this night's own onset. None without an onset. `onsets`: _onsets(nights),
    when read for many nights."""
    n = nights.get(d)
    if n is None or n.start is None:
        return None
    days, mins = onsets or _onsets(nights)
    beds = mins[bisect_left(days, d - timedelta(days=USUAL_BED_DAYS)):bisect_left(days, d)]
    bed = statistics.median(beds) if len(beds) >= USUAL_BED_NIGHTS else clock_min(n.start)
    evening = datetime.combine(d - timedelta(days=1), time(0))
    # clock_min counts from 18:00 of the evening before: 18 h after its midnight
    at = min(bed + 18 * 60 - LATE_NAP_H * 60, NAP_LATEST.hour * 60 + NAP_LATEST.minute)
    return evening + timedelta(minutes=at)


def _tag_late_naps(nights: dict[date, Night]) -> None:
    """« après sieste tardive » on a night after a nap that ended past its
    cut-off (nap_cutoff) and before its onset: an annotation, never judged
    (Ohayon 2017: no consensus on naps as a mark of good sleep), a word in the
    nights' table."""
    onsets = None
    for d, n in nights.items():
        ends = [b for m in (nights.get(d - timedelta(days=1)), n) if m for _, b, _ in m.naps
                if b and n.start and b <= n.start]
        if not ends:
            continue
        onsets = onsets or _onsets(nights)
        if (cut := nap_cutoff(nights, d, onsets)) is not None and any(cut <= b for b in ends):
            n.tags.add("late_nap")


def anchor_efforts(nights: dict[date, Night], efforts=()) -> list:
    """The efforts with D moved to the day before when the athlete slept after
    one and woke that same day (an ultra finished at 06:30, then asleep 07:00
    → 13:00: that sleep is its first night after, its morning the first in its
    window). sante_training.effort_day already does it for a finish before
    06:00 (H); this reads the nights for a later dawn finish."""
    from dataclasses import replace

    out = []
    for e in efforts:
        d0 = e.end.date()
        n = nights.get(d0)
        if e.day == d0 and n is not None and n.start is not None and n.start >= e.end:
            e = replace(e, day=d0 - timedelta(days=1))
        out.append(e)
    return out


def tag_efforts(nights: dict[date, Night], efforts=()) -> None:
    """The nights after an effort (sante_training.Effort, anchored:
    anchor_efforts), by the class of its nights (its duration whatever the
    sport, sante_training.NIGHT_TAGS), in place: a Longue « après une sortie
    longue » on D+1 (every Longue, the D+ rule included, whatever the 90-min
    rule saw), a Très longue « après grosse sortie » D+1 → D+3, an Ultra
    « après ultra » D+1 → D+4: they never fire the illness alert, and count
    in the bands and the means like any night. D+1 only when that sleep
    started after the effort ended (the sleep before a night start is not
    after it). Drawn like any night; counted in the 24-h totals (H)."""
    from app.services.sante_training import NIGHT_TAGS

    for e in efforts:
        if e.nights is None:
            continue
        tag, last = NIGHT_TAGS[e.nights]
        for k in range(1, last + 1):
            n = nights.get(e.day + timedelta(days=k))
            if n is not None and (k > 1 or n.start is None or n.start >= e.end):
                n.tags.add(tag)


# ── the athlete's normal ────────────────────────────────────────────────────

def device(series: str | None) -> str | None:
    """The watch (or Apple writer) behind a series: « Garmin (sommeil) » → « Garmin »."""
    return series.split(" (")[0] if series else series


def _latest_source(nights: dict[date, Night], metric: str, until: date) -> str | None:
    kept = _kept(nights)
    if kept is None:
        return _series_source(nights, metric, until)
    key = ("source", metric, until)
    if key not in kept:
        kept[key] = _series_source(nights, metric, until)
    return kept[key]


def _series_source(nights: dict[date, Night], metric: str, until: date) -> str | None:
    """The series `metric` reads as of `until`, never the latest night's (two devices taking turns would swap the
    series, its baseline and its trend, night after night; one night without stages would switch to an empty
    series). Among the devices that measured it in the last 7 days (else in the 28), the one with the most
    measured nights in the 28 days; within it, among its series measured in the
    last 7 days, the one with the most nights in the 28 (a one-off night of another calculation is no upgrade; a
    real upgrade takes over a week after the old calculation stops). Ties: the larger baseline (nights from day
    −67 to −8 on the series), then the series used the day before (read back to the last day the counts decide,
    so every day of a tie keeps one series), then a fixed order (DEVICE_ORDER, then by name) — never the latest
    night. No night in the 28 days: the latest series."""
    kept = _kept(nights)
    chain: list[tuple[date, list[str]]] = []  # days whose tie the day before breaks, the latest first
    d, prev = until, None
    for _ in range(SERIES_LOOKBACK + 1):
        key = ("series", metric, d)
        if kept is not None and key in kept:
            prev = kept[key]
            break
        tied = _series_tied(nights, metric, d)
        if len(tied) <= 1:
            prev = tied[0] if tied else None
            if kept is not None:
                kept[key] = prev
            break
        chain.append((d, tied))
        d -= timedelta(days=1)
    else:  # a tie on every day read back: the earliest one by the fixed order
        d, tied = chain.pop()
        prev = min(tied, key=_fixed_order)
        if kept is not None:
            kept[("series", metric, d)] = prev
    for d, tied in reversed(chain):
        same = [x for x in tied if prev is not None and device(x) == device(prev)]
        prev = prev if prev in tied else min(same or tied, key=_fixed_order)
        if kept is not None:
            kept[("series", metric, d)] = prev
    return prev


def share_series(target: dict[date, Night], source: dict[date, Night], until: date, days: int) -> None:
    """Inside memo(): `target`, a copy of `source`'s nights cut short (the 14-day history's, HISTORY_NIGHTS days),
    reads `source`'s series choice for the `days` days up to `until`. A day's series reads the nights up to it
    only, so `source`'s answer is the one that day had, however long a tie between series ran before the copy's
    first night (the tie reads back SERIES_LOOKBACK days, else after months of two watches in turn the history
    could read one where the live page read the other). Both stay unchanged: frozen."""
    kept = _kept(target)
    if kept is None:
        return
    freeze(source)
    for metric in _SOURCE:
        for k in range(days):
            x = until - timedelta(days=k)
            kept[("series", metric, x)] = _series_source(source, metric, x)


def _fixed_order(series: str) -> tuple:
    dev = device(series) or ""
    return (DEVICE_ORDER.index(dev) if dev in DEVICE_ORDER else len(DEVICE_ORDER), dev, series or "")


def _series_tied(nights: dict[date, Night], metric: str, until: date) -> list[str]:
    """The series `metric` could read as of `until` before the day-before and fixed-order ties (_series_source):
    one series when the counts decide, the tied ones else, none when it was never measured."""
    n28: dict[str, int] = defaultdict(int)
    seen: dict[str, date] = {}
    for k in range(SERIES_DAYS):
        x = until - timedelta(days=k)
        if night_value(nights, x, metric) is None:
            continue
        series = nights[x].source_of(metric)
        n28[series] += 1
        seen.setdefault(series, x)
    if not n28:
        last = max((x for x in nights if x <= until and night_value(nights, x, metric) is not None), default=None)
        return [nights[last].source_of(metric)] if last is not None else []
    active = [x for x, day in seen.items() if (until - day).days < SERIES_ACTIVE_DAYS] or list(n28)
    # Apple's SDNN enters no state: an RMSSD worn this week is read before it, however few its nights
    active = [x for x in active if "(SDNN sommeil)" not in x] or active
    base: dict[str, int] = {}

    def baseline_n(series: str) -> int:
        if series not in base:
            base[series] = baseline_count(nights, metric, until, series)
        return base[series]

    by_device: dict[str | None, list[str]] = defaultdict(list)
    for series in active:
        by_device[device(series)].append(series)
    dev_n28 = defaultdict(int)
    for series, count in n28.items():
        dev_n28[device(series)] += count
    tops = {}  # device → (its key, its tied top series)
    for dev, own in by_device.items():
        best = max(n28[x] for x in own)
        top = [x for x in own if n28[x] == best]
        if len(top) > 1:
            most = max(baseline_n(x) for x in top)
            top = [x for x in top if baseline_n(x) == most]
        tops[dev] = (dev_n28[dev], top)
    most = max(count for count, _ in tops.values())
    devices = [dev for dev, (count, _) in tops.items() if count == most]
    if len(devices) > 1:
        largest = max(baseline_n(tops[dev][1][0]) for dev in devices)
        devices = [dev for dev in devices if baseline_n(tops[dev][1][0]) == largest]
    return sorted((x for dev in devices for x in tops[dev][1]), key=_fixed_order)


# ── a memo for nights that no longer change (the score's 14-day history) ────

_MEMO: ContextVar[dict | None] = ContextVar("nights_memo", default=None)


@contextmanager
def memo():
    """A scope in which band(), mean7() and illness_alert() on the nights dicts passed
    to freeze() are computed once per arguments (Santé reads the same bands and
    alerts again for each day of the score's history)."""
    token = _MEMO.set({})
    try:
        yield
    finally:
        _MEMO.reset(token)


def freeze(nights: dict[date, Night]) -> dict[date, Night]:
    """Inside memo(): `nights` (its nights and their tags) will not change any
    more, so its bands and alerts can be kept. A no-op outside memo()."""
    m = _MEMO.get()
    if m is not None and id(nights) not in m:
        m[id(nights)] = (nights, {})  # the dict is held: its id cannot be reused while the scope lives
    return nights


def _kept(nights) -> dict | None:
    m = _MEMO.get()
    hit = m.get(id(nights)) if m else None
    return hit[1] if hit and hit[0] is nights else None


def retagged(n: Night, tags=()) -> Night:
    """A copy of a night with these tags (the others are not copied: a copy is never mutated but its tags)."""
    out = copy.copy(n)
    out.tags = set(tags)
    return out


def shrunk_sd(s: float, n: int, prior: float) -> float:
    """An SD of `n` nights shrunk towards `prior`: √((n·s² + k·σ0²)/(n + k)), k = 7 (H)."""
    return math.sqrt((n * s * s + PRIOR_NIGHTS * prior * prior) / (n + PRIOR_NIGHTS))


def band(nights: dict[date, Night], metric: str, until: date, source: str | None = None,
         full: bool = False) -> dict | None:
    kept = _kept(nights)
    if kept is None:
        return _band(nights, metric, until, source, full)
    key = ("band", metric, until, source, full)
    if key not in kept:
        kept[key] = _band(nights, metric, until, source, full)
    return kept[key]


def reference_min_nights(metric: str, source: str | None, *, full: bool = False) -> int:
    """The same minimum for a reference and its progress label; SDNN has no provisional band."""
    sdnn = metric == "hrv" and bool(source and "(SDNN sommeil)" in source)
    return MIN_BAND_NIGHTS if full or sdnn else MIN_PROVISIONAL_NIGHTS


def _band(nights: dict[date, Night], metric: str, until: date, source: str | None = None,
          full: bool = False) -> dict | None:
    """The reference of `metric` (hr, hrv, tst24, resp) from every measured night of the 60 days before `until`
    (excluded), whatever its tags, on one series (the one read the day before `until` unless
    `source`): None under 7 nights, `provisional` from 7 to 13 nights (« provisoire », H); `full`: None under 14
    nights. {center, sd (σ̂, the module docstring), lo, hi (± 0.5 σ̂: the smallest worthwhile change; tst24 ± 30
    min), mean (ln, HRV), alert (HR's illness line), up (breathing's line)}. Santé's baseline of a day is the one
    that stops a week before it (normal)."""
    source = source or _latest_source(nights, metric, until - timedelta(days=1))
    vals = []
    for k in range(1, BAND_DAYS + 1):
        x = until - timedelta(days=k)
        n = nights.get(x)
        if n is not None and n.source_of(metric) == source and (v := night_value(nights, x, metric)) is not None:
            vals.append(v)
    out = {"metric": metric, "n": len(vals), "source": source, "until": until,
           "provisional": len(vals) < MIN_BAND_NIGHTS}
    sdnn = metric == "hrv" and bool(source and "(SDNN sommeil)" in source)
    if len(vals) < reference_min_nights(metric, source, full=full):
        return None
    if metric == "hrv":
        logs = [math.log(v) for v in vals if v > 0]
        mean = statistics.fmean(logs)
        # The RMSSD variability prior is not evidence for Apple SDNN.
        sd = statistics.stdev(logs) if sdnn else shrunk_sd(statistics.stdev(logs), len(logs), HRV_SD_PRIOR)
        out.update(center=math.exp(mean), mean=mean, lo=math.exp(mean - SWC * sd), hi=math.exp(mean + SWC * sd),
                   sd=sd)
        return out
    med = statistics.median(vals)
    sd = 1.4826 * statistics.median(abs(v - med) for v in vals)  # robust
    if metric == "hr":
        # the trend compares a 7-night MEAN, so its centre is the baseline's mean and its spread the SD, shrunk
        # towards 4 % of the centre (H): against the median of a right-skewed HR (a few hot nights) the week would
        # read « above » on 26–32 % of ordinary mornings. The illness alert keeps the median + max(2 robust σ̂, 5 bpm)
        robust = shrunk_sd(sd, len(vals), HR_SD_PRIOR * med)
        mean = statistics.fmean(vals)
        sd = shrunk_sd(statistics.stdev(vals) if len(vals) > 1 else 0.0, len(vals), HR_SD_PRIOR * mean)
        out.update(center=mean, sd=sd, lo=mean - SWC * sd, hi=mean + SWC * sd, median=med, robust_sd=robust,
                   alert=med + max(ALERT_SD * robust, ALERT_MIN_BPM), end=med + ALERT_END_BPM)
    elif metric == "tst24":
        out.update(center=med, sd=sd, lo=med - SLEEP_BAND_MIN, hi=med + SLEEP_BAND_MIN)
    elif metric == "temp":
        sd = shrunk_sd(sd, len(vals), TEMP_SD_PRIOR)
        half = max(TEMP_RANGE_MIN, TEMP_RANGE_SD * sd)
        out.update(center=med, sd=sd, lo=med - half, hi=med + half, up=med + half)
    else:  # resp: no band drawn, one upper line (RESP_UP_MIN, RESP_UP_SD)
        sd = shrunk_sd(sd, len(vals), RESP_SD_PRIOR)
        out.update(center=med, sd=sd, lo=None, hi=None, up=med + max(RESP_UP_MIN, RESP_UP_SD * sd))
    return out


def baseline_until(d: date) -> date:
    """The exclusive end of day `d`'s baseline: its 60 days run from d − 67 to d − 8 (BASELINE_LAG)."""
    return d - timedelta(days=BASELINE_LAG)


def normal(nights: dict[date, Night], metric: str, d: date) -> dict | None:
    """The usual values day `d` reads (Santé's cards, their status lines and the daily state): the baseline of the
    nights from d − 67 to d − 8 (never the very week its trend judges) on the series its trend reads
    (mean_source)."""
    return band(nights, metric, baseline_until(d), source=mean_source(nights, metric, d))


def drawn_band(nights: dict[date, Night], metric: str, d: date) -> dict | None:
    """The exact reference the trend and state read: normal(), including while it builds.

    Recent nights never stand in for missing earlier observations. Such a fallback would include the week
    being judged, then abruptly replace its centre and spread when enough older nights became available.
    The card draws no band until this same lagged window has enough nights on its own series.
    """
    return normal(nights, metric, d)


def mean_source(nights: dict[date, Night], metric: str, today: date) -> str | None:
    """The series the trend of `today` reads (_series_source): it is judged against that series' baseline only
    (Dial 2025)."""
    return _latest_source(nights, metric, today)



def mean7(nights: dict[date, Night], metric: str, today: date) -> dict | None:
    kept = _kept(nights)
    if kept is None:
        return _mean7(nights, metric, today)
    key = ("mean7", metric, today)
    if key not in kept:
        kept[key] = _mean7(nights, metric, today)
    return kept[key]


def _week_days(nights: dict[date, Night], metric: str, today: date, source: str | None) -> list[date]:
    """The days of the last 7 (today included) measured on `source`, the latest first."""
    out = []
    for k in range(WEEK_DAYS):
        x = today - timedelta(days=k)
        n = nights.get(x)
        if n is not None and n.source_of(metric) == source and night_value(nights, x, metric) is not None:
            out.append(x)
    return out


def _week(nights: dict[date, Night], metric: str, today: date, source: str | None) -> list:
    """The values of the last 7 days (today included) on `source`."""
    return [night_value(nights, x, metric) for x in _week_days(nights, metric, today, source)]


def _mean7(nights: dict[date, Night], metric: str, today: date) -> dict | None:
    """The mean of every measured night of the last 7 days on the series (HRV: exp of the mean ln), {value, n};
    None under 3 nights."""
    vals = _week(nights, metric, today, _latest_source(nights, metric, today))
    if len(vals) < MIN_MEAN_NIGHTS:
        return None
    v = math.exp(statistics.fmean(math.log(x) for x in vals)) if metric == "hrv" else statistics.fmean(vals)
    return {"value": v, "n": len(vals)}


def baseline_count(nights: dict[date, Night], metric: str, d: date, source: str | None = None) -> int:
    """How many nights day `d`'s baseline holds (days −67 → −8) on `source` (default: its series)."""
    source = source or mean_source(nights, metric, d)
    until = baseline_until(d)
    count = 0
    for k in range(1, BAND_DAYS + 1):
        x = until - timedelta(days=k)
        n = nights.get(x)
        if n is not None and n.source_of(metric) == source and night_value(nights, x, metric) is not None:
            count += 1
    return count


def reference_count(nights: dict[date, Night], metric: str, d: date, source: str | None = None) -> int:
    """Progress in the reference actually read by cards and score: only days d − 67 to d − 8."""
    return baseline_count(nights, metric, d, source)


def reference_remaining(nights: dict[date, Night], metric: str, d: date) -> int:
    """Nights until this series can fill its reference, assuming it keeps being measured each coming night.

    Only observations known on `d` are read. A night enters the reference eight days after its wake-up day;
    nights expiring before then never advance progress. A series switch restarts on that series' own history.
    """
    source = mean_source(nights, metric, d)
    required = reference_min_nights(metric, source)
    if reference_count(nights, metric, d, source) >= required:
        return 0
    known = [x for x, n in nights.items() if x <= d and n.source_of(metric) == source
             and night_value(nights, x, metric) is not None]
    lag = BASELINE_LAG + 1
    for j in range(1, required + lag + 1):
        lo = d + timedelta(days=j - BAND_DAYS - BASELINE_LAG)
        hi = d + timedelta(days=j - lag)
        count = sum(lo <= x <= hi for x in known) + max(0, j - lag)
        if count >= required:
            return j
    return required + lag


T_MAX = 2.0  # (H) under sante_score.Z_FLOOR, so a far enough night always reads « outside »
ALERT_OFFSET_SD = {"hr": 1.0, "resp": 0.4, "temp": 0.2}  # (H) an alert never rests on a scale less known than this


def scale_doubt(nights: dict[date, Night], metric: str, days, d: date) -> float:
    """How little is known of the scale of `days`' nights against day `d`'s baseline, in the metric's unit (ln for
    HRV): the gap between their mean offset_sd and the baseline's. A device in both cancels out; 0 for one device."""
    def mean(xs):
        sds = [nights[x].offset_sd.get(metric, 0.0) for x in xs if x in nights and nights[x].value(metric) is not None]
        return statistics.fmean(sds) if sds else 0.0

    until = baseline_until(d)
    return abs(mean(days) - mean(until - timedelta(days=k) for k in range(1, BAND_DAYS + 1)))


def threshold(offsets, nb: int, doubt: float = 0.0) -> float:
    """T = max(0.5, 1.28·√(Σᵢⱼ ρ^|tᵢ − tⱼ| / n7² + (1 + ρ)/((1 − ρ)·n_b))), ρ = 0.3 (H): 1.28 standard errors of
    the difference between the week's mean and the baseline's, for nights correlated from one to the next (an
    AR(1) of lag-1 correlation ρ), the week's n7 nights at their own days `offsets` (tᵢ, in days) and the
    baseline's `nb` nights (1.28/√n7 alone would ignore both the correlation and the baseline's own error: 17 %
    of a stable athlete's mornings would read « below »). T ≈ 0.67
    for 7 nights in a row against 60, never under the 0.5 SD band of Vesterinen 2016 and Javaloyes 2019. Under
    ρ = 0.3 a stable athlete reads « outside » on about 10–11 % of mornings; more if their nights are more
    correlated (≈ 15 % at ρ = 0.5), fewer if less (≈ 5 % at 0). `doubt` (SD units): the unknown part of a new
    device's scale (scale_doubt), one more variance; T stays under T_MAX with it."""
    days = list(offsets)
    n = len(days)
    var = sum(TREND_RHO ** abs(i - j) for i in days for j in days) / (n * n)
    var += (1 + TREND_RHO) / ((1 - TREND_RHO) * max(nb, 1))
    t = max(SWC, SWC_Z * math.sqrt(var))
    return max(t, min(T_MAX, SWC_Z * math.sqrt(var + doubt ** 2))) if doubt else t


def trend(nights: dict[date, Night], metric: str, d: date) -> dict | None:
    kept = _kept(nights)
    if kept is None:
        return _trend(nights, metric, d)
    key = ("trend", metric, d)
    if key not in kept:
        kept[key] = _trend(nights, metric, d)
    return kept[key]


def _trend(nights: dict[date, Night], metric: str, d: date) -> dict | None:
    """Day `d`'s 7-day trend of `metric` (hrv, hr) on its series against its baseline (C3, the module
    docstring): {source, n (nights in the 7 days), last (last night measured on the series), value (the 7-night
    mean, geometric for HRV), baseline (drawn_band: None, provisional or full), z, T, status (in, below, above;
    None without a baseline or under 3 nights)}; None when the metric was never measured."""
    source = mean_source(nights, metric, d)
    if source is None:
        return None
    days = _week_days(nights, metric, d, source)
    vals = [night_value(nights, x, metric) for x in days]
    n = nights.get(d)
    last = n is not None and n.source_of(metric) == source and n.value(metric) is not None
    # The card and state use this same dated reference; a young series never compares a week to itself.
    b = drawn_band(nights, metric, d)
    out = {"metric": metric, "source": source, "n": len(vals), "last": last, "baseline": b, "value": None,
           "z": None, "T": None, "status": None,
           "baseline_n": b["n"] if b else reference_count(nights, metric, d, source)}
    if len(vals) < MIN_MEAN_NIGHTS:
        return out
    mean = statistics.fmean(math.log(v) for v in vals) if metric == "hrv" else statistics.fmean(vals)
    out["value"] = math.exp(mean) if metric == "hrv" else mean
    if b is None or not b.get("sd"):
        return out
    z = (mean - (b["mean"] if metric == "hrv" else b["center"])) / b["sd"]
    t = threshold([(x - d).days for x in days], b["n"], scale_doubt(nights, metric, days, d) / b["sd"])
    out.update(z=z, T=t, status="below" if z <= -t else "above" if z >= t else "in")
    return out


# ── the 24 hours before the morning's wake ──────────────────────────────────

def _main(n: Night | None) -> bool:
    return n is not None and n.asleep is not None and n.end is not None


def _split_naps(nights: dict[date, Night], x: date) -> dict[str, list]:
    """Day `x`'s stored naps by the morning that counts each of them, once (H,
    module docstring), [(start, end, minutes)] each:
    - own: x's morning — ended before its wake, « rendormi » (≤ 3 h after
      it: part of its night) or without times;
    - ahead: the next morning's (x + 1, a main night) — a later nap that
      ended in the 24 h before its wake, its minutes inside them;
    - back: x's morning too — what no next morning counts (before those
      24 h, or the next morning has no main night) once that morning is in
      the data: never lost;
    - pending: the same while the next morning is not in the data yet (the
      latest day's afternoon nap): no morning counts it yet;
    - alone: a day without a main night, what the next morning does not
      count: drawn on its own bar (« sieste seule »), in no 24-h total."""
    out: dict[str, list] = {"own": [], "ahead": [], "back": [], "pending": [], "alone": []}
    n = nights.get(x)
    if n is None:
        return out
    nxt = nights.get(x + timedelta(days=1))
    main = _main(n)
    for a, b, m in n.naps:
        if main and (a is None or b is None or b <= n.end or n.end <= a <= n.end + timedelta(hours=RESETTLE_H)):
            out["own"].append((a, b, m))
            continue
        rest = m
        if (a is not None and b is not None and _main(nxt) and
                (not n.nap_source or n.nap_source == nxt.source) and (nxt.start is None or b <= nxt.start)):
            lo = nxt.end - timedelta(hours=24)
            inside = 0 if b <= lo else m if a >= lo else round(m * (b - lo).total_seconds() / (b - a).total_seconds())
            if inside > 0:
                out["ahead"].append((a, b, inside))
            rest = m - inside
        if rest <= 0:
            continue
        if not main:
            out["alone"].append((a, b, rest))
        elif x + timedelta(days=1) <= max(nights):
            out["back"].append((a, b, rest))
        else:
            out["pending"].append((a, b, rest))
    return out


def day_naps(nights: dict[date, Night], d: date) -> list[tuple[datetime | None, datetime | None, int]]:
    """The naps the morning of `d` counts in its 24 h (day_tst24), each nap by
    one morning only (_split_naps, module docstring): its own naps that ended
    before its wake, its « rendormi » ones and those without times; the day
    before's later naps that ended in the 24 h before its wake (their minutes
    inside them); and its own later naps no next morning counts once that
    morning has passed (never lost). [] without a main night."""
    if not _main(nights.get(d)):
        return []
    mine = _split_naps(nights, d)
    out = mine["own"] + mine["back"] + _split_naps(nights, d - timedelta(days=1))["ahead"]
    return sorted(out, key=lambda x: x[0] or datetime.min)


def pending_naps(nights: dict[date, Night], d: date) -> list[tuple[datetime | None, datetime | None, int]]:
    """The later naps of `d` no morning counts yet: the next morning is not in
    the data (today's afternoon nap; the Sommeil card: « comptée dans ta
    prochaine nuit »)."""
    return _split_naps(nights, d)["pending"]


def day_tst24(nights: dict[date, Night], d: date) -> int | None:
    """Minutes asleep in the 24 h before the main wake of `d`: the main night
    and the naps day_naps counts, each nap by one morning only (a later nap
    of `d` no next morning counts too, once that morning has passed). None
    without a main night that morning (a nap alone has no 24-h total). The
    figure of the Sommeil ring, the score, each day's bar, the tst24 bands and
    the sleep owed (slept_before_wake)."""
    n = nights.get(d)
    if n is None or n.asleep is None:
        return None
    return n.asleep + sum(m for _, _, m in day_naps(nights, d))


def bar_nap_min(nights: dict[date, Night], d: date) -> int:
    """The nap minutes day `d`'s bar stacks over its night (Santé's, the race page's): those its 24 h counts
    (day_naps: each nap on one bar only); a day without a main night, its naps the next morning does not count
    (« sieste seule », no 24-h total)."""
    n = nights.get(d)
    if n is None:
        return 0
    if n.asleep is None:
        return sum(m for _, _, m in _split_naps(nights, d)["alone"])
    return sum(m for _, _, m in day_naps(nights, d))


def slept_before_wake(nights: dict[date, Night], d: date) -> int | None:
    """The sleep of the morning of `d` the sleep owed reads (sante_sleep.sleep_need): day_tst24's figure, each
    nap counted by one morning only (day_naps), never repaid twice; a nap no morning counts is still its own
    day's. None without a main night."""
    return day_tst24(nights, d)


def night_value(nights: dict[date, Night], d: date, metric: str):
    """The value of `metric` (hr, hrv, resp: the night's own; tst24: day_tst24, which reads the day before) of day
    `d`, None when not measured: what the bands and the 7-night means read."""
    if metric == "tst24":
        return day_tst24(nights, d)
    n = nights.get(d)
    return None if n is None else n.value(metric)


# ── timing ──────────────────────────────────────────────────────────────────

def timing(nights: dict[date, Night], today: date, days: int = 28) -> dict:
    """Median onset and wake (minutes after 18:00, local clock) over the main
    nights of the last `days` days, and once 8 nights are there (H) their
    spread (SD of the onset, the regularity measure of ANSI/CTA/NSF-2052.1-A)
    and `bed_near`, the nights whose onset is within 1 h of the median (the
    RU-SATED window: Ravyts 2021), what the page shows. Every night counts,
    whatever its tags; a « rendormi » wake counts in
    neither the wake median nor its spread (H)."""
    ns = [n for d, n in nights.items() if today - timedelta(days=days - 1) <= d <= today and n.start]
    beds = [clock_min(n.start) for n in ns]
    wakes = [clock_min(n.end) for n in ns if not n.resettled]
    out = {"n": len(ns), "bed": statistics.median(beds) if beds else None,
           "wake": statistics.median(wakes) if wakes else None, "bed_sd": None, "wake_sd": None,
           "regular_ok": len(ns) >= REGULARITY_NIGHTS, "bed_near": None}
    if out["regular_ok"]:
        out["bed_sd"] = statistics.stdev(beds)  # the standard's measure (ANSI/CTA/NSF-2052.1-A)
        out["wake_sd"] = statistics.stdev(wakes) if len(wakes) >= REGULARITY_NIGHTS else None
        out["bed_near"] = sum(1 for b in beds if abs(b - out["bed"]) <= REGULAR_WINDOW)  # what the page shows
    return out


# ── illness alert ───────────────────────────────────────────────────────────

def alert_night(nights: dict[date, Night], races, d: date) -> bool:
    """A night that may fire the alert: measured HR, no context tag (a rise is
    expected after an ultra or a long-haul flight), not a COROS nap day (its
    « Sleep HR » unverified), not after a race (`races`: [(day, name)], the
    race page's Routes and sessions marked as races)."""
    n = nights.get(d)
    if not n or n.hr is None or not n.tags.isdisjoint(CONTEXT):
        return False
    if n.hr_nap_day and n.hr_method == "coros_sleep_summary" and not COROS_SLEEP_HR_NAP_VERIFIED:
        return False
    return not any(0 <= (d - rd).days <= RACE_WINDOW for rd, _ in races)  # race week may fire it, not after


def illness_alert(nights: dict[date, Night], today: date, races=()) -> dict | None:
    kept = _kept(nights)
    if kept is None:
        return _illness_alert(nights, today, races)
    # the races it reads: those of the 8 days up to today (« not after a race », alert_night)
    key = ("alert", today, tuple(sorted(rd for rd, _ in races if 0 <= (today - rd).days <= RACE_WINDOW + 1)))
    if key not in kept:
        kept[key] = _illness_alert(nights, today, races)
    return kept[key]


def _two_nights(nights: dict[date, Night], metric: str, today: date) -> tuple[list[float], str] | None:
    """Last night's and the night before's values of `metric`, both measured on one series and neither
    context-tagged (CONTEXT: after an effort, altitude, a time zone, an evening session, alcohol: a rise is
    expected there), with that series; None otherwise."""
    n1, n2 = nights.get(today - timedelta(days=1)), nights.get(today)
    if not (n1 and n2) or n1.value(metric) is None or n2.value(metric) is None:
        return None
    if n1.source_of(metric) != n2.source_of(metric):
        return None
    if not (n1.tags.isdisjoint(CONTEXT) and n2.tags.isdisjoint(CONTEXT)):
        return None
    if scale_doubt(nights, metric, [n1.day, n2.day], today) > ALERT_OFFSET_SD.get(metric, math.inf):
        return None
    return [n1.value(metric), n2.value(metric)], n2.source_of(metric)


def resp_up_nights(nights: dict[date, Night], today: date) -> dict | None:
    """The breathing flag (C4, an illness signal, its own reason of the state): the mean of last night and the
    night before, on one series, neither
    context-tagged, ≥ the median + max(1 /min, 2 σ̂) of that series' full baseline (14 nights, days −67 to −8;
    Miller 2020: night-to-night SD ≈ 0.5 /min, a rise precedes illness). {days, values, mean, line}; None otherwise
    (about 5 % of healthy days cross a 2-SD line by chance: never an illness sentence on its own)."""
    two = _two_nights(nights, "resp", today)
    if two is None:
        return None
    vals, source = two
    b = band(nights, "resp", baseline_until(today), source=source, full=True)
    mean = statistics.fmean(vals)
    if not b or mean < b["up"]:
        return None
    return {"days": [today - timedelta(days=1), today], "values": vals, "mean": mean, "line": b["up"]}


def _illness_alert(nights: dict[date, Night], today: date, races=()) -> dict | None:
    """The two nights in a row (yesterday's and today's) each ≥ the HR alert line — the median + max(2 σ̂, 5 bpm)
    of the FULL baseline (14 nights, never a provisional one) from day −67 to day −8 of the series that measured
    both (one baseline per series: a new watch has none for 3 weeks, so no alert): {days, values, threshold, hi
    (the trend band's top), end (the median + 3 bpm: the episode's end, alert_episodes), resp_up, temp_up, source}; None
    otherwise (no baseline, a night missing or tagged, two series)."""
    d2, d1 = today, today - timedelta(days=1)
    if not all(alert_night(nights, races, d) for d in (d1, d2)):
        return None
    src = nights[d2].hr_source
    if nights[d1].hr_source != src or scale_doubt(nights, "hr", [d1, d2], today) > ALERT_OFFSET_SD["hr"]:
        return None
    b = band(nights, "hr", baseline_until(today), source=src, full=True)  # specific, not sensitive (Quer 2021)
    if not b:
        return None
    vals = [nights[d1].hr, nights[d2].hr]
    if not all(v >= b["alert"] for v in vals):
        return None
    def up_too(metric: str) -> bool | None:
        """The two nights' mean over this signal's own line; None without its full baseline on one series."""
        series, (x1, x2) = nights[d2].source_of(metric), (nights[d1].value(metric), nights[d2].value(metric))
        if not series or nights[d1].source_of(metric) != series:
            return None
        own = band(nights, metric, baseline_until(today), source=series, full=True)
        return bool(x1 is not None and x2 is not None and (x1 + x2) / 2 >= own["up"]) if own else None

    temp_up = up_too("temp") if scale_doubt(nights, "temp", [d1, d2], today) <= ALERT_OFFSET_SD["temp"] else None
    return {"days": [d1, d2], "values": vals, "threshold": b["alert"], "hi": b["hi"], "end": b["end"],
            "resp_up": up_too("resp"), "temp_up": temp_up, "source": src}


def alert_episodes(nights: dict[date, Night], today: date, races=(), days: int = BAND_DAYS + 7) -> set[date]:
    """The nights of the alert episodes of the last `days` days (H): from the first of the 2 nights, while the
    measured nights stay above the median + 3 bpm of the alert's baseline (ALERT_END_BPM; 14 days at most). Not
    the trend band's top (mean + 0.5 σ̂, often within a beat of the mean): the « FC de nuit haute » tag would then
    run its 14 days on nights already back to usual."""
    out: set[date] = set()
    d = today - timedelta(days=days)
    while d <= today:
        a = illness_alert(nights, d, races)
        if a and a["days"][0] not in out:
            k = a["days"][0]
            while k <= min(today, a["days"][0] + timedelta(days=ILL_MAX)):
                n = nights.get(k)
                if n and n.hr is not None and n.hr <= a["end"] and k > a["days"][1]:
                    break
                out.add(k)
                k += timedelta(days=1)
        d += timedelta(days=1)
    return out


# ── reading ─────────────────────────────────────────────────────────────────

NIGHT_ROWS = ("sleep", "nap", "hrv", "hr_night", "resp_night", "skin_temp")  # never the former self-report's (health.FEEL)


async def read_rows(db: AsyncSession, user_id: int, lo: date, hi: date,
                    metrics: tuple[str, ...] = NIGHT_ROWS, valid=None, merge: bool = True) -> dict[str, dict[date, tuple]]:
    """{metric: {day: (value, details, source)}} of the nightly rows, every device cleaned and merged (night_fusion);
    `merge` False: one device's own value a day, for a reader that must name its source (the MCP server). `valid`: a caller's own test of a row, before a
    source is chosen (a row refused never hides another source's)."""
    from app.services.health_sources import select_metrics
    from app.services.night_fusion import fuse

    rows = (await db.scalars(
        select(HealthMetric)
        .where(HealthMetric.user_id == user_id, HealthMetric.metric.in_(metrics),
               HealthMetric.date >= lo, HealthMetric.date <= hi))).all()
    # A legacy/unsupported row must not hide the other watch's usable night.
    sleep_rows = {(r.date, r.source): r for r in rows if r.metric == "sleep"}
    usable = [r for r in rows if apple_usable(r, sleep_rows) and
              (r.metric != "sleep" or main_window(r.date, r.details) is not None)
              and (r.metric != "hrv" or supported_hrv(r.source, r.details))
              and (valid is None or valid(r))]
    if merge:
        return fuse(usable, hi)
    chosen = select_metrics(usable)
    out: dict[str, dict[date, tuple]] = defaultdict(dict)
    for (d, metric), row in chosen.items():
        out[metric][d] = (row.value, row.details or {}, row.source)
    return out


def rest_hr(nights: dict[date, Night], today: date) -> float:
    """The athlete's resting HR for the « vigorous » test: the median nightly
    HR of the last 60 days on the latest watch and calculation (3 nights at
    least), else 50. Never mix filtered and unfiltered measurements."""
    source = _latest_source(nights, "hr", today)
    vals = [n.hr for d, n in nights.items() if today - timedelta(days=BAND_DAYS) < d <= today and n.hr
            and 25 <= n.hr <= 100 and n.hr_source == source]
    return statistics.median(vals) if len(vals) >= 3 else 50.0


def tag_alerts(nights: dict[date, Night], today: date, races=()) -> None:
    """« FC de nuit haute » on the nights of the alert episodes (alert_episodes),
    in place: a word in the nights' table, never worded as « malade »."""
    for d in alert_episodes(nights, today, races):
        if d in nights:
            nights[d].tags.add("alert")


SANTE_ROWS = NIGHT_ROWS


def tag_activities(nights: dict[date, Night], sessions=(), efforts=(), rest: float = 50.0,
                   peak: float | None = None, day_alt: dict[date, float] | None = None) -> None:
    """Santé v4's tags, from the activities alone, in place: the context of
    each night (sortie longue la veille, sortie intense le soir, altitude
    with Garmin's day altitudes `day_alt`, fuseau) and « après grosse
    sortie » (`efforts`: sante_training.efforts, anchored on these nights).
    No planned race, no check-in; « FC de nuit haute » comes after
    (tag_alerts)."""
    tag_nights(nights, sessions, rest, peak, day_alt)
    tag_efforts(nights, anchor_efforts(nights, efforts))


async def day_altitudes(db: AsyncSession, user_id: int, lo: date, hi: date) -> dict[date, float]:
    """{day: Garmin's average altitude where the watch was worn} (its steps row, garmin.parse_summary): the
    night after each day is placed by it first (night_altitude)."""
    alt = HealthMetric.details["alt"].as_float()
    rows = await db.execute(select(HealthMetric.date, alt).where(
        HealthMetric.user_id == user_id, HealthMetric.metric == "steps", HealthMetric.source == "Garmin",
        HealthMetric.date >= lo, HealthMetric.date <= hi, alt.is_not(None)))
    return {d: float(v) for d, v in rows.all()}


async def load_nights(db: AsyncSession, user_id: int, today: date, days: int = 400, sessions=(), efforts=(),
                      rest: float | None = None, peak: float | None = None,
                      day_alt: dict[date, float] | None = None) -> dict[date, Night]:
    """Santé's nights of the last `days` days, tagged from the activities
    and Garmin's day altitudes (`day_alt`, else day_altitudes: tag_activities),
    then « FC de nuit haute » (the alert episodes). `rest` None: from the
    nights (rest_hr)."""
    lo = today - timedelta(days=days)
    rows = await read_rows(db, user_id, lo, today, SANTE_ROWS)
    nights = build_nights(rows, today)
    if rest is None:
        rest = rest_hr(nights, today)
    if day_alt is None:
        day_alt = await day_altitudes(db, user_id, lo, today)
    await load_segments(db, nights, sessions)
    tag_activities(nights, sessions, efforts, rest, peak, day_alt)
    tag_alerts(nights, today)
    return nights
