import logging
import math
import time
from datetime import date, datetime, timedelta

import httpx

logger = logging.getLogger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
CLIMATE_URL = "https://climate-api.open-meteo.com/v1/climate"
ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"


async def get_weather_forecast(lat: float, lon: float, date: str, points: list | None = None) -> dict | None:
    """Fetch weather for a race date. Uses forecast if <15 days, climate averages otherwise.

    ``points`` = [[lat, lon, km], ...] along the route (checkpoints, finish):
    the forecast is then fetched at EACH of them, two days long (a race
    crossing midnight reads the second day's hours), and the plan uses the
    point nearest to every section. Without points: the start only.
    """
    try:
        race_date = datetime.strptime(date, "%Y-%m-%d").date()
        days_away = (race_date - datetime.now().date()).days

        if days_away <= 15:
            result = await _fetch_forecast(lat, lon, date, points)
        else:
            result = await _fetch_climate(lat, lon, race_date)
        if result:
            # Lets the plan page refresh a forecast on its own once it is stale.
            result["fetched_at"] = int(time.time())
            if result.get("utc_offset_s") is None and not result.get("tz"):  # no forecast: the start's own zone
                result["tz"] = await start_zone_name(lat, lon)
        return result
    except Exception:
        logger.exception("Failed to get weather for %s", date)
        return None


# One upstream call per place, race day and points for a while: a plan page asks again at every visit and a
# forecast changes by the hour. Per worker, bounded (about 0.2 MB a 24-point forecast); expired entries go at
# every insert; a failure is never cached.
FORECAST_TTL_S = 30 * 60
FORECAST_CACHE_SIZE = 128
FORECAST_MAX_LOCS = 24  # the start and the first 23 distinct points: what one Open-Meteo call asks for
_FORECAST_CACHE: dict[tuple, tuple[float, dict]] = {}


def _forecast_locs(lat: float, lon: float, points: list | None) -> list[list[float]]:
    """[[lat, lon, km]] the forecast is fetched at: the start, then each point more than ~200 m from the ones
    kept, the first FORECAST_MAX_LOCS only."""
    locs = [[float(lat), float(lon), 0.0]]
    for pt in points or []:
        if len(locs) >= FORECAST_MAX_LOCS:
            break
        try:
            plat, plon, pkm = float(pt[0]), float(pt[1]), float(pt[2])
        except (TypeError, ValueError, IndexError):
            continue
        if all(abs(plat - l[0]) > 0.002 or abs(plon - l[1]) > 0.002 for l in locs):
            locs.append([plat, plon, pkm])
    return locs


def _forecast_key(lat: float, lon: float, date: str, points: list | None) -> tuple:
    """The day and the places actually fetched (never the whole points list a client sent)."""
    return str(date)[:10], tuple((round(a, 3), round(b, 3), round(k, 1)) for a, b, k in _forecast_locs(lat, lon, points))


async def cached_forecast(lat: float, lon: float, date: str, points: list | None = None) -> dict | None:
    """get_weather_forecast through the per-worker cache (the places fetched, the date; FORECAST_TTL_S)."""
    import copy

    key = _forecast_key(lat, lon, date, points)
    now = time.monotonic()
    hit = _FORECAST_CACHE.get(key)
    if hit and now - hit[0] < FORECAST_TTL_S:
        return copy.deepcopy(hit[1])
    locs = _forecast_locs(lat, lon, points)
    result = await get_weather_forecast(lat, lon, date, points=locs[1:])
    if result:
        for k in [k for k, (at, _) in _FORECAST_CACHE.items() if now - at >= FORECAST_TTL_S]:
            del _FORECAST_CACHE[k]
        if len(_FORECAST_CACHE) >= FORECAST_CACHE_SIZE:
            _FORECAST_CACHE.pop(min(_FORECAST_CACHE, key=lambda k: _FORECAST_CACHE[k][0]))
        _FORECAST_CACHE[key] = (now, copy.deepcopy(result))
    return result


