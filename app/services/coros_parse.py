"""COROS's answers read: its MCP tools answer in prose, read here with regexes into plain values (pure functions,
no I/O; unknown text is skipped). The nights (HRV readings, sleep overview, naps, daily sleep, heart rate and
activity), the sessions (records, detail, laps) and the athlete's time zone. services.coros syncs with them; the
times are the athlete's local wall clock (naive), as COROS writes them."""
import json
import math
import re
import statistics
from datetime import UTC, date, datetime, timedelta
from typing import TypeGuard

RECORD_FORMAT = 2  # raw_data["format"]: the session list read with its « Start Coordinates » (Santé v4.4)


_NUM = r"(\d+(?:[.,]\d+)?)"


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def _date(y, m, d) -> date | None:
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def _wall(g: list[int]) -> datetime:
    """A local wall-clock time from its read (year, month, day, hour, minute)."""
    y, mo, d, h, mi = g
    return datetime(y, mo, d, h, mi)


def parse_duration(text: str | None) -> int | None:
    """'9h 48min' → 588, '14 min' → 14, '1h 0min' → 60."""
    m = re.match(r"\s*(?:(\d+)\s*h)?\s*(?:(\d+)\s*min)?", text or "")
    if not m or (m.group(1) is None and m.group(2) is None):
        return None
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def parse_hrv_points(text: str) -> list[tuple[int, int, float]]:
    """querySleepHrv's raw time series: one (UTC timestamp, timezone in quarter
    hours, RMSSD ms) per reading, all days together (the series is grouped by
    the athlete's local calendar day, not by night: a night spans two groups).
    The official « HRV Avg », its normal range and verdict are not read."""
    parts = re.split(r"^.*Time Series.*$", text or "", maxsplit=1, flags=re.M)
    if len(parts) < 2:
        return []
    out = {}
    for m in re.finditer(r"timestamp=(\d+),\s*timezone=(-?\d+),\s*hrv=" + _NUM + r"\s*ms", parts[1]):
        ts, tz, v = int(m.group(1)), int(m.group(2)), _num(m.group(3))
        if abs(tz) <= 14 * 4 and 5 <= v <= 300:
            out[ts] = (ts, tz, v)
    return [out[k] for k in sorted(out)]


def hrv_days(text: str) -> set[date]:
    """The local days querySleepHrv answered for (with or without readings)."""
    parts = re.split(r"^.*Time Series.*$", text or "", maxsplit=1, flags=re.M)
    if len(parts) < 2:
        return set()
    return {d for d in (_date(*m.groups()) for m in re.finditer(r"^\s*(\d{4})-(\d{2})-(\d{2}):", parts[1], re.M))
            if d}


def hrv_answer_read(text: str) -> bool:
    """An understood series (possibly empty), not merely an HTTP success.

    COROS can publish the assessment before the raw readings, or explicitly
    report no readings. Neither is a sync failure. Unknown prose or renamed
    raw data must not mark a whole requested range as successfully parsed.
    """
    parts = re.split(r"^.*Time Series.*$", text or "", maxsplit=1, flags=re.M)
    empty = r"No (?:HRV )?(?:readings|data)(?: available)?(?: for (?:this|the|selected) period)?\.?"
    # A real COROS answer (2026-09-28) explicitly omits raw readings on a
    # day without an official value. It is an understood empty day, not an
    # unreadable range: rejecting it also discards other nights in the chunk.
    omitted = (r"\d{4}-\d{2}-\d{2}:\s*no official sleep HRV value for this day;\s*"
               r"raw HRV points omitted\.?")
    if len(parts) == 2:
        for line in parts[1].splitlines():
            line = line.strip()
            if (not line or re.fullmatch(r"[=─-]+", line)
                    or re.fullmatch(r"\d{4}-\d{2}-\d{2}:", line)
                    or re.fullmatch(omitted, line, re.I)
                    or re.fullmatch(r"(?:\d{4}-\d{2}-\d{2}:\s*)?" + empty, line, re.I)):
                continue
            if not re.match(r"timestamp=\d+,\s*timezone=-?\d+,\s*hrv=" + _NUM + r"\s*ms\b", line):
                return False
        return True
    if re.search(r"\btimestamp\s*=", text or ""):
        return False
    # A week the watch was not worn (2026-10-17: « No data » under its assessment, then « No sleep HRV time series
    # data found in the last 7 days. »): an explicit empty answer, never an unreadable one kept owed every day.
    return bool(re.search(r"\bHRV Avg:\s*" + _NUM + r"\s*ms\b", text or "")
                or re.search(r"\bNo (?:HRV )?(?:readings|data)(?: available)? for (?:this|the|selected) period\b",
                             text or "", re.I)
                or re.search(r"^\s*No sleep HRV time series data found in the last \d+ days?\.?\s*$", text or "",
                             re.I | re.M))


