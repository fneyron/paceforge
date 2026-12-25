"""Health data: one value per day and metric, PaceForge's own nightly values.

The athlete's COROS watch (app.services.coros, source "COROS") and Garmin watch
(app.services.garmin, source "Garmin") give, per night (named by its wake-up
day), values PaceForge computes from their raw data and writes once per day
(store_daily → HealthMetric; a COROS sync also deletes the nightly rows it no
longer yields for the days its parsers read, never a Garmin one):
- sleep      : minutes asleep in the MAIN sleep episode, as the watch gives it
               (naps never count in it; a « nap » that is the night's start is
               folded into it when read: nights.build_nights, fold_naps);
               {main_start, main_end: local ISO "YYYY-MM-DDTHH:MM", period (min,
               awake included), tz (min east of UTC, when known), timeline (True
               when real stage intervals were stored: Garmin sleepLevels),
               bedtime, wake ("HH:MM", what older readers use), daily (COROS's
               own « Daily Sleep (incl. naps) », a cross-check only), stages
               ({deep, light, rem, awake} minutes of the main night, the
               watch's estimate: COROS's « Sleep Summary » when it is the main
               sleep's, Garmin's DTO else its sleepLevels summed), stages_read
               (written by a sync that reads the stages: the 60 days are read
               again once for the nights written before, nights_upgraded),
               naps_folded (written by a COROS sync that keeps the naps over
               the night and deletes its stale rows, NAPS_FOLDED)}
- nap        : minutes asleep in the day's naps (a nap belongs to the day it
               ends; one over the main window or just before it is kept here,
               folded into the night when read: fold_naps);
               {period, windows: [["2026-10-07T06:42", "2026-10-07T09:07"]],
               legacy (COROS « includes legacy reported durations »)}. Rows
               written before 2026-10 keep « HH:MM » windows: read them with
               nap_windows().
- hrv        : PaceForge's nightly HRV, exp(mean ln RMSSD) of the raw readings
               inside the main window; {n, tz, method: "ln_mean_main"}. Garmin
               additionally records scope: sleep_stages_v1 (detected wake and
               unknown gaps out) or main_window_v1 (no timed stages). Rows
               without that method are the watch's own average (written before
               2026-10): never read as PaceForge's.
- hr_night   : nightly heart rate; {min, max, method, nap_day}. Garmin: mean of
               the sleepHeartRate readings selected like HRV ("points", scope);
               COROS: its « Sleep HR » line, which sits in the summary of the
               main sleep ("coros_sleep_summary", see docs/sante-v3-data-notes.md).
- resp_night : overnight respiration (Garmin, Apple Santé or Health Connect); {method}.
- skin_temp  : skin temperature of the night, °C (WHOOP: its recovery's skin_temp_celsius); {method}; only with
               the consent that names it (health_consent.ADDED).
- hr_day     : average heart rate of the day; {min, max} (a « watch worn » marker)
- steps      : steps of the day; {kcal, exercise (min)} (same)
- feel       : the former self-report (« ressenti », source "PaceForge"), no longer
               written nor read since 2026-10-31 (owner: « Supprime aussi le
               ressenti manuel »); the rows stored before stay until the consent's
               withdrawal or the account's deletion, and are in the export (FEEL).

Brand values (load, recovery, stress, fitness, hrv_norm, body_battery,
sleep_score, vo2max, the watch's daytime resting HR "rhr") are no longer read
nor written; rows already stored stay (Réglages still counts them).

Raw samples (HealthSample, local wall-clock times, kept 400 days) are Garmin's
real stage intervals, kept as the hypnogram's timeline only: no daily value is
ever made from samples (the watch's main window is the night; 2026-10-14: the
aggregation of sample-only sources, the Apple import PaceForge had before, had
no producer left and is gone).

Older rows may come from the Apple Health import PaceForge had before.
"""
import logging
import math
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.health import HealthMetric, HealthSample
from app.services.health_sources import family
from app.services.night_measurements import ASLEEP, WINDOW, series_source

logger = logging.getLogger(__name__)

# what a watch writes per day now (store_daily)
NIGHT_METRICS = ("sleep", "nap", "hrv", "hr_night", "resp_night", "skin_temp")
# brand values: no longer read nor written; stored rows stay until a later purge
BRAND_METRICS = ("load", "recovery", "stress", "fitness", "hrv_norm", "body_battery", "sleep_score", "vo2max",
                 "rhr")
