"""COROS's nights as PaceForge's own nightly values (HealthMetric, source « COROS »): the main sleep, its stages,
the night's HRV from the raw readings, the « Sleep HR », the naps, and the days a sync read (covered_days), from
what coros_parse read. services.coros stores them at each sync."""
import re
from bisect import bisect_left, bisect_right
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.health import HealthMetric
from app.services.coros_parse import _day_blocks, local_time, night_hrv
from app.services.health import HRV_METHOD, NAPS_FOLDED, STAGES_READ, Daily, fold_naps, iso_min, nap_daily, nap_shares

SOURCE = "COROS"


HR_PERIOD_TOLERANCE = 15  # (H) min between the summary's total and the main period


def _ok(value, lo: float, hi: float) -> bool:
    return isinstance(value, (int, float)) and lo <= value <= hi


def _main_period(ov: dict) -> int:
    """The main episode's minutes, awake included: the period line, else the window."""
    return ov.get("period") or round((ov["end"] - ov["start"]).total_seconds() / 60)


def night_stages(row: dict | None, ov: dict) -> dict | None:
    """The main night's stage minutes {deep, light, rem, awake} from its
    « Sleep Summary » (parse_daily_sleep), only when that summary is the main
    sleep's: its total is the main period within 15 min (H, as hr_night) and
    its stages add up to that total within 15 min (H). Never the « Sleep
    metrics scope: daily » ratios (the naps are mixed in)."""
    if not row or row.get("total") is None or abs(row["total"] - _main_period(ov)) > HR_PERIOD_TOLERANCE:
        return None
    deep, light, rem = row.get("deep"), row.get("core"), row.get("rem")
    if deep is None or light is None or rem is None or not deep + light + rem:
        return None
    parts = {"deep": deep, "light": light, "rem": rem, "awake": row.get("awake") or 0}
    if abs(sum(parts.values()) - row["total"]) > HR_PERIOD_TOLERANCE:
        return None
    return parts


def daily_sleep_readable(text: str | None, daily: dict, activity: dict) -> bool:
    """Only understood daily data can replace the known sleep phases.

    A renamed summary or unreadable stage field is not an explicit absence.
    Ordinary activity-only days and explicit empty responses remain valid.
    """
    empty = (r"No (?:(?:daily health|sleep|sleep stage) )?(?:data|records|stages)(?: available)?"
             r"(?: for (?:this|the|selected) period)?[.!]?")
    blocks = list(_day_blocks(text or "", r"^\s*---\s*(\d{4})(\d{2})(\d{2})\s*---\s*$"))
    if not blocks:
        body = re.sub(r"(?m)^Daily Health Data[^\n]*\n?|^=+\n?|^Note: sleep entries are dated by their wake-up day\.\n?",
                      "", text or "").strip()
        return bool(re.fullmatch(empty, body, re.I))
    for day, block in blocks:
        summary = block.split("Sleep Summary:", 1)
        if (re.fullmatch(empty, block.strip(), re.I)
                or len(summary) == 2 and re.fullmatch(empty, summary[1].strip(), re.I)):
            continue
        if re.search(r"\bsleep\b", block, re.I):
            if day not in daily or not {"total", "deep", "core", "rem"} <= daily[day].keys():
                return False
        elif day not in activity:
            return False
    return True


async def preserve_unread_stages(db: AsyncSession, user_id: int, rows: list[Daily],
                                 read: tuple[date, date] | None) -> None:
    """Retain old COROS phase details only for the exact same unread episode."""
    pending = {r.day: r for r in rows if r.metric == "sleep" and not (r.details or {}).get("stages")
               and not (read and read[0] <= r.day <= read[1])}
    if not pending:
        return
    existing = (await db.execute(select(HealthMetric).where(
        HealthMetric.user_id == user_id, HealthMetric.source == SOURCE, HealthMetric.metric == "sleep",
        HealthMetric.date.in_(sorted(pending))))).scalars()
    for old in existing:
        row, before = pending[old.date], old.details or {}
        after = row.details or {}
        if (abs(old.value - row.value) > 1e-6 or any(before.get(k) is None or before.get(k) != after.get(k)
                                                    for k in ("main_start", "main_end", "period"))):
            continue
        # Do not carry timestamps, windows, totals or another source's data.
        if before.get("stages"):
            after["stages"] = dict(before["stages"])
        if before.get(STAGES_READ):
            after[STAGES_READ] = True  # this unchanged episode was read earlier, not during this failed attempt
        row.details = after