HOURS = 48  # two days of hourly data: the race may cross midnight


def _hourly_arrays(data: dict, fallback: dict | None = None) -> dict | None:
    """Normalise one Open-Meteo location result to fixed-length hourly arrays."""
    hourly = data.get("hourly", {})
    temps = hourly.get("temperature_2m", [])
    if not temps:
        return None
    humidity = hourly.get("relative_humidity_2m", [])
    wind = hourly.get("wind_speed_10m", [])
    wind_dir = hourly.get("wind_direction_10m", [])
    codes = hourly.get("weathercode", [])
    n = min(HOURS, len(temps))
    fb = fallback or {}

    def fill(arr, default, cast=float):
        out = []
        for h in range(HOURS):
            v = arr[h] if h < len(arr) else None
            if v is None:
                v = default
            out.append(cast(v))
        return out

    avg_t = _avg_slice(temps, list(range(n)))
    avg_h = _avg_slice(humidity, list(range(n))) or fb.get("humidity", 60)
    avg_w = _avg_slice(wind, list(range(n)))
    return {
        "elevation": data.get("elevation"),
        "temps": [round(t, 1) for t in fill(temps, avg_t)],
        "humidity": [round(h, 0) for h in fill(humidity, avg_h)],
        "codes": fill(codes, 0, int),
        "wind": [round(w, 1) for w in fill(wind, avg_w)],
        "wind_dir": [round(d, 0) for d in fill(wind_dir, 0)],
    }