DAILY_METRICS = NIGHT_METRICS + ("hr_day", "steps") + BRAND_METRICS
# what Réglages lists, in this order (brand rows already stored included: « what is synced »)
DAILY_LABELS = {"sleep": "Sommeil", "nap": "Siestes", "hrv": "VFC", "hr_night": "FC de nuit",
                "resp_night": "Respiration", "skin_temp": "Température de peau", "hr_day": "FC du jour", "steps": "Pas",
                "load": "Charge", "recovery": "Récupération", "stress": "Stress", "fitness": "Niveau",
                "hrv_norm": "Normale VFC", "body_battery": "Body Battery", "sleep_score": "Score de sommeil",
                "vo2max": "VO2 max", "rhr": "FC au repos"}
WATCH_SOURCES = ("COROS", "Garmin")
HRV_METHOD = "ln_mean_main"
# WHOOP gives one HRV per night, its recovery's « hrv_rmssd_milli » (RMSSD, ms), no readings: written as WHOOP's own
# value under this method (connectors/whoop.py), never mixed with PaceForge's own (another series, its own baseline)
WHOOP_HRV_METHOD = "whoop_recovery_rmssd"


@dataclass
class Sample:
    metric: str
    kind: str  # sleep stage, "" for quantities
    start: datetime  # local wall clock, naive
    end: datetime
    value: float  # sleep: minutes
    source: str = ""




# ── local times as stored ───────────────────────────────────────────────────

def iso_min(t: datetime) -> str:
    """datetime(2026, 10, 7, 6, 42) → '2026-10-07T06:42' (local, naive)."""
    return t.strftime("%Y-%m-%dT%H:%M")


def parse_local(s) -> datetime | None:
    try:
        return datetime.fromisoformat(str(s)).replace(tzinfo=None, second=0, microsecond=0)
    except (TypeError, ValueError):
        return None


def _hhmm(s) -> time | None:
    try:
        h, m = (int(x) for x in str(s).split(":")[:2])
        return time(h, m)
    except (TypeError, ValueError):
        return None


def nap_windows(day: date, details: dict | None) -> list[tuple[datetime, datetime]]:
    """The local (start, end) of a `nap` row's windows. New rows hold ISO
    datetimes; older ones « HH:MM » pairs, read as ending on `day` and starting
    the day before when the start is later than the end."""
    out = []
    for w in (details or {}).get("windows") or []:
        if not isinstance(w, (list, tuple)) or len(w) != 2:
            continue
        a, b = parse_local(w[0]), parse_local(w[1])
        if a is None or b is None:
            ta, tb = _hhmm(w[0]), _hhmm(w[1])
            if ta is None or tb is None:
                continue
            b = datetime.combine(day, tb)
            a = datetime.combine(day - timedelta(days=1) if ta > tb else day, ta)
        if b > a:
            out.append((a, b))
    return out


def main_window(day: date, details: dict | None) -> tuple[datetime, datetime] | None:
    """The local (start, end) of a `sleep` row's main window: its ISO bounds,
    else (older rows) « HH:MM » bedtime and wake, the wake on `day`."""
    det = details or {}
    a, b = parse_local(det.get("main_start")), parse_local(det.get("main_end"))
    if a and b and b > a:
        return a, b
    ta, tb = _hhmm(det.get("bedtime")), _hhmm(det.get("wake"))
    if ta is None or tb is None or det.get("from_in_bed"):
        return None
    b = datetime.combine(day, tb)
    a = datetime.combine(day - timedelta(days=1) if ta > tb else day, ta)
    return (a, b) if b > a else None


# ── naps: what counts as one (H) ────────────────────────────────────────────

NAP_MAX = timedelta(hours=6)


def nap_guard(day: date, windows, main: tuple[datetime, datetime] | None = None) -> list[tuple[datetime, datetime]]:
    """The windows that can be a nap of `day` (H, PaceForge's own guards):
    - it lasts more than 0 and at most 6 h;
    - it ends between 12:00 the day before and 23:59 that day (COROS keeps
      legacy naps dated 1982).
    A window over the main one (`main`, still passed) is kept since 2026-10-09: it is that
    night's start or end, folded into it when the nights are read (fold_naps,
    nights.build_nights: its minutes outside the night added once, the overlap
    never twice). Dropped here, as before, its minutes were lost (owner's
    report 2026-10-09: COROS's 23:03 → 00:09 « nap » of a 23:57 → 04:58
    night); folded when stored, a later sync that read the night without it
    would lose them too. Every watch's naps come through here (COROS and
    Garmin: nap_daily)."""
    lo, hi = datetime.combine(day - timedelta(days=1), time(12, 0)), datetime.combine(day, time(23, 59, 59))
    return sorted((a, b) for a, b in windows or [] if timedelta(0) < b - a <= NAP_MAX and lo <= b <= hi)