def fold_overview(overview: dict[date, dict], naps: dict[date, dict]) -> dict[date, dict]:
    """The main nights with the « naps » that are their start or end folded
    into their window (health.fold_naps, H: one overlapping the main window or
    ending ≤ 30 min before it, listed under that day or the day before), the
    window the nightly HRV is read inside (hrv_dailies: the night's first hour
    is the night's). Nothing else reads it: the sleep and nap rows are stored
    as COROS gives them and folded when read (nights.build_nights), so a later
    sync that reads a night without the day before its nap is listed under
    never rewrites it shorter, nor loses the nap."""
    parts = {d: nap_shares(v.get("asleep") or 0, v.get("windows")) for d, v in naps.items()}
    nights = dict(overview)
    for d in sorted(overview):
        ov = overview[d]
        days = (d - timedelta(days=1), d)
        cands = [p for x in days for p in parts.get(x, [])]
        if not cands:
            continue
        start, end, _, joined, _ = fold_naps(ov["start"], ov["end"], 0, cands)
        if joined:
            nights[d] = {**ov, "start": start, "end": end}
            for x in days:
                parts[x] = [p for p in parts.get(x, []) if p not in joined]
    return nights


def sleep_dailies(overview: dict[date, dict], tz: dict[date, int] | None = None, daily: dict[date, dict] | None = None,
                  read: tuple[date, date] | None = None) -> list[Daily]:
    """One `sleep` value per main night, as COROS gives it: minutes asleep in
    the main episode, its window (local ISO), period and timezone, and its
    stage minutes (night_stages) from `daily` (parse_daily_sleep). COROS gives
    no stage timeline, so no stage intervals are written (timeline False).
    `read`: the days queryDailyHealthData answered for: their nights are
    marked STAGES_READ (their stages were looked for, found or not). Every
    night is marked NAPS_FOLDED (its naps over it kept: folded when read)."""
    out = []
    for d, ov in overview.items():
        period = _main_period(ov)
        asleep = ov.get("asleep")
        if asleep is None:  # older records: « Main Sleep » is the window, awake inside it
            asleep = period - (ov.get("awake") or 0)
        if not _ok(asleep, 1, 16 * 60):
            continue
        det = {"main_start": iso_min(ov["start"]), "main_end": iso_min(ov["end"]), "period": period,
               "bedtime": ov["start"].strftime("%H:%M"), "wake": ov["end"].strftime("%H:%M"), "timeline": False}
        if (quarters := (tz or {}).get(d)) is not None:
            det["tz"] = quarters * 15
        if _ok(ov.get("daily"), 1, 24 * 60):
            det["daily"] = ov["daily"]
        stages = night_stages((daily or {}).get(d), ov)
        if stages:
            det["stages"] = stages
        if read and read[0] <= d <= read[1]:
            det[STAGES_READ] = True
        det[NAPS_FOLDED] = True
        out.append(Daily("sleep", d, asleep, det))
    return out


def hrv_dailies(points: list[tuple[int, int, float]], overview: dict[date, dict],
                days: set[date] | None = None) -> list[Daily]:
    """PaceForge's nightly HRV for each main night whose two local days (the
    evening's and the morning's) were both read (`days`: querySleepHrv's, and
    querySleepOverview's for the « nap » folded into the window,
    fold_overview): a night computed from half its readings, or over half its
    window, would overwrite a whole one."""
    out = []
    for d, ov in overview.items():
        if days is not None and not {d, d - timedelta(days=1)} <= days:
            continue
        v = night_hrv(points, ov["start"], ov["end"])
        if v:
            out.append(Daily("hrv", d, v["value"], {"n": v["n"], "tz": v["tz"] * 15, "method": HRV_METHOD}))
    return out


def hr_night_dailies(daily: dict[date, dict], overview: dict[date, dict], naps: dict[date, dict]) -> list[Daily]:
    """COROS's nightly heart rate: the « Sleep HR » line of the sleep summary,
    kept only when that summary is the main sleep's (a main window exists and
    its total is the main period within 15 min (H): the nap-only day and the
    malformed 2026-07-17 record go). A day with a nap is marked: whether COROS
    leaves the nap out of that line could not be checked (no HR curve)."""
    out = []
    for d, row in daily.items():
        hr, ov = row.get("hr"), overview.get(d)
        if not hr or not ov or abs(row["total"] - _main_period(ov)) > HR_PERIOD_TOLERANCE:
            continue
        if not (_ok(hr["avg"], 25, 120) and hr["min"] <= hr["avg"] <= hr["max"]):
            continue
        out.append(Daily("hr_night", d, hr["avg"], {"min": hr["min"], "max": hr["max"],
                                                     "method": "coros_sleep_summary", "nap_day": d in naps}))
    return out