def local_time(ts: int, tz: int) -> datetime:
    """A reading's local wall clock: UTC + timezone × 15 min (checked on France,
    UTC+3 and UTC+9 nights and across the 2025 autumn clock change)."""
    return datetime.fromtimestamp(ts, tz=UTC).replace(tzinfo=None) + timedelta(minutes=15 * tz)


HRV_MIN_POINTS = 12  # (H) readings inside the main window for a nightly value


def night_hrv(points: list[tuple[int, int, float]], start: datetime, end: datetime) -> dict | None:
    """PaceForge's nightly HRV: exp(mean ln RMSSD) of the readings inside the
    main window [start, end] (naps and daytime readings out), with how many
    readings and their timezone (quarter hours). None under 12 readings (H)."""
    inside = [(tz, v) for ts, tz, v in points if start <= local_time(ts, tz) <= end]
    if len(inside) < HRV_MIN_POINTS:
        return None
    value = math.exp(statistics.fmean(math.log(v) for _, v in inside))
    return {"value": round(value, 1), "n": len(inside), "tz": inside[-1][0]}


def _field_minutes(block: str, label: str) -> int | None:
    m = re.search(label + r":\s*([^\n]+)", block)
    return parse_duration(m.group(1)) if m else None


def parse_sleep_overview(text: str) -> dict[date, dict]:
    """querySleepOverview, per wake-up day with a main sleep: its window, asleep
    and period minutes, awake time, and COROS's « Daily Sleep (incl. naps) »
    (a cross-check of PaceForge's own 24-h total). Older records have no
    « (asleep) » or « Period » line: their « Main Sleep » is the window's
    length. The sleep score and the stage ratios (daily scope: naps mixed in)
    are not read."""
    out = {}
    heads = list(re.finditer(r"^\s*(\d{4})-(\d{2})-(\d{2})\s*$", text or "", re.M))
    for i, h in enumerate(heads):
        day = _date(*h.groups())
        block = text[h.end(): heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        w = re.search(r"Main Sleep Window:\s*(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2}):(\d{2})\s*-\s*"
                      r"(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2}):(\d{2})", block)
        if not day or not w:
            continue
        try:
            g = [int(x) for x in w.groups()]
            start, end = _wall(g[:5]), _wall(g[5:])
        except ValueError:
            continue
        if not timedelta(0) < end - start <= timedelta(hours=16):
            continue

        out[day] = {
            "start": start, "end": end,
            "asleep": _field_minutes(block, r"Main Sleep \(asleep\)"),
            "period": _field_minutes(block, r"Main Sleep Period \(incl\. awake\)"),
            "awake": _field_minutes(block, r"Awake Time"),
            "daily": _field_minutes(block, r"Daily Sleep"),
        }
    return out


_RANGE = r"(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2}):(\d{2})\s*-\s*(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2}):(\d{2})"


def parse_naps(text: str) -> dict[date, dict]:
    """querySleepOverview: each wake-up day's naps {asleep, period (min),
    windows [(start, end)] local, legacy}, the main night apart (days without a
    nap left out). « (includes legacy reported durations) » sets legacy; the
    guards (health.nap_guard) come when the value is built."""
    out = {}
    heads = list(re.finditer(r"^\s*(\d{4})-(\d{2})-(\d{2})\s*$", text or "", re.M))
    for i, h in enumerate(heads):
        day = _date(*h.groups())
        block = text[h.end(): heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        asleep = _field_minutes(block, r"Naps Total(?: \(asleep\))?")
        if not day or not asleep:
            continue
        windows = []
        for line in re.findall(r"^\s*Nap Windows?:\s*(.+)$", block, re.M):
            for g in re.finditer(_RANGE, line):
                try:
                    n = [int(x) for x in g.groups()]
                    a, b = _wall(n[:5]), _wall(n[5:])
                except ValueError:
                    continue
                windows.append((a, b))
        legacy = bool(re.search(r"Naps Total[^\n]*legacy", block, re.I))
        out[day] = {"asleep": asleep, "period": _field_minutes(block, r"Naps Period(?: \(incl\. awake\))?"),
                    "windows": windows, "legacy": legacy}
    return out


def overview_read(text: str, overview: dict[date, dict], naps: dict[date, dict]) -> dict[str, set[date]]:
    """querySleepOverview: the wake-up days whose sleep and naps its parsers
    actually read (`overview`: parse_sleep_overview, `naps`: parse_naps, of
    that same text), what a stale row is judged against (covered_days):
    - sleep: the days with a main window read, and the nap-only days (naps
      read, no « Main Sleep » word in the block);
    - nap: the days with naps read, and the days with a main window read and
      « Naps Total: 0 min ».
    Never a « not available yet » day, nor one whose wording was not
    understood (a window the parser skipped is no day read)."""
    out: dict[str, set[date]] = {"sleep": set(overview), "nap": set(naps)}
    for day, block in _day_blocks(text, r"^\s*(\d{4})-(\d{2})-(\d{2})\s*$"):
        if day in naps and "Main Sleep" not in block:
            out["sleep"].add(day)
        if day in overview and _field_minutes(block, r"Naps Total(?: \(asleep\))?") == 0:
            out["nap"].add(day)
    return out


def parse_daily_sleep(text: str) -> dict[date, dict]:
    """queryDailyHealthData: each wake-up day's « Sleep Summary » {total,
    deep, core, rem, awake (min), hr: {avg, min, max} | None}. The block
    describes the episode COROS selected: the main sleep when there is one (its
    total is the main period, naps out), else the lone nap (2026-09-25)."""
    out = {}
    for day, block in _day_blocks(text, r"^\s*---\s*(\d{4})(\d{2})(\d{2})\s*---\s*$"):
        if "Sleep Summary" not in block:
            continue
        block = block[block.index("Sleep Summary"):]
        row: dict = {}
        for kind, label in (("total", "Total"), ("deep", "Deep"), ("core", "Light"), ("rem", "REM"),
                            ("awake", "Awake")):
            m = re.search(r"\b" + label + r":\s*([^|\n]+)", block)
            v = parse_duration(m.group(1)) if m else None
            if v is not None:
                row[kind] = v
        m = re.search(r"Sleep HR:\s*Avg\s*(\d+)\s*bpm\s*\|\s*Min\s*(\d+)\s*bpm\s*\|\s*Max\s*(\d+)\s*bpm", block)
        row["hr"] = {"avg": float(m.group(1)), "min": float(m.group(2)), "max": float(m.group(3))} if m else None
        if row.get("total") is not None:
            out[day] = row
    return out


# COROS sport codes → Strava's sport types (what the rest of PaceForge reads)
SPORTS = {100: "Run", 101: "Run", 102: "TrailRun", 103: "Run", 104: "Hike", 105: "Hike", 106: "RockClimbing",
          200: "Ride", 201: "VirtualRide", 202: "EBikeRide", 203: "GravelRide", 204: "MountainBikeRide",
          205: "EMountainBikeRide", 299: "Ride", 300: "Swim", 301: "Swim", 400: "Workout", 401: "Workout",
          402: "WeightTraining", 500: "AlpineSki", 501: "Snowboard", 502: "NordicSki", 503: "BackcountrySki",
          700: "Rowing", 701: "Rowing", 702: "Kayaking", 704: "Kayaking", 705: "Windsurf", 800: "RockClimbing",
          801: "RockClimbing", 802: "RockClimbing", 900: "Walk", 902: "StairStepper", 903: "Elliptical",
          904: "Yoga", 905: "Pilates", 1000: "Badminton", 1001: "TableTennis", 1003: "Soccer", 1004: "Pickleball",
          1005: "Tennis", 1006: "Padel"}
INDOOR = {101, 201, 400, 701}
MULTISPORT = {10000, 10001, 10002, 10003}  # one COROS record; Strava has one row per leg


def _clock_s(text: str | None) -> int | None:
    """'16:53:27' → 60807, '30:06' → 1806."""
    parts = (text or "").strip().split(":")
    if not 2 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
        return None
    out = 0
    for p in parts:
        out = out * 60 + int(p)
    return out


_COORD = r"(-?\d{1,3}(?:\.\d+)?)"


def _latlng(m) -> list[float] | None:
    """« Start Coordinates: 33.245998, 126.510002 » → [lat, lon]; None when absent, out of range or 0, 0."""
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(2))
    return [lat, lon] if -90 <= lat <= 90 and -180 <= lon <= 180 and (lat, lon) != (0, 0) else None


def parse_sport_records(text: str) -> list[dict]:
    """querySportRecords: one dict per session {label, code, name, day, start,
    end (UTC timestamps), duration (s), km, hr, kcal, start_latlng (« Start
    Coordinates », outdoor GPS sessions only: Strava's key, R2 and R4)}."""
    out = []
    heads = list(re.finditer(r"^\s*\d+\.\s+(.+?)\s+—\s+(\d{4})-(\d{2})-(\d{2})\s*$", text or "", re.M))
    for i, h in enumerate(heads):
        block = text[h.end(): heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        label = re.search(r"LabelId:\s*(\d+)", block)
        code = re.search(r"SportType:\s*(\d+)", block)
        start = re.search(r"startTimestamp=(\d+)", block)
        if not (label and code and start):
            continue
        end = re.search(r"endTimestamp=(\d+)", block)
        name = re.search(r"^\s*Location:\s*(.+?)\s*$", block, re.M)
        dur = re.search(r"Duration:\s*([\d:]+)", block)
        dist = re.search(r"Distance:\s*" + _NUM + r"\s*(km|m)\b", block)  # under 1 km COROS writes metres
        hr = re.search(r"Avg HR:\s*" + _NUM + r"\s*bpm", block)
        kcal = re.search(r"Calories:\s*([\d,  ]+)\s*kcal", block)
        coords = re.search(r"Start Coordinates:\s*" + _COORD + r"\s*,\s*" + _COORD, block)
        out.append({
            "label": int(label.group(1)), "code": int(code.group(1)), "type": h.group(1).strip(),
            "name": name.group(1) if name else None, "day": "-".join(h.groups()[1:]),
            "start": int(start.group(1)), "end": int(end.group(1)) if end else None,
            "duration": _clock_s(dur.group(1)) if dur else None,
            "km": (_num(dist.group(1)) / (1000 if dist.group(2) == "m" else 1)) if dist else None,
            "hr": _num(hr.group(1)) if hr else None,
            "kcal": _int(kcal.group(1)) if kcal else None,
            "start_latlng": _latlng(coords),
        })
    return out


def _sport_records_count(text: str | None) -> int | None:
    count = re.search(r"^\s*Sport Records\s+[—–-]\s+[^\n]*\((\d+) records?\)\s*$", text or "", re.M)
    return int(count.group(1)) if count else None


def sport_records_readable(text: str | None, records: list[dict]) -> bool:
    """Only an explicit, fully parsed record count proves a window was read.

    In particular an unknown answer and a recognised zero-record answer are
    different. Keep valid rows from a partially understood answer, but retry it.
    """
    # COROS's answer for a window without any activity (2026-10-17), else the day stayed owed at every sync
    if not records and re.fullmatch(r"No sport records found from \d{4}-\d{2}-\d{2} to \d{4}-\d{2}-\d{2}\.?",
                                    (text or "").strip()):
        return True
    if _sport_records_count(text) != len(records):
        return False
    numbered = re.findall(r"^\s*\d+\.\s+", text or "", re.M)
    return (len(numbered) == len(records)
            and len({r["label"] for r in records}) == len(records)
            and all(session_fields(r, None) is not None for r in records))


def parse_activity_detail(text: str) -> dict:
    """queryActivitySummary (getActivityDetail until December 2026, the same text): what the session list lacks (D+,
    total and moving time, cadence, power)."""
    out: dict[str, float] = {}
    m = re.search(r"Elevation Gain(?:\s*/\s*Loss)?:\s*" + _NUM + r"\s*m", text or "")
    if m:
        out["dplus"] = _num(m.group(1))
    for key, label in (("total", "Total Time"), ("moving", "Workout Time")):
        m = re.search(label + r":\s*([\d:]+)", text or "")
        if m and (secs := _clock_s(m.group(1))):
            out[key] = secs
    m = re.search(r"^\s*Distance:\s*" + _NUM + r"\s*(km|m)\b", text or "", re.M)
    if m:
        out["km"] = _num(m.group(1)) / (1000 if m.group(2) == "m" else 1)
    m = re.search(r"Moving Average Pace:\s*(\d+):(\d{2})\s*/km", text or "")
    if m and out.get("km"):  # stops left out, as Strava's and Garmin's moving time
        out["moving_pace"] = int(m.group(1)) * 60 + int(m.group(2))
    for key, label in (("hr_max", "Max(?:imum)? Heart Rate"), ("cadence", "Average Cadence"),
                       ("watts", "Average Power")):
        v = _field(text or "", label)
        if v is not None:
            out[key] = v
    return out


RACES = {"5km": "5 km", "10km": "10 km", "half_marathon": "Half Marathon", "marathon": "Marathon"}


def parse_fitness(text: str) -> dict:
    """queryEvoLab's overview (live 2026-12-23): COROS's own estimate of the threshold pace (s/km) and heart rate, and of
    the race times (s), {"threshold_pace", "threshold_hr", "races"} with what it has. Its VO2max is not kept."""
    out: dict = {}
    m = re.search(r"^\s*Threshold Pace:\s*(\d+):(\d{2})\s*/km", text or "", re.M)
    if m and 125 <= (pace := int(m.group(1)) * 60 + int(m.group(2))) <= 720:  # choix pratique: a runner's
        out["threshold_pace"] = pace
    hr = _field(text or "", "Threshold HR")
    if hr is not None and 80 <= hr <= 220:
        out["threshold_hr"] = round(hr)
    races = {}
    for key, name in RACES.items():
        m = re.search(r"^\s*" + name + r" Prediction:\s*([\d:]+)", text or "", re.M)
        if m and (secs := _clock_s(m.group(1))):
            races[key] = secs
    if races:
        out["races"] = races
    return out


HR_PLAUSIBLE = (40, 250)  # bpm: a lap value outside is a wrist or sensor glitch


def _lap_hr(rows) -> list[float]:
    out = []
    for lap in rows if isinstance(rows, list) else []:
        v = lap.get("maxHr") if isinstance(lap, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool) and HR_PLAUSIBLE[0] <= v <= HR_PLAUSIBLE[1]:
            out.append(float(v))
    return out


def _block_max_hr(block: dict) -> float | None:
    """One record's (or one leg's) max HR: its whole-activity row (lap group type −1), else its highest lap."""
    groups = [g for g in block.get("lapGroups") or [] if isinstance(g, dict)]
    whole = [v for g in groups if g.get("type") == -1 for v in _lap_hr(g.get("laps"))]
    every = [v for g in groups for v in _lap_hr(g.get("laps"))]
    return max(whole or every, default=None)


def _number(v) -> TypeGuard[int | float]:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _strava_lap(lap) -> dict | None:
    """One COROS lap in Strava's shape — moving_time (s), average_heartrate, and its max_heartrate and distance (m:
    COROS counts centimetres) when it has them — or None without a time or a plausible average HR."""
    if not isinstance(lap, dict):
        return None
    t, hr, peak, cm = lap.get("time"), lap.get("avgHr"), lap.get("maxHr"), lap.get("distance")
    if not _number(t) or not _number(hr) or not (round(t) > 0 and HR_PLAUSIBLE[0] <= hr <= HR_PLAUSIBLE[1]):
        return None
    out: dict[str, float] = {"moving_time": round(t), "average_heartrate": float(hr)}
    if _number(peak) and HR_PLAUSIBLE[0] <= peak <= HR_PLAUSIBLE[1]:
        out["max_heartrate"] = float(peak)
    if _number(cm) and cm > 0:
        out["distance"] = cm / 100
    return out


TOTAL_TOL = 0.02  # choix pratique: a total and its laps differ by the seconds of a pause


def without_total(laps: list[dict], whole: float | None = None) -> list[dict]:
    """Laps without the one that covers all the others: COROS lists a run's whole time among its laps (a « lap » pressed
    at the end of a 10 km: live 2026-12-23), which counted every minute twice. Three laps at least: two equal halves
    are laps. `whole`: the session's distance (m) when it is known: every lap as long as it goes (COROS can list two
    totals, or one counting the pauses: live 2026-09-26, 2026-10-02) while the others together run it too."""
    if whole:
        rest = [x for x in laps if (x.get("distance") or 0) < (1 - TOTAL_TOL) * whole]
        if 2 <= len(rest) < len(laps) and sum(x.get("distance") or 0 for x in rest) >= .9 * whole:
            return rest

    def covers(lap: dict) -> bool:
        for key in ("moving_time", "distance"):
            rest = sum(x.get(key) or 0 for x in laps) - (lap.get(key) or 0)
            if not rest or abs((lap.get(key) or 0) - rest) > TOTAL_TOL * rest:
                return False
        return True

    return laps if len(laps) < 3 else [x for x in laps if not covers(x)]


def _block_laps(block: dict) -> list[dict]:
    """One record's (or one leg's) laps in Strava's shape: its first lap group other than the whole-activity row
    whose laps carry a time and an average HR (COROS's auto laps), else that whole-activity row (type −1)."""
    groups = [g for g in block.get("lapGroups") or [] if isinstance(g, dict)]
    whole = max((x.get("distance") or 0 for g in groups if g.get("type") == -1 and isinstance(g.get("laps"), list)
                 for x in map(_strava_lap, g["laps"]) if x), default=None)
    for g in sorted(groups, key=lambda g: g.get("type") == -1):  # the whole-activity row last
        rows = g.get("laps")
        laps = without_total([x for x in map(_strava_lap, rows if isinstance(rows, list) else []) if x], whole)
        if laps:
            return laps
    return []


def parse_laps(text: str) -> dict:
    """queryActivityLapData: the session's highest heart rate and its laps, {"hr_max": bpm, "laps": [...]} with
    what it has, or {} (Live 2026-10-08: a JSON object, its `lapGroups` hold the auto laps — each one's `time`,
    `avgHr` — and a whole-activity row of type −1 with `maxHr`; a yoga or pilates session has one plain lap, a
    multisport record one block per leg in `sportDataDetails`: its laps are its legs'). The laps in Strava's shape
    (_strava_lap), what nights.hr_segments reads: Santé's Entraînement dial and « sortie intense le soir » see a
    COROS-only session's laps as a Strava one's (no other call: the max HR's answer). Not JSON: any « maxHr » or
    « Max HR » figure the text carries, no laps."""
    try:
        data = json.loads(text or "")
    except ValueError:
        data = None
    laps = []
    if isinstance(data, dict):
        legs = [c for c in data.get("sportDataDetails") or [] if isinstance(c, dict)]
        peak = max((v for b in [data] + legs if (v := _block_max_hr(b)) is not None), default=None)
        laps = [x for b in legs or [data] for x in _block_laps(b)]
    else:
        found = [_num(m) for m in re.findall(r"max\s*_?\s*(?:hr|heart\s*rate)\"?\s*[:=]\s*" + _NUM, text or "", re.I)]
        peak = max((v for v in found if HR_PLAUSIBLE[0] <= v <= HR_PLAUSIBLE[1]), default=None)
    out: dict[str, float | list[dict]] = {"hr_max": peak} if peak is not None else {}
    if laps:
        out["laps"] = laps
    return out


def session_offset(start_ts: int, day: str | None, hint: float | None) -> float | None:
    """A session's UTC offset (s): the quarter hour nearest the athlete's
    current offset (else UTC) that puts its start on COROS's own local date —
    right for a session recorded in another time zone; the hint without that date."""
    try:
        d = date.fromisoformat(str(day))
        start = datetime.fromtimestamp(int(start_ts), tz=UTC).replace(tzinfo=None)
    except (TypeError, ValueError, OverflowError, OSError):
        return hint
    base = hint if hint is not None else 0.0
    fits = [q * 900 for q in range(-48, 57) if (start + timedelta(seconds=q * 900)).date() == d]
    return float(min(fits, key=lambda off: abs(off - base))) if fits else hint


def session_fields(rec: dict, utc_offset: float | None) -> dict | None:
    """The Activity columns of one COROS session, in Strava's units (m, s, m/s, run cadence per leg)."""
    try:
        start = datetime.fromtimestamp(int(rec["start"]), tz=UTC)
        label = int(rec["label"])
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None
    span = (rec["end"] - rec["start"]) if rec.get("end") and rec["end"] > rec["start"] else None
    moving = rec.get("duration") or span or 0
    if moving <= 0:
        return None
    meters = (rec.get("km") or 0) * 1000
    raw = {**rec, "source": "coros", "format": RECORD_FORMAT}
    offset = session_offset(rec["start"], rec.get("day"), utc_offset)
    if offset is not None:
        raw["utc_offset"] = offset  # the key Strava uses: the session's local day
    if rec.get("code") in INDOOR:
        raw["trainer"] = True
    if rec.get("code") in MULTISPORT:
        raw["multisport"] = True
    return {
        "coros_activity_id": label,
        "sport_type": SPORTS.get(rec["code"], "Workout") if rec.get("code") is not None else "Workout",
        "name": (rec.get("name") or rec.get("type") or "Activité COROS")[:255],
        "start_date": start,
        "distance": meters,
        "moving_time": int(moving),
        "elapsed_time": int(max(span or 0, moving)),
        "total_elevation_gain": 0.0,  # in the detail, read afterwards
        "average_speed": meters / moving if meters else None,
        "average_heartrate": rec.get("hr"),
        "calories": rec.get("kcal"),
        "raw_data": raw,
    }


def parse_tz_offset(text: str) -> float | None:
    """querySleepHrv's time series: the athlete's UTC offset (s) from its last
    `timezone=` (quarter hours)."""
    found = re.findall(r"timezone=(-?\d+)", text or "")
    if not found:
        return None
    q = int(found[-1])
    return q * 900.0 if abs(q) <= 14 * 4 else None


def _int(s: str) -> int:
    """'18,055' → 18055 (thousands separators: comma, space, narrow space)."""
    return int(re.sub(r"[,\s  ]", "", s))


def _day_blocks(text: str, head: str):
    """(day, block) for each block of `text` headed by a line matching `head`
    (three groups: year, month, day)."""
    heads = list(re.finditer(head, text or "", re.M))
    for i, h in enumerate(heads):
        day = _date(*h.groups()[:3])
        if day:
            yield day, text[h.end(): heads[i + 1].start() if i + 1 < len(heads) else len(text)]


def _field(block: str, label: str) -> float | None:
    m = re.search(r"\b" + label + r":\s*" + _NUM, block, re.I)
    return _num(m.group(1)) if m else None


def parse_daily_hr(text: str) -> dict[date, dict]:
    """queryDailyHealthData, per day: the day's heart rate {avg, min, max} from its own line
    « Heart Rate: Avg 61 bpm | Min 34 bpm | Max 122 bpm » (never the night's « Sleep HR »). COROS removed
    queryAvgHeartRate on 17 Dec 2026; this line is where the same values are now."""
    out = {}
    for day, block in _day_blocks(text, r"^\s*---\s*(\d{4})(\d{2})(\d{2})\s*---\s*$"):
        m = re.search(r"^\s*Heart Rate:\s*Avg\s*(\d+)\s*bpm"
                      r"(?:\s*\|\s*Min\s*(\d+)\s*bpm)?(?:\s*\|\s*Max\s*(\d+)\s*bpm)?", block, re.M)
        if m:
            out[day] = {"avg": float(m.group(1)),
                        "min": int(m.group(2)) if m.group(2) else None,
                        "max": int(m.group(3)) if m.group(3) else None}
    return out


def parse_daily_activity(text: str) -> dict[date, dict]:
    """queryDailyHealthData, per day: steps, calories (kcal) and exercise
    minutes (the watch's stress score is not read)."""
    out = {}
    for day, block in _day_blocks(text, r"^\s*---\s*(\d{4})(\d{2})(\d{2})\s*---\s*$"):
        row: dict = {}
        m = re.search(r"Steps:\s*([\d,\s  ]*\d)", block)
        if m:
            row["steps"] = _int(m.group(1))
        m = re.search(r"Calories:\s*([\d,\s  ]*\d)\s*kcal", block)
        if m:
            row["kcal"] = _int(m.group(1))
        m = re.search(r"Exercise:\s*([^|\n]+)", block)
        if m and parse_duration(m.group(1)) is not None:
            row["exercise"] = parse_duration(m.group(1))
        if row:
            out[day] = row
    return out