def nap_daily(day: date, asleep: float | None, period: float | None, windows,
              main: tuple[datetime, datetime] | None = None, legacy: bool = False) -> "Daily | None":
    """One `nap` value for `day` from what a watch says (minutes asleep, period,
    windows), the guards applied. When some windows go, the minutes asleep
    shrink in proportion; when they all go, so does the nap (its minutes can't
    be trusted). Without any window (Garmin's napTimeSeconds alone) the minutes
    are kept as they are."""
    if not isinstance(asleep, (int, float)) or not 1 <= asleep <= 600:
        return None
    windows = list(windows or [])
    kept = nap_guard(day, windows, main)
    if windows and not kept:
        return None
    span = lambda ws: sum((b - a).total_seconds() for a, b in ws) / 60  # noqa: E731
    if windows and len(kept) < len(windows):
        asleep = round(asleep * span(kept) / span(windows))
        period = round(span(kept))
        if asleep < 1:
            return None
    period = period if isinstance(period, (int, float)) and asleep <= period <= 720 else (
        round(span(kept)) if kept else None)
    details = {"period": period, "windows": [[iso_min(a), iso_min(b)] for a, b in kept]}
    if legacy:
        details["legacy"] = True
    return Daily("nap", day, round(asleep), details)


# ── naps that are the night's start (H) ─────────────────────────────────────

NAP_JOIN = timedelta(minutes=30)  # (H) a « nap » ending this soon before the night starts is its start


def nap_shares(asleep: float, windows) -> list[tuple[datetime, datetime, float]]:
    """Each window with its share of the day's minutes asleep, in proportion to
    its length (a watch gives one total for the day's naps)."""
    wins = [(a, b) for a, b in windows or [] if b > a]
    span = sum((b - a).total_seconds() for a, b in wins)
    return [(a, b, asleep * (b - a).total_seconds() / span) for a, b in wins] if span > 0 else []


def fold_naps(start: datetime, end: datetime, asleep: float, parts, daily: float | None = None, own=()) -> tuple:
    """The night [start, end] with the « naps » that are part of it folded in
    (H; owner's report 2026-10-09: COROS's 23:03 → 00:09 « nap » was the start
    of its 23:57 → 04:58 night, shown as « + sieste » over it, then its 57 min
    lost once a guard dropped it). A nap joins the night when it overlaps its
    window or ends at most 30 min before it starts (one 30 min before a nap
    that joined, too): its start becomes the bedtime (its end the wake when it
    runs past it), and only its minutes asleep outside the window are added
    (its share by length: an overlap never counts twice). A nap starting after
    the wake stays a nap (≤ 3 h after it: « rendormi », nights.RESETTLE_H).
    `daily`: the watch's own total of the day (COROS's « Daily Sleep, incl.
    naps », which holds the naps listed under that day, `own`): the night
    never goes over it less those that stay, plus what the naps listed under
    the day before added, nor under its own minutes. So a night can end over
    its own day's « Daily Sleep »: a nap COROS lists under the day before (one
    ending before midnight) is in that day's « Daily Sleep », and once folded
    it leaves that day's 24 h for this one (each nap once, nights.day_naps):
    the two days together never go over COROS's two figures. `parts`:
    [(start, end, minutes asleep)] (nap_shares; a part without times never
    joins). Returns (start, end, minutes asleep, joined, left)."""
    left = [p for p in parts if p[0] is not None and p[1] is not None]
    timeless = [p for p in parts if p[0] is None or p[1] is None]
    joined, total, other, grew = [], float(asleep), 0.0, True
    while grew:  # a nap that joined moves the bedtime: the one before it may now be within 30 min
        grew = False
        for p in sorted(left, key=lambda p: p[1], reverse=True):
            a, b, m = p
            if not timedelta(0) < b - a <= NAP_MAX:
                continue
            if (a < end and b > start) or timedelta(0) <= start - b <= NAP_JOIN:
                inside = max(timedelta(0), min(b, end) - max(a, start))
                added = m * (1 - inside / (b - a))
                total += added
                other += 0 if p in own else added
                start, end = min(start, a), max(end, b)
                joined.append(p)
                left.remove(p)
                grew = True
    left += timeless
    if daily is not None and joined:
        stay = sum(p[2] for p in own if p in left)
        total = max(asleep, min(total, daily - stay + other))
    return start, end, round(total), joined, left