def nap_dailies(naps: dict[date, dict], overview: dict[date, dict] | None = None) -> list[Daily]:
    """One `nap` value per day with naps (Garmin's are built the same way), the
    guards of health.nap_guard applied (one over the main window kept: folded
    into the night when read)."""
    out = []
    for d, v in naps.items():
        ov = (overview or {}).get(d)
        row = nap_daily(d, v.get("asleep"), v.get("period"), v.get("windows"),
                        (ov["start"], ov["end"]) if ov else None, legacy=bool(v.get("legacy")))
        if row:
            out.append(row)
    return out


def build_daily(data: dict, today: date) -> list[Daily]:
    """The per-day values, implausible ones left out (an odd wording must not
    write a 50 000 bpm day). No brand value: recovery, load, stress, sleep score,
    HRV range, fitness and the daytime resting HR are not read."""
    out: list[Daily] = []
    overview = data.get("overview") or {}
    for d, v in (data.get("hr_day") or {}).items():
        if _ok(v["avg"], 25, 230):
            out.append(Daily("hr_day", d, v["avg"], {"min": v["min"], "max": v["max"]}))
    for d, v in (data.get("activity") or {}).items():
        # 0 steps and 0 kcal: the watch wasn't worn that day
        if _ok(v.get("steps"), 1, 200_000) or _ok(v.get("kcal"), 1, 20_000):
            out.append(Daily("steps", d, v.get("steps") or 0,
                             {"kcal": v.get("kcal"), "exercise": v.get("exercise")}))
    # the nights and naps as COROS gives them (the « naps » that are a night's start folded into it when read, H);
    # the HRV read inside the night's window with that start (fold_overview)
    naps = data.get("naps") or {}
    hrv = hrv_dailies(data.get("hrv_points") or [], fold_overview(overview, naps), hrv_read(data))
    tz = {r.day: (r.details or {})["tz"] // 15 for r in hrv}
    out += sleep_dailies(overview, tz, data.get("daily") or {}, data.get("daily_read"))
    out += hrv
    out += hr_night_dailies(data.get("daily") or {}, overview, naps)
    out += nap_dailies(naps, overview)
    return out


def hrv_read(data: dict) -> set[date] | None:
    """The days a nightly HRV may be computed for (hrv_dailies): querySleepHrv's
    answered days, and querySleepOverview's read whole when known (the « nap »
    of the day before that is a night's start: fold_overview). None: no gate."""
    days, whole = data.get("hrv_days"), data.get("overview_days")
    if whole is None:
        return days
    return set(whole) if days is None else set(days) & set(whole)


def covered_days(data: dict) -> dict[str, set[date]]:
    """The days this sync's parsers read for each nightly value (store_daily
    deletes the COROS rows of them it no longer yields), never the days it
    asked for: an answer worded anew must delete nothing (owner's data is
    history).
    - sleep, nap: overview_read's days of the answers read whole (`read`);
    - hr_night: those of them whose « Sleep Summary » was read (`daily`: a
      rejected summary still deletes a stale nightly HR; a day without one,
      or an answer not understood, deletes nothing);
    - hrv: the main nights of them whose HRV hrv_dailies may compute
      (hrv_read: both local days answered and parsed) and whose window holds
      at least one parsed reading: under 12 there, the stale value goes; a
      night without any reading (an answer worded anew, COROS's empty but
      ordinary answers) deletes nothing."""
    read = data.get("read") or {}
    sleep, nap = set(read.get("sleep") or ()), set(read.get("nap") or ())
    out = {"sleep": sleep, "nap": nap, "hr_night": {d for d in sleep if d in (data.get("daily") or {})}}
    gate, points = hrv_read(data), data.get("hrv_points") or []
    times = sorted(local_time(ts, tz) for ts, tz, _ in points)
    windows = fold_overview(data.get("overview") or {}, data.get("naps") or {})
    out["hrv"] = {d for d, ov in windows.items()
                  if d in sleep and (gate is None or {d - timedelta(days=1), d} <= gate)
                  and bisect_right(times, ov["end"]) > bisect_left(times, ov["start"])}
    return out