async def _fetch_forecast(lat: float, lon: float, date: str, points: list | None = None) -> dict | None:
    """Real forecast for dates within 15 days, at the start and at each point."""
    locs = _forecast_locs(lat, lon, points)
    end_date = (datetime.strptime(date, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(FORECAST_URL, params={
            "latitude": ",".join(f"{l[0]:.4f}" for l in locs), "longitude": ",".join(f"{l[1]:.4f}" for l in locs),
            "hourly": "temperature_2m,relative_humidity_2m,wind_speed_10m,wind_direction_10m,weathercode",
            "start_date": date, "end_date": end_date, "timezone": "auto",
        })
        response.raise_for_status()
        payload = response.json()
    results = payload if isinstance(payload, list) else [payload]
    data = results[0]

    hourly = data.get("hourly", {})
    temps = hourly.get("temperature_2m", [])
    humidity = hourly.get("relative_humidity_2m", [])
    wind = hourly.get("wind_speed_10m", [])
    wind_dir = hourly.get("wind_direction_10m", [])
    codes = hourly.get("weathercode", [])

    if not temps:
        return None

    race_hours = list(range(6, 18))
    avg_temp = _avg_slice(temps, race_hours)
    avg_humidity = _avg_slice(humidity, race_hours)
    avg_wind = _avg_slice(wind, race_hours)
    avg_wind_dir = _avg_wind_direction(wind_dir, race_hours)
    heat_factor = compute_heat_factor(avg_temp, avg_humidity)
    day_code = _dominant_code([codes[i] for i in race_hours if i < len(codes)])

    # 48 h profile at the start + one per point: the plan derives every
    # section's temperature, wind and condition from the nearest point at the
    # estimated time of passage.
    start_arrays = _hourly_arrays(data, {"humidity": avg_humidity}) or {}
    point_arrays = []
    for loc, res in zip(locs, results, strict=False):
        arr = _hourly_arrays(res, {"humidity": avg_humidity})
        if arr:
            point_arrays.append({"km": loc[2], "lat": loc[0], "lon": loc[1], **arr})
    hourly_temps = start_arrays.get("temps", [avg_temp] * HOURS)
    hourly_hum = start_arrays.get("humidity", [avg_humidity] * HOURS)
    hourly_codes = start_arrays.get("codes", [day_code or 0] * HOURS)
    hourly_wind = start_arrays.get("wind", [avg_wind] * HOURS)
    hourly_wind_dir = start_arrays.get("wind_dir", [avg_wind_dir] * HOURS)

    return {
        "temperature_c": round(avg_temp, 1),
        "humidity_pct": round(avg_humidity, 0),
        "wind_speed_kmh": round(avg_wind, 1),
        "wind_direction_deg": round(avg_wind_dir, 0),
        "heat_factor": round(heat_factor, 3),
        "weather_code": day_code,
        "source": "prevision",
        "date": date,
        # the start's own time zone on that date (timezone=auto): the race's clock for night by the sun
        "utc_offset_s": data.get("utc_offset_seconds"),
        "tz": _zone(data.get("timezone")),
        "hourly": {
            "temps": [round(t, 1) for t in hourly_temps],
            "humidity": [round(h, 0) for h in hourly_hum],
            "codes": hourly_codes,
            # 10 m wind by hour — the bike simulator projects it on the rider's
            # heading at the estimated time of passage (myWindsock-style).
            "wind": [round(w, 1) for w in hourly_wind],
            "wind_dir": [round(d, 0) for d in hourly_wind_dir],
            "elevation": data.get("elevation"),
            "points": point_arrays if len(point_arrays) > 1 else [],
        },
    }


def hourly_index(hour: int, n: int) -> int:
    """Index into an hourly array for ``hour`` counted from the race day's
    midnight (may exceed 24). Old 24 h payloads wrap; 48 h payloads clamp."""
    if hour < n:
        return max(0, hour)
    return hour % 24 if n == 24 else max(0, n - 1)


def hourly_at(hourly: dict, hour: int, km: float | None = None) -> dict:
    """Weather at a given hour (from the race day's midnight) and route km:
    the nearest forecast point when the payload carries several, else the
    start's profile. Returns {temp, humidity, code, wind, wind_dir, elevation}."""
    src = hourly
    pts = hourly.get("points") or []
    if pts and km is not None:
        src = min(pts, key=lambda p: abs(float(p.get("km", 0)) - km))
    temps = src.get("temps") or hourly.get("temps") or []
    n = len(temps)
    if n == 0:
        return {"temp": None, "humidity": None, "code": None, "wind": None, "wind_dir": None, "elevation": None}
    i = hourly_index(int(hour), n)

    def pick(key):
        arr = src.get(key) or hourly.get(key) or []
        return arr[hourly_index(int(hour), len(arr))] if arr else None

    return {
        "temp": temps[i], "humidity": pick("humidity"), "code": pick("codes"),
        "wind": pick("wind"), "wind_dir": pick("wind_dir"), "elevation": src.get("elevation"),
    }


# Climate normals: the daily series of the 1991-2020 reference period, kept on the days around the race's
# own date. The Climate API has no monthly aggregation: the former « monthly » request was refused (HTTP 400)
# for every race, which then fell to the rough latitude estimate below (23 °C in Chamonix at the end of
# August, +4 % on the time, against 17 °C and +1 % in the normals).
# Open-Meteo counts a request of more than two weeks as several calls, pro rata (30 years of days in one
# request ≈ 780 calls of the free 10 000 a day, shared with the forecasts): one request per sampled year,
# each of 15 days (≈ 1 call), so ~10 calls per place and date, and the answer is kept for days.
CLIMATE_YEARS = tuple(range(1992, 2021, 3))  # 10 years spread over 1991-2020
CLIMATE_WINDOW_DAYS = 7  # ± days around the race's date
CLIMATE_MIN_YEARS = 5  # fewer years answered: no normals (rough estimate, not cached)
CLIMATE_TTL_S = 7 * 24 * 3600  # normals do not move
CLIMATE_CACHE_SIZE = 256
_CLIMATE_CACHE: dict[tuple, tuple[float, dict]] = {}
CLIMATE_DAILY = (
    "temperature_2m_mean,temperature_2m_max,temperature_2m_min,relative_humidity_2m_mean,wind_speed_10m_mean"
)


def _on_year(day, year: int):
    """``day`` moved to ``year`` (29 February becomes the 28th in a common year)."""
    try:
        return day.replace(year=year)
    except ValueError:
        return day.replace(year=year, day=28)


def _log_upstream_failure(what: str, exc: BaseException) -> None:
    """An outage on Open-Meteo's side (429, 5xx, timeout, network) is a warning: nothing to fix here, and
    an error sends the owner an e-mail. A refused request (other 4xx) or a broken answer is an error."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 429 or code >= 500:
            logger.warning("%s: Open-Meteo answered %s", what, code)
            return
    elif isinstance(exc, httpx.TransportError):
        logger.warning("%s: Open-Meteo unreachable (%s)", what, type(exc).__name__)
        return
    logger.error("%s failed", what, exc_info=exc)


async def _climate_year(client: httpx.AsyncClient, lat: float, lon: float, race_date, year: int) -> dict:
    """The CLIMATE_WINDOW_DAYS days on each side of the race's date in ``year``."""
    mid = _on_year(race_date, year)
    response = await client.get(CLIMATE_URL, params={
        "latitude": lat, "longitude": lon, "daily": CLIMATE_DAILY,
        "start_date": (mid - timedelta(days=CLIMATE_WINDOW_DAYS)).isoformat(),
        "end_date": (mid + timedelta(days=CLIMATE_WINDOW_DAYS)).isoformat(),
        "models": "EC_Earth3P_HR",
    })
    response.raise_for_status()
    return response.json().get("daily") or {}


def _mean(values: list) -> float | None:
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


async def _fetch_climate(lat: float, lon: float, race_date) -> dict | None:
    """Climate normals for dates beyond forecast range: the 1991-2020 days around the race's date."""
    import asyncio

    key = (round(lat, 2), round(lon, 2), race_date.month, race_date.day)
    hit = _CLIMATE_CACHE.get(key)
    if hit and time.time() - hit[0] < CLIMATE_TTL_S:
        return {**hit[1], "date": race_date.isoformat()}
    async with httpx.AsyncClient(transport=_transport, timeout=15) as client:
        answers = await asyncio.gather(*(_climate_year(client, lat, lon, race_date, y) for y in CLIMATE_YEARS),
                                       return_exceptions=True)
    series: dict[str, list] = {}
    failures = [a for a in answers if isinstance(a, BaseException)]
    for daily in answers:
        if isinstance(daily, dict):
            for name in CLIMATE_DAILY.split(","):
                series.setdefault(name, []).extend(daily.get(name) or [])
    years = len(answers) - len(failures)
    avg_temp = _mean(series.get("temperature_2m_mean", []))
    if years < CLIMATE_MIN_YEARS or avg_temp is None:
        if failures:
            _log_upstream_failure("Climate normals", failures[0])
        else:
            logger.error("Climate normals: no temperature around %s", race_date)
        return _estimate_climate(lat, race_date.month, race_date)

    t_max, t_min = _mean(series.get("temperature_2m_max", [])), _mean(series.get("temperature_2m_min", []))
    avg_humidity = _mean(series.get("relative_humidity_2m_mean", []))
    avg_humidity = 60.0 if avg_humidity is None else avg_humidity
    avg_wind = _mean(series.get("wind_speed_10m_mean", []))
    avg_wind = 10.0 if avg_wind is None else avg_wind
    amplitude = (t_max - t_min) / 2 if t_max is not None and t_min is not None and t_max > t_min else 5.0
    out = {
        "temperature_c": round(avg_temp, 1),
        "humidity_pct": round(avg_humidity, 0),
        "wind_speed_kmh": round(avg_wind, 1),
        "wind_direction_deg": None,
        "heat_factor": round(compute_heat_factor(avg_temp, avg_humidity), 3),
        "weather_code": None,  # climate averages carry no condition code
        "source": "moyennes climatiques",
        "date": race_date.isoformat(),
        "hourly": _diurnal_profile(avg_temp, avg_humidity, amplitude=round(amplitude, 1)),
    }
    now = time.time()
    for k in [k for k, (t, _) in _CLIMATE_CACHE.items() if now - t >= CLIMATE_TTL_S]:
        del _CLIMATE_CACHE[k]
    if len(_CLIMATE_CACHE) >= CLIMATE_CACHE_SIZE:
        del _CLIMATE_CACHE[min(_CLIMATE_CACHE, key=lambda k: _CLIMATE_CACHE[k][0])]
    _CLIMATE_CACHE[key] = (now, out)
    return {**out}


def _estimate_climate(lat: float, month: int, race_date) -> dict:
    """Very rough climate estimate when API fails."""
    # Base temp by latitude band
    abs_lat = abs(lat)
    if abs_lat < 23:  # Tropical
        base_temp = 28
    elif abs_lat < 35:  # Subtropical
        base_temp = 22
    elif abs_lat < 50:  # Temperate
        base_temp = 15
    else:  # Cold
        base_temp = 8

    # Season adjustment (Northern hemisphere)
    summer_months = {6, 7, 8} if lat > 0 else {12, 1, 2}
    winter_months = {12, 1, 2} if lat > 0 else {6, 7, 8}
    if month in summer_months:
        base_temp += 8
    elif month in winter_months:
        base_temp -= 8

    heat_factor = compute_heat_factor(base_temp, 60)
    return {
        "temperature_c": base_temp,
        "humidity_pct": 60,
        "wind_speed_kmh": 12,
        "wind_direction_deg": None,
        "heat_factor": round(heat_factor, 3),
        "source": "estimation",
        "date": race_date.isoformat(),
        "hourly": _diurnal_profile(base_temp, 60),
    }


def _diurnal_profile(mean_temp: float, humidity_pct: float, amplitude: float = 5.0) -> dict:
    """Synthesize a 24h temperature curve from a daily mean.

    Used when only daily/monthly averages are available (races beyond the
    forecast horizon). Coldest ~03:00, warmest ~15:00 — the typical mountain
    diurnal cycle, so a night/dawn start reads colder than a midday section.
    """
    temps = [round(mean_temp + amplitude * math.cos((h - 15) * math.pi / 12), 1) for h in range(24)]
    return {"temps": temps, "humidity": [round(humidity_pct, 0)] * 24}


def _avg_slice(data: list, indices: list) -> float:
    vals = [data[i] for i in indices if i < len(data) and data[i] is not None]
    return sum(vals) / len(vals) if vals else 0


def _avg_wind_direction(directions_deg: list, indices: list) -> float:
    """Circular mean of wind direction (degrees). Plain average breaks at 350°/10°."""
    import math as _m

    vals = [directions_deg[i] for i in indices if i < len(directions_deg) and directions_deg[i] is not None]
    if not vals:
        return 0
    sin_sum = sum(_m.sin(_m.radians(d)) for d in vals)
    cos_sum = sum(_m.cos(_m.radians(d)) for d in vals)
    angle = _m.degrees(_m.atan2(sin_sum, cos_sum))
    return angle % 360


def _dominant_code(codes: list) -> int | None:
    """Most representative WMO weather code over a set of hours.

    Prefers the most "significant" condition (storm > snow > rain > drizzle >
    fog > cloud > clear) so a mostly-sunny day with an afternoon storm still
    flags the storm, rather than averaging it away.
    """
    vals = [int(c) for c in codes if c is not None]
    if not vals:
        return None
    # Rank by severity, then by frequency among equally-severe codes.
    by_sev = sorted(vals, key=lambda c: (_code_severity(c), vals.count(c)), reverse=True)
    return by_sev[0]


def _code_severity(code: int) -> int:
    if code >= 95:
        return 7  # thunderstorm
    if code in (71, 73, 75, 77, 85, 86):
        return 6  # snow
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return 5  # rain
    if code in (51, 53, 55, 56, 57):
        return 4  # drizzle
    if code in (45, 48):
        return 3  # fog
    if code in (2, 3):
        return 2  # cloudy
    if code == 1:
        return 1  # mainly clear
    return 0  # clear


# WMO weather code → (category slug, French label). The slug drives the icon
# rendered in templates (see partials/_weather_icons.html).
def wmo_category(code: int | None) -> str:
    if code is None:
        return "unknown"
    if code == 0:
        return "clear"
    if code == 1:
        return "mostly-clear"
    if code in (2,):
        return "partly-cloudy"
    if code in (3,):
        return "overcast"
    if code in (45, 48):
        return "fog"
    if code in (51, 53, 55, 56, 57):
        return "drizzle"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "rain"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow"
    if code >= 95:
        return "storm"
    return "unknown"


WMO_LABELS = {
    "clear": "Ciel dégagé",
    "mostly-clear": "Peu nuageux",
    "partly-cloudy": "Partiellement nuageux",
    "overcast": "Couvert",
    "fog": "Brouillard",
    "drizzle": "Bruine",
    "rain": "Pluie",
    "snow": "Neige",
    "storm": "Orage",
    "unknown": "Condition inconnue",
}


def compute_heat_factor(temp_c: float, humidity_pct: float) -> float:
    """Pace penalty factor based on temperature and humidity. >= 1.0. Humidity
    adds to the heat only from 15 °C, where the curve starts, phased in to its
    full weight at 20 °C: a cool, damp hour is not a hot one, and 15.0 °C reads
    as 14.9 °C (no step of up to 3.5 % there)."""
    if temp_c < 15:
        factor = 1.0
    elif temp_c < 20:
        factor = 1.0 + (temp_c - 15) * 0.004
    elif temp_c < 25:
        factor = 1.02 + (temp_c - 20) * 0.008
    elif temp_c < 30:
        factor = 1.06 + (temp_c - 25) * 0.012
    elif temp_c < 35:
        factor = 1.12 + (temp_c - 30) * 0.016
    else:
        factor = 1.20 + (temp_c - 35) * 0.02

    if temp_c > 15 and humidity_pct > 65:
        factor += (humidity_pct - 65) * 0.001 * min(1.0, (temp_c - 15) / 5)

    return min(factor, 1.5)


# ── an activity's ground altitude and its start's weather (Santé v4.4) ─────
# Read in the syncs only (activity_env), never while a page renders: a short
# timeout, and any failure is the caller's to skip.

LOOKUP_TIMEOUT = 10  # s
ELEVATION_POINTS = 100  # the Elevation API's limit per call
PAST_DAYS = 92  # the forecast API's past_days limit: older hours come from the ERA5 archive

# tests swap in an httpx.MockTransport here
_transport: httpx.AsyncBaseTransport | None = None


class LookupUnavailable(Exception):
    """Open-Meteo did not answer (a timeout, a 5xx, a 429): ask again at a later sync."""


# Open-Meteo down: one marker shared by every worker (Redis), set by a failed background lookup (a past race's
# heat, a start point's time zone) for OUTAGE_S; while it is there, none of them asks. Redis down: nothing is
# shared and each lookup goes as before.
OUTAGE_KEY = "paceforge:openmeteo:down"
OUTAGE_S = 15 * 60


async def _shared(call):
    try:
        import redis.asyncio as aioredis

        from app.config import settings

        client = aioredis.Redis.from_url(settings.REDIS_URL, socket_timeout=0.5, socket_connect_timeout=0.5)
    except Exception:
        logger.warning("Weather cache: no Redis client", exc_info=True)
        return None
    try:
        return await call(client)
    except Exception:
        logger.warning("Weather cache: Redis call failed", exc_info=True)
        return None
    finally:
        try:
            await client.aclose()
        except Exception:
            logger.warning("Weather cache: Redis client not closed", exc_info=True)


def _zone(name) -> str | None:
    """An IANA time zone name zoneinfo reads, else None (« GMT » of an answer without a place is none)."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if not isinstance(name, str) or "/" not in name:
        return None
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    return name


async def zone_name(lat: float, lon: float) -> str | None:
    """The IANA time zone of a place (« Europe/Paris »), from Open-Meteo's forecast (timezone=auto, one day).
    None for an answer without one. Raises LookupUnavailable."""
    data = await _get(FORECAST_URL, {"latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "timezone": "auto",
                                     "forecast_days": 1, "hourly": "temperature_2m"})
    return _zone(data.get("timezone")) if isinstance(data, dict) else None


# A race's start zone when no forecast gives its offset (more than 15 days out): asked with the weather (a POST,
# never while a page renders), per place and worker: a zone, or that the place has none, kept a day; a lookup that
# failed (Open-Meteo down, slow, rate-limiting) asked again after ZONE_RETRY_S at most, never kept as « none ».
ZONE_TTL_S = 24 * 3600
ZONE_RETRY_S = 15 * 60
ZONE_CACHE_SIZE = 512
_ZONES: dict[tuple, tuple[float, str | None]] = {}  # place -> (until, zone)


async def start_zone_name(lat: float, lon: float) -> str | None:
    """The start's IANA zone for the race's clock (race_match.race_clock), or None: off like the background
    lookups (ACTIVITY_ENV_FETCH, the outage marker); a failure sets the marker."""
    from app.config import settings

    key, now = (round(float(lat), 2), round(float(lon), 2)), time.monotonic()
    hit = _ZONES.get(key)
    if hit and now < hit[0]:
        return hit[1]
    if not settings.ACTIVITY_ENV_FETCH or await lookups_paused():
        return None
    try:
        name, ttl = await zone_name(*key), ZONE_TTL_S
    except LookupUnavailable:
        await pause_lookups()
        name, ttl = None, ZONE_RETRY_S
    for k in [k for k, (until, _) in _ZONES.items() if now >= until]:
        del _ZONES[k]
    if len(_ZONES) >= ZONE_CACHE_SIZE:
        _ZONES.pop(min(_ZONES, key=lambda k: _ZONES[k][0]))
    _ZONES[key] = (now + ttl, name)
    return name


class RedisMarker:
    """The outage marker in Redis: every worker reads it; Redis down, never set and never an error."""

    async def is_set(self) -> bool:
        return bool(await _shared(lambda r: r.exists(OUTAGE_KEY)))

    async def set(self) -> None:
        await _shared(lambda r: r.set(OUTAGE_KEY, "1", ex=OUTAGE_S))


class MemoryMarker:
    """The same marker in this process only (tests: no Redis)."""

    def __init__(self) -> None:
        self.until = 0.0

    async def is_set(self) -> bool:
        return time.monotonic() < self.until

    async def set(self) -> None:
        self.until = time.monotonic() + OUTAGE_S


_outage: RedisMarker | MemoryMarker = RedisMarker()


async def lookups_paused() -> bool:
    """True while a background lookup failed in the last OUTAGE_S, on any worker."""
    return await _outage.is_set()


async def pause_lookups() -> None:
    """After a failed background lookup: none for OUTAGE_S, on every worker."""
    await _outage.set()


async def _get(url: str, params: dict) -> dict | list | None:
    """The JSON answer; None for an answer that will not change (a 4xx, unreadable).
    LookupUnavailable when Open-Meteo is down, slow or rate-limiting."""
    try:
        async with httpx.AsyncClient(transport=_transport, timeout=LOOKUP_TIMEOUT) as client:
            response = await client.get(url, params=params)
    except httpx.HTTPError as e:
        raise LookupUnavailable(repr(e)) from e
    if response.status_code == 429 or response.status_code >= 500:
        raise LookupUnavailable(f"HTTP {response.status_code}")
    if response.status_code != 200:
        logger.info("Open-Meteo %s answered %s", url, response.status_code)
        return None
    try:
        return response.json()
    except ValueError:
        return None


def _value(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


async def elevations(points: list[tuple[float, float]]) -> list[float | None]:
    """The ground altitude (m, Copernicus GLO-90) of each point, one call for up
    to 100 points; None for a point without a value (or an answer it cannot
    read). Raises LookupUnavailable."""
    points = points[:ELEVATION_POINTS]
    if not points:
        return []
    data = await _get(ELEVATION_URL, {"latitude": ",".join(f"{lat:.4f}" for lat, _ in points),
                                      "longitude": ",".join(f"{lon:.4f}" for _, lon in points)})
    values = data.get("elevation") if isinstance(data, dict) else None
    if not isinstance(values, list) or len(values) != len(points):
        return [None] * len(points)
    return [_value(v) for v in values]


async def feels_like(lat: float, lon: float, first: date, last: date, today: date) -> dict[str, float]:
    """Open-Meteo's hourly apparent temperature (°C) at a point from `first` to
    `last` (GMT days), keyed by GMT hour (« 2026-10-01T06:00 »): the forecast
    API with past_days while `first` is within its last 92 days, else the ERA5
    archive. {} for an answer without values. Raises LookupUnavailable."""
    point = {"latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "hourly": "apparent_temperature",
             "timezone": "GMT"}
    if (today - first).days < PAST_DAYS:
        # tomorrow too: the hour nearest a start at 23:40 GMT is tomorrow's midnight
        data = await _get(FORECAST_URL, {**point, "past_days": max(1, (today - first).days + 1), "forecast_days": 2})
    else:
        data = await _get(ARCHIVE_URL, {**point, "start_date": first.isoformat(), "end_date": last.isoformat()})
    hourly = data.get("hourly") if isinstance(data, dict) else None
    if not isinstance(hourly, dict):
        return {}
    times, temps = hourly.get("time"), hourly.get("apparent_temperature")
    if not isinstance(times, list) or not isinstance(temps, list):
        return {}
    return {str(t): v for t, raw in zip(times, temps, strict=False) if (v := _value(raw)) is not None}


async def temperature_humidity(lat: float, lon: float, first: date, last: date,
                               today: date) -> tuple[dict[str, tuple], float | None]:
    """Open-Meteo's hourly air temperature (°C) and relative humidity (%) at a
    point from `first` to `last` (GMT days), keyed by GMT hour (« 2026-10-01T06:00 »),
    and the elevation (m) those temperatures are for: the forecast API with
    past_days while `first` is within its last 92 days, else the ERA5 archive.
    What a past race's heat is read on (the same two variables as the course's
    forecast). ({}, None) for an answer without values. Raises LookupUnavailable."""
    point = {"latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}",
             "hourly": "temperature_2m,relative_humidity_2m", "timezone": "GMT"}
    if (today - first).days < PAST_DAYS:
        data = await _get(FORECAST_URL, {**point, "past_days": max(1, (today - first).days + 1), "forecast_days": 2})
    else:
        data = await _get(ARCHIVE_URL, {**point, "start_date": first.isoformat(), "end_date": last.isoformat()})
    hourly = data.get("hourly") if isinstance(data, dict) else None
    if not isinstance(hourly, dict):
        return {}, None
    times, temps, hums = hourly.get("time"), hourly.get("temperature_2m"), hourly.get("relative_humidity_2m")
    if not isinstance(times, list) or not isinstance(temps, list):
        return {}, None
    hums = hums if isinstance(hums, list) else []
    out = {}
    for i, t in enumerate(times):
        v = _value(temps[i]) if i < len(temps) else None
        if v is not None:
            out[str(t)] = (v, _value(hums[i]) if i < len(hums) else None)
    return out, _value(data.get("elevation"))