# ── the former self-report ──────────────────────────────────────────────────

# its rows' metric: kept in the database (data_export's ressenti.json, erased with the health data), never read by a
# page or a computation (owner, 2026-10-31)
FEEL = "feel"


# ── storage + daily aggregation ─────────────────────────────────────────────

RAW_RETENTION_DAYS = 400
_INSERT_CHUNK = 2000


async def _consented(db: AsyncSession, user_id: int, what: str, n: int, source: str) -> bool:
    """The storage's gate (GDPR art. 9.2.a): health data is written only with the athlete's consent to the current
    text; else it is dropped, and logged (never the values)."""
    from app.services import health_consent

    if await health_consent.allowed(db, user_id):
        return True
    if n:
        logger.info("%s: %d health %s of user %d not stored: no consent to health data", source or "Health", n,
                    what, user_id)
    return False


async def store_samples(db: AsyncSession, user_id: int, samples: list[Sample]) -> dict:
    """Idempotent upsert of raw samples (key: metric, start, source, stage): Garmin's real stage intervals, the
    hypnogram's timeline only. No daily value is ever made from them (2026-10-14: the aggregation of sample-only
    sources — the Apple import PaceForge had before — had no producer left; a night comes whole, store_daily, the
    phone's through apple_nights). `days` stays in the counts for its callers: always {}. Nothing is written
    without the athlete's consent to health data (health_consent.allowed): the counts say so."""
    if not await _consented(db, user_id, "samples", len(samples), samples[0].source if samples else ""):
        return {"received": len(samples), "inserted": 0, "updated": 0, "unchanged": 0, "by_metric": {}, "days": {},
                "no_consent": True}
    keyed: dict[tuple, Sample] = {}
    for s in samples:
        keyed[(s.metric, s.start, s.source, s.kind)] = s
    inserted = updated = 0
    by_metric: dict[str, list[Sample]] = defaultdict(list)
    for s in keyed.values():
        by_metric[s.metric].append(s)

    for metric, items in by_metric.items():
        lo = min(s.start for s in items)
        hi = max(s.start for s in items)
        rows = await db.execute(
            select(HealthSample.id, HealthSample.start_at, HealthSample.source, HealthSample.kind,
                   HealthSample.value, HealthSample.end_at)
            .where(HealthSample.user_id == user_id, HealthSample.metric == metric,
                   HealthSample.start_at >= lo, HealthSample.start_at <= hi)
        )
        existing = {(r.start_at, r.source, r.kind): r for r in rows.all()}
        to_insert, to_update = [], []
        for s in items:
            row = existing.get((s.start, s.source, s.kind))
            if row is None:
                to_insert.append({"user_id": user_id, "metric": metric, "kind": s.kind,
                                  "start_at": s.start, "end_at": s.end, "value": s.value,
                                  "source": s.source})
            elif abs(row.value - s.value) > 1e-6 or row.end_at != s.end:
                to_update.append({"id": row.id, "value": s.value, "end_at": s.end})
        for i in range(0, len(to_insert), _INSERT_CHUNK):
            await db.execute(insert(HealthSample), to_insert[i:i + _INSERT_CHUNK])
        if to_update:
            await db.execute(update(HealthSample), to_update)
        inserted += len(to_insert)
        updated += len(to_update)

    cutoff = datetime.now() - timedelta(days=RAW_RETENTION_DAYS)
    await db.execute(delete(HealthSample).where(
        HealthSample.user_id == user_id, HealthSample.start_at < cutoff))
    await db.flush()
    return {
        "received": len(samples),
        "inserted": inserted,
        "updated": updated,
        "unchanged": len(keyed) - inserted - updated,
        "by_metric": {m: len(v) for m, v in by_metric.items()},
        "days": {},
    }


@dataclass
class Daily:
    metric: str  # one of DAILY_METRICS
    day: date
    value: float
    details: dict | None = None


STALE_MAX = 3  # (H) stale rows of one metric a sync may delete: more is an answer read wrong, not COROS's change


async def _one_writer(db: AsyncSession, user_id: int, source: str) -> None:
    """One transaction at a time writes this athlete's values of this source: the next one waits for its commit,
    then reads its rows. WHOOP announces a night twice in the same second (sleep.updated, recovery.updated): both
    pushes saw no row yet and the second insert broke uq_health_metrics_day_source (production, 24 Dec 2026)."""
    if db.get_bind().dialect.name == "postgresql":  # SQLite (the tests) has one writer anyway
        await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"health:{source}"), user_id)))


async def store_daily(db: AsyncSession, user_id: int, rows: list[Daily], source: str,
                      covered: dict[str, set[date]] | None = None) -> dict:
    """Idempotent upsert of values that are already one per day and source.
    `covered`: {metric: the days this sync's parsers read for it}: a row
    of this `source` on one of those days that `rows` no longer holds is
    deleted (a value the watch no longer gives, a night value its guards now
    reject: else the stale row stays shown for good). Other sources' rows,
    other metrics and days outside `covered` are never touched. A safety (H):
    when a metric would lose more than STALE_MAX rows, or every row it has on
    those days (2 or more), nothing of it is deleted and it is logged — an
    answer worded anew that its parser half read must never erase the history
    (main only stopped updating it). Returns {inserted, updated, deleted,
    stale_kept, by_metric}. Without the athlete's consent to health data
    (health_consent.allowed) nothing is written nor deleted: the counts are
    zero, with no_consent, and a log line says so (the sync's activities are
    stored all the same: they are not written here)."""
    if not await _consented(db, user_id, "daily values", len(rows), source):
        return {"inserted": 0, "updated": 0, "deleted": 0, "stale_kept": 0, "by_metric": {}, "no_consent": True}
    from app.services import health_consent

    if any(r.metric in health_consent.ADDED for r in rows) and not await health_consent.allowed(db, user_id, added=True):
        rows = [r for r in rows if r.metric not in health_consent.ADDED]
    await _one_writer(db, user_id, source)
    keyed = {(r.metric, r.day): r for r in rows}
    inserted = updated = deleted = kept = 0
    for metric, days in sorted((covered or {}).items()):
        if not days:
            continue
        mine = (HealthMetric.user_id == user_id, HealthMetric.source == source, HealthMetric.metric == metric)
        have = set((await db.execute(select(HealthMetric.date).where(
            *mine, HealthMetric.date.in_(sorted(days))))).scalars())
        stale = sorted(have - {d for m, d in keyed if m == metric})
        if not stale:
            continue
        if len(stale) > STALE_MAX or (len(stale) >= 2 and len(stale) == len(have)):
            logger.warning("%s sync for user %d: %d stale %s rows of %d kept (%s → %s), not deleted",
                           source, user_id, len(stale), metric, len(have), stale[0], stale[-1])
            kept += len(stale)
            continue
        res = await db.execute(delete(HealthMetric).where(*mine, HealthMetric.date.in_(stale)))
        deleted += res.rowcount or 0
    by_metric: dict[str, int] = defaultdict(int)
    for metric in sorted({m for m, _ in keyed}):
        items = [r for (m, _), r in keyed.items() if m == metric]
        by_metric[metric] = len(items)
        existing = {m.date: m for m in (await db.execute(select(HealthMetric).where(
            HealthMetric.user_id == user_id, HealthMetric.metric == metric,
            HealthMetric.source == source,
            HealthMetric.date >= min(r.day for r in items),
            HealthMetric.date <= max(r.day for r in items)))).scalars()}
        for r in items:
            row = existing.get(r.day)
            if row is None:
                db.add(HealthMetric(user_id=user_id, date=r.day, metric=metric, value=r.value,
                                    source=source, details=r.details, n_samples=1))
                inserted += 1
            elif abs(row.value - r.value) > 1e-6 or row.details != r.details:
                row.value, row.details = r.value, r.details
                updated += 1
    await db.flush()
    return {"inserted": inserted, "updated": updated, "deleted": deleted, "stale_kept": kept,
            "by_metric": dict(by_metric)}


STAGES_READ = "stages_read"  # in a `sleep` row's details: written by a sync that reads the stages (2026-10-08)
# in a `sleep` row's details: written by a COROS sync that keeps the « naps » over the night (nap_guard: folded into
# it when read) and deletes the rows it no longer yields (2026-10-09; nights_upgraded: the 60 days are read again
# once, so the naps the guard dropped before come back)
NAPS_FOLDED = "naps_folded"


async def nights_upgraded(db: AsyncSession, user_id: int, source: str, today: date | None = None,
                          days: int = 60, key: str = "main_start") -> bool:
    """False while a watch still has nights without `key` in their details
    inside the window a backfill rewrites (the last `days` days) and none with
    it: its sync then reads those days again, once. `key` « main_start »: the
    format written before 2026-10 (no main window, the watch's HRV average, no
    nightly HR); STAGES_READ: the nights written before the stage minutes were
    stored (2026-10-08). Old nights beyond the window, or none in it (a watch
    no longer worn at night), can never be rewritten: they never ask again
    (else every sync would read 60 days)."""
    today = today or _today(None)
    base = (HealthMetric.user_id == user_id, HealthMetric.source == source, HealthMetric.metric == "sleep")
    old = (await db.execute(select(func.count(HealthMetric.id)).where(
        *base, HealthMetric.date >= today - timedelta(days=days - 1),
        HealthMetric.details[key].as_string().is_(None)))).scalar()
    if not old:
        return True
    new = (await db.execute(select(func.count(HealthMetric.id)).where(
        *base, HealthMetric.details[key].as_string().is_not(None)))).scalar()
    return bool(new)


# HRV is not one number across devices: Apple Health stores SDNN, COROS,
# Garmin, Oura, WHOOP, Withings and Polar their overnight RMSSD — for the same night, often twice as high. The
# fitness signal (compute_form, kept for its readers) compares only days on the
# scale of the latest one (hrv_same_scale): never a COROS week against an
# Apple baseline.
RMSSD_SOURCES = ("COROS", "Garmin", "Oura", "WHOOP", "Withings", "Polar", "Health Connect")


def hrv_same_scale(values: dict[date, float], sources: dict[date, str | None]) -> dict[date, float]:
    """The HRV days measured on the same scale as the latest one (see RMSSD_SOURCES)."""
    if not values:
        return values
    rmssd = lambda d: family(sources.get(d)) in RMSSD_SOURCES  # noqa: E731
    latest = rmssd(max(values))
    return {d: v for d, v in values.items() if rmssd(d) == latest}


async def drop_stale_intervals(db: AsyncSession, user_id: int, source: str,
                               nights: dict[date, tuple[datetime, datetime]], samples: list[Sample]) -> int:
    """A night's stage intervals move when the watch revises it: the intervals
    of a re-read night (around its main window) that are no longer produced go,
    or old and new ones would add up. Returns how many went."""
    keep = {(s.start, s.kind) for s in samples if s.metric == "sleep"}
    n = 0
    for _, (a, b) in nights.items():
        rows = await db.execute(select(HealthSample.id, HealthSample.start_at, HealthSample.kind).where(
            HealthSample.user_id == user_id, HealthSample.metric == "sleep", HealthSample.source == source,
            HealthSample.start_at >= a - timedelta(hours=6), HealthSample.start_at < b + timedelta(hours=2)))
        stale = [r.id for r in rows.all() if (r.start_at, r.kind) not in keep]
        if stale:
            await db.execute(delete(HealthSample).where(HealthSample.id.in_(stale)))
            n += len(stale)
    return n


# ── fitness signal ──────────────────────────────────────────────────────────

RECENT_DAYS = 7
BASELINE_DAYS = 60
MIN_BASELINE_DAYS = 14
MIN_RECENT_DAYS = 3
SHORT_SLEEP_MIN = 6 * 60

FORM_LABELS = {
    "fresh": "Bien récupéré",
    "ok": "Forme normale",
    "watch": "À surveiller",
    "fatigue": "Fatigue probable",
    "unknown": "Pas encore assez de données",
}


def compute_form(days: dict[str, dict[date, float]], today: date) -> dict:
    """Last 7 days against the 60 days before them (the baseline).

    Rule (the classic HRV-guided-training reading: Plews, Buchheit, Kiviniemi):
    - strong signals, each enough for "fatigue probable":
        7-day HRV mean below baseline mean − 1 SD; 7-day resting HR ≥ baseline + 5 bpm
    - mild signals: HRV below mean − ½ SD; resting HR ≥ baseline + 3 bpm;
        sleep below 6 h a night on average, or 45 min under its own baseline
    - HRV is read on ln(RMSSD), its SD floored at 0.05 (≈ 5 %); the band and
      the means are given back in ms;
    - fatigue = one strong or two mild; watch = one mild; fresh = none and HRV
      above mean + ½ SD; ok = none. Unknown until HRV or resting HR has
      14 baseline days and 3 recent days.
    """
    recent_lo = today - timedelta(days=RECENT_DAYS - 1)
    base_hi = recent_lo - timedelta(days=1)
    base_lo = base_hi - timedelta(days=BASELINE_DAYS - 1)

    def split(metric):
        series = days.get(metric, {})
        recent = [v for d, v in series.items() if recent_lo <= d <= today]
        base = [v for d, v in series.items() if base_lo <= d <= base_hi]
        return recent, base

    out: dict = {
        "hrv_7d": None, "hrv_baseline": None, "hrv_sd": None, "hrv_z": None, "hrv_band": None, "hrv_delta_pct": None,
        "rhr_7d": None, "rhr_baseline": None, "rhr_sd": None, "rhr_delta_bpm": None,
        "sleep_avg_min": None, "sleep_baseline_min": None, "sleep_delta_min": None,
    }
    strong, mild, reasons = 0, 0, []
    usable = False
    hrv_high = False

    # HRV on ln(RMSSD): it is skewed, and its noise grows with its level (Plews 2013)
    recent, base = split("hrv")
    recent, base = [math.log(v) for v in recent if v > 0], [math.log(v) for v in base if v > 0]
    if recent:
        out["hrv_7d"] = round(math.exp(statistics.fmean(recent)), 1)
    if len(recent) >= MIN_RECENT_DAYS and len(base) >= MIN_BASELINE_DAYS:
        usable = True
        mean = statistics.fmean(base)
        # a very steady baseline must not turn a 2 % dip into a signal (day-to-day
        # overnight HRV normally varies 10–15 %)
        sd = max(statistics.stdev(base), 0.05)
        r = statistics.fmean(recent)
        z = (r - mean) / sd
        out.update(hrv_baseline=round(math.exp(mean), 1), hrv_sd=round(sd, 3), hrv_z=round(z, 2),
                   hrv_band=(round(math.exp(mean - 0.5 * sd), 1), round(math.exp(mean + 0.5 * sd), 1)),
                   hrv_delta_pct=round((math.exp(r - mean) - 1) * 100, 1))
        if z < -1:
            strong += 1
            reasons.append("VFC nettement sous ta normale")
        elif z < -0.5:
            mild += 1
            reasons.append("VFC un peu sous ta normale")
        elif z > 0.5:
            hrv_high = True

    recent, base = split("rhr")
    if recent:
        out["rhr_7d"] = round(statistics.fmean(recent), 1)
    if len(recent) >= MIN_RECENT_DAYS and len(base) >= MIN_BASELINE_DAYS:
        usable = True
        mean = statistics.fmean(base)
        delta = statistics.fmean(recent) - mean
        # SD floored at 1.5 bpm: a very steady baseline must not make 2 bpm "ill"
        out.update(rhr_baseline=round(mean, 1), rhr_sd=round(max(statistics.stdev(base), 1.5), 1),
                   rhr_delta_bpm=round(delta, 1))
        if delta >= 5:
            strong += 1
            reasons.append(f"FC au repos +{delta:.0f} bpm")
        elif delta >= 3:
            mild += 1
            reasons.append(f"FC au repos +{delta:.0f} bpm")

    recent, base = split("sleep")
    if recent:  # shown from one night on, like HRV and resting HR
        out["sleep_avg_min"] = round(statistics.fmean(recent))
    if len(recent) >= MIN_RECENT_DAYS:  # …but a signal only from three
        avg = statistics.fmean(recent)
        base_mean = statistics.fmean(base) if len(base) >= MIN_BASELINE_DAYS else None
        if base_mean is not None:
            out.update(sleep_baseline_min=round(base_mean), sleep_delta_min=round(avg - base_mean))
        if avg < SHORT_SLEEP_MIN or (base_mean is not None and avg < base_mean - 45):
            mild += 1
            reasons.append("nuits courtes")

    if not usable:
        status = "unknown"
    elif strong or mild >= 2:
        status = "fatigue"
    elif mild == 1:
        status = "watch"
    elif hrv_high:
        status = "fresh"
    else:
        status = "ok"

    seen = set()
    for metric in ("hrv", "rhr", "sleep"):
        seen.update(d for d in days.get(metric, {}) if base_lo <= d <= today)
    # what the verdict waits for: the best of HRV and resting HR
    nights = [split(m) for m in ("hrv", "rhr")]
    out.update(status=status, label=FORM_LABELS[status], reasons=reasons,
               days_of_data=len(seen), as_of=today,
               nights_recent=max(len(r) for r, _ in nights), nights_base=max(len(b) for _, b in nights))
    return out


async def _daily_series(db: AsyncSession, user_id: int, lo: date, hi: date,
                        metrics=("hrv", "hr_night", "sleep")) -> tuple[dict[str, dict[date, float]], set[str]]:
    """{metric: {day: value}} (HRV on one scale only, PaceForge's own nightly
    value for the watches; nightly HR under the key "rhr" the fitness signal
    reads) and the sources behind it."""
    rows = await db.execute(
        select(HealthMetric.metric, HealthMetric.date, HealthMetric.value, HealthMetric.source, HealthMetric.details)
        .where(HealthMetric.user_id == user_id, HealthMetric.metric.in_(metrics),
               HealthMetric.date >= lo, HealthMetric.date <= hi)
    )
    series: dict[str, dict[date, float]] = defaultdict(dict)
    hrv_sources: dict[date, str | None] = {}
    groups: dict[str, dict[date, str | None]] = defaultdict(dict)
    scoped = set()
    sources: set[str] = set()
    for metric, d, v, source, det in rows.all():
        if metric == "hrv" and source in WATCH_SOURCES and (det or {}).get("method") != HRV_METHOD:
            continue  # the watch's own average (older rows): never read as PaceForge's
        key = "rhr" if metric == "hr_night" else metric
        series[key][d] = v
        if metric in ("hrv", "hr_night"):
            groups[key][d] = series_source(source, det, "hrv" if metric == "hrv" else "hr")
            if source == "Garmin" and (det or {}).get("scope") in (ASLEEP, WINDOW):
                scoped.add(key)
        if metric == "hrv":
            hrv_sources[d] = source
        sources.add(family(source) if family(source) in RMSSD_SOURCES else "Apple Santé")
    if "hrv" in series:
        series["hrv"] = hrv_same_scale(series["hrv"], hrv_sources)
    for key in scoped:
        if series[key]:
            latest = groups[key][max(series[key])]
            series[key] = {d: v for d, v in series[key].items() if groups[key][d] == latest}
    return series, sources


def _today(latest: date | None) -> date:
    """The server runs on UTC while the data is on the athlete's clock: a morning
    reading in Asia can be dated 'tomorrow' for the server. Take the later one."""
    today = datetime.now(timezone.utc).date()
    if latest and today < latest <= today + timedelta(days=1):
        return latest
    return today


async def current_form(db: AsyncSession, user_id: int, today: date | None = None) -> dict:
    """{status, label, reasons, hrv_delta_pct, rhr_delta_bpm, sleep_avg_min,
    days_of_data, …} — meant to be read later by the race model (estimates,
    heart-rate caps) as well as by the dashboard card."""
    if today is None:
        latest = (await db.execute(
            select(func.max(HealthMetric.date)).where(HealthMetric.user_id == user_id)
        )).scalar()
        today = _today(latest)
    lo = today - timedelta(days=RECENT_DAYS + BASELINE_DAYS)
    series, _ = await _daily_series(db, user_id, lo, today)
    return compute_form(series, today)


def fmt_minutes(m: float | None) -> str:
    if m is None:
        return "—"
    m = int(round(m))
    return f"{m // 60}h{m % 60:02d}"


# ── helpers ─────────────────────────────────────────────────────────────────

def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _recent(dt: datetime | None, hours: int = 36) -> bool:
    return bool(dt) and datetime.now(timezone.utc) - _as_utc(dt) < timedelta(hours=hours)


def _ago(dt: datetime | None) -> str | None:
    if not dt:
        return None
    minutes = int((datetime.now(timezone.utc) - _as_utc(dt)).total_seconds() // 60)
    if minutes < 1:
        return "à l'instant"
    if minutes < 60:
        return f"il y a {minutes} min"
    if minutes < 48 * 60:
        return f"il y a {minutes // 60} h"
    return f"il y a {minutes // 1440} j"
