"""Sportips (sportips.fr) public results, converted to the ``utmb`` data format.

The results site of Sportips reads a public JSON API (no key, no login; its
robots.txt and the API host's allow everything; terms and research in
docs/race-data-sources.md). For one race:

- ``POST /races/get.php {event_id}``: the event's races (name, solo or relay,
  distance, D+, start, status) and the URL of the course's GPX track;
- ``POST /checkpoints/get.php``: the checkpoints (distance, and a km-effort that is
  km + 0.7 x D+/100 on Sportips: read on the two Troupes de Marine races of Nov.
  2026, whose official D+ is the GPX track's summed climbs, 4,201 and 1,757 m);
- ``POST /runners/checkpoints/get.php {id_race}``: every passing of every
  runner in one answer (time of day, elapsed time, rank);
- the GPX track (altitude, position).

Stored under data/races/sportips/<event>_<year>/<race id>.json.gz in the
``utmb`` record shape (points, info, track, runners), read by the same
calibration reader (dataset.load_utmb). The track carries no terrain class.
No names, clubs or nationalities are kept: bib, sex, category, rank, times.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from scripts.race_data.dataset import is_running

API = "https://inscription.sportips.fr/api/chronometrie/endpoints/public"
HOST = "inscription.sportips.fr"
# where the GPX tracks are served (robots.txt of both: "User-agent: *" with no Disallow)
TRACK_HOSTS = (HOST, "admin.sportips.fr")
MIN_KM, MAX_KM = 40.0, 180.0
# a running race's checkpoint kinds; "presence" (the start-area check) and "switchover" (a
# course change) are not points of the course
COURSE_POINTS = ("start", "intermediate", "end")


class SportipsError(ValueError):
    pass


def edition_of(base: str, start_date: str | None) -> str:
    """``UTTDM26`` held on 2026-11-21 -> ``uttdm_2026`` (the corpus's <event>_<year>)."""
    year = str(start_date or "")[:4]
    # letters, the year's two digits, and a rank when an organiser holds several (DUOT26_3)
    parts = re.fullmatch(r"([A-Za-z]+?)(\d{2})(?:_(\d+))?", base)
    slug = (parts.group(1) + (parts.group(3) or "")) if parts else base
    slug = re.sub(r"[^a-z0-9]+", "", slug.lower())
    if not slug or not year.isdigit():
        raise SportipsError("Unsupported Sportips event")
    return f"{slug}_{year}"


def check_url(url: str) -> str:
    parts = urlsplit(url or "")
    if parts.scheme != "https" or parts.hostname not in TRACK_HOSTS:
        raise SportipsError("Unsupported Sportips host")
    return url


def payload(answer) -> object:
    if not isinstance(answer, dict) or not answer.get("success"):
        raise SportipsError("Unexpected Sportips answer")
    return answer.get("data")


def event(client, base: str) -> dict | None:
    """The event (id, name, dates, timezone) and its races, or None when Sportips does not
    serve it (2 requests)."""
    answer = client.json(f"{API}/event/get.php?base={base}")
    if answer is None or not (answer or {}).get("success"):
        return None
    info = payload(answer)
    races = payload(client.post_json(f"{API}/races/get.php", {
        "event_id": info["id"], "display_results_only": True, "with_trace": True}))
    if not isinstance(races, list):
        raise SportipsError("Missing Sportips races")
    return {"info": info, "races": races}


def catalog_entry(base: str, found: dict) -> dict:
    info = found["info"]
    return {
        "event": info.get("name"),
        "id": info["id"],
        "edition": edition_of(base, info.get("start_date")),
        "date": info.get("end_date") or info.get("start_date"),
        "timezone": info.get("timezone"),
        "races": [
            [str(r["id"]), r.get("name"), r.get("status"), r.get("distance"), r.get("race_type")]
            for r in found["races"]
        ],
    }


def in_scope(race: dict, edition: str) -> bool:
    return (
        race.get("race_type") == "solo"
        and int(race.get("loop_number") or 1) == 1
        and "pied" in str(race.get("sport_type") or "pied").lower()
        and MIN_KM <= float(race.get("distance") or 0) <= MAX_KM
        and is_running(race.get("name"), edition, str(race.get("id")))
    )


def parse_gpx(text: str) -> list:
    """[distance m, altitude m, lat, lon, None] of every point with an altitude (the compact
    track of the ``utmb`` format; no terrain class)."""
    if not text or "<!DOCTYPE" in text[:2000].upper() or "<!ENTITY" in text.upper():
        raise SportipsError("Unsupported GPX")
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as exc:
        raise SportipsError("Invalid GPX") from exc
    out, dist, last = [], 0.0, None
    for el in root.iter():
        if not el.tag.endswith("}trkpt") and el.tag != "trkpt":
            continue
        ele = next((c.text for c in el if c.tag.endswith("ele")), None)
        try:
            lat, lon = float(el.get("lat")), float(el.get("lon"))
            alt = float(ele) if ele is not None else None
        except (TypeError, ValueError):
            continue
        if alt is None:
            continue
        if last is not None:
            dist += haversine(last, (lat, lon))
        last = (lat, lon)
        out.append([int(round(dist)), round(alt, 1), round(lat, 5), round(lon, 5), None])
    return out


def haversine(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(
        (lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(min(1.0, h)))


def track_at(track: list, metres: float) -> list | None:
    """The track point nearest to ``metres`` along the track."""
    if not track:
        return None
    return min(track, key=lambda p: abs(p[0] - metres))


# Sportips' km-effort: km + EFFORT_CLIMB x D+ / 100 (see the module's docstring)
EFFORT_CLIMB = 0.7


def gain_along(track: list, threshold: float = 0.0) -> list:
    """Cumulative D+ at each track point, counting a climb once it passes ``threshold`` m. With
    0, every rise of the track: how Sportips' official D+ is counted (its total)."""
    gains, total, ref = [], 0.0, track[0][1] if track else 0.0
    for p in track:
        if p[1] - ref >= threshold:
            total += p[1] - ref
            ref = p[1]
        elif ref - p[1] >= threshold:
            ref = p[1]
        gains.append(total)
    return gains


def local_iso(text: str | None, zone: ZoneInfo) -> str | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text)).replace(tzinfo=zone).isoformat()
    except ValueError:
        return None


def course_points(checkpoints: list, race: dict, track: list) -> list:
    """The course's points in order, distance increasing, with altitude and cumulative D+."""
    total = float(race["distance"])
    official = total * 1000
    scale = (track[-1][0] / official) if track and official else 1.0
    gains = gain_along(track) if track else []
    points, last = [], -1.0
    for cp in sorted(checkpoints, key=lambda c: (int(c.get("display_order") or 0), c["id"])):
        kind = cp.get("type")
        if kind not in COURSE_POINTS:
            continue
        km = float(cp.get("distance") or 0)
        if kind == "end" and km <= 0:
            km = total
        if kind != "start" and km <= last:
            continue  # a point without a distance, or out of order: not a point of the course
        effort = float(cp.get("km_effort") or 0)
        near = track_at(track, km * 1000 * scale)
        if kind == "start":
            dplus = 0
        elif near is not None:  # the track's climbs up to the point, as the official D+
            dplus = round(gains[track.index(near)])
        elif effort > km:  # no track: the km-effort's climb
            dplus = round((effort - km) * 100 / EFFORT_CLIMB)
        else:
            dplus = None
        points.append({
            "pointId": str(cp["id"]),
            "name": cp.get("name"),
            "shortName": None,
            "distance": round(km * 1000),
            "altitude": near[1] if near else None,
            "gainElevation": dplus,
            "latitude": near[2] if near else None,
            "longitude": near[3] if near else None,
            "type": kind,
        })
        last = km
    return points


def finishers(rows: list, points: list) -> list:
    """Runners with a passing at the finish, by rank: [{"key", "rank", "sex", "category",
    "time_s", "passings"}]. ``rows`` are the API's passings of one race."""
    ids = {p["pointId"] for p in points}
    end = points[-1]["pointId"]
    by_runner: dict = {}
    for row in rows:
        if str(row.get("lap") or "1") != "1" or str(row.get("id_checkpoint")) not in ids:
            continue
        by_runner.setdefault(str(row["id_runner"]), []).append(row)
    out = []
    for rid, passings in by_runner.items():
        last = next((r for r in passings if str(r["id_checkpoint"]) == end), None)
        if last is None or not str(last.get("rank") or "").isdigit() or int(last["rank"]) <= 0:
            continue
        bib = str(last.get("runner_bib") or "").strip()
        out.append({
            "key": bib if re.fullmatch(r"[A-Za-z0-9_-]{1,12}", bib) else f"r{rid}",
            "rank": int(last["rank"]),
            "sex": last.get("runner_sexe") or None,
            "category": last.get("runner_category") or None,
            "time_s": int(last["total_elapsed_sec"]) if str(
                last.get("total_elapsed_sec") or "").isdigit() else None,
            "passings": passings,
        })
    out.sort(key=lambda f: (f["rank"], f["key"]))
    return out


def collect(client, edition: str, base: str, race_id: str, maximum: int, previous=None, *,
            pick, unavailable, incomplete, allowed_drops):
    """One race as a ``utmb``-format record, None when out of scope. ``pick`` samples the
    finishers by rank; ``unavailable``/``incomplete`` are the error classes of the caller
    (maintenance.py), ``allowed_drops`` its share of broken finishers."""
    found = event(client, base)
    if found is None:
        raise unavailable("Sportips event not served")
    info = found["info"]
    if edition_of(base, info.get("start_date")) != edition:
        raise incomplete("Sportips event changed edition")
    race = next((r for r in found["races"] if str(r.get("id")) == str(race_id)), None)
    if race is None:
        raise unavailable("Sportips race not served")
    if not in_scope(race, edition):
        return None
    if race.get("status") != "finished":
        raise unavailable("Sportips race not finished")
    zone = ZoneInfo(info.get("timezone") or "Europe/Paris")
    checkpoints = payload(client.post_json(f"{API}/checkpoints/get.php", {"id_race": int(race_id)}))
    checkpoints = [c for c in checkpoints or [] if str(c.get("id_race")) == str(race_id)]
    gpx_url = ((race.get("trace") or {}).get("url_gpx")) or None
    track = []
    if gpx_url:
        response = client.get(check_url(gpx_url))
        track = parse_gpx(response.text) if response is not None else []
        if len(track) <= 50:
            raise incomplete("GPS track has too few usable points")
    if previous and previous.get("track") and not track:
        raise incomplete("Previously available GPS track is missing")
    points = course_points(checkpoints, race, track)
    if len(points) < 3 or points[0]["type"] != "start" or points[-1]["type"] != "end":
        raise incomplete("Missing checkpoints")
    rows, page = [], 1
    while True:  # every passing of the race in one answer; pages only for very large fields
        answer = payload(client.post_json(f"{API}/runners/checkpoints/get.php",
                                          {"id_race": int(race_id), "page": page, "limit": 5000}))
        rows += (answer or {}).get("checkpoints") or []
        pages = int(((answer or {}).get("pagination") or {}).get("last_page") or 1)
        if page >= min(pages, 10):
            break
        page += 1
    ranked = finishers(rows, points)
    if len(ranked) < 10:
        raise incomplete("Fewer than ten finishers in the final ranking")
    picked = pick(ranked, maximum, previous)
    start_at = local_iso(race.get("started_at") or f"{race.get('start_date')} {race.get('start_time')}",
                         zone)
    mass_start = str(race.get("start_type") or "").startswith("mass_start") and bool(start_at)
    runners, dropped = {}, 0
    for f in picked:
        times = {str(r["id_checkpoint"]): local_iso(r.get("passed_at"), zone) for r in f["passings"]}
        if not times.get(points[0]["pointId"]) and mass_start:
            times[points[0]["pointId"]] = start_at  # a mass start: the gun is everyone's start
        start = times.get(points[0]["pointId"])
        passings = [
            [p["pointId"], times[p["pointId"]], times[p["pointId"]] if p is points[0] else None,
             None]
            for p in points if times.get(p["pointId"])
        ]
        if not start or not f["time_s"] or f["time_s"] <= 0 or len(passings) < 2:
            dropped += 1
            if dropped > allowed_drops(len(picked)):
                raise incomplete("Incomplete finisher timing")
            continue
        runners[f["key"]] = {
            "sex": f["sex"],
            "index": None,
            "category": f["category"],
            "rank": f["rank"],
            "time_s": f["time_s"],
            "passings": passings,
        }
    record = {
        "summary": {
            "source": "sportips",
            "edition": edition,
            "race": str(race_id),
            "name": race.get("name"),
            "date": str(race.get("start_date") or "")[:10],
            "distance_km": race.get("distance"),
            "elevation_gain": race.get("elevation"),
            "finishers": len(ranked),
            "checkpoints": len(points),
            "track": bool(track),
            "runners_sampled": len(runners),
        },
        "base": base,
        "info": {
            "name": race.get("name"),
            "distance": race.get("distance"),
            "elevationGain": race.get("elevation"),
            "elevationLoss": race.get("elevation_loss"),
            "startDate": start_at,
            "eventTimezone": {"eventTimezone": str(zone)},
            "category": None,
        },
        "points": [{k: v for k, v in p.items() if k != "type"} for p in points],
        "track": track or None,
        "runners": runners,
    }
    if dropped:
        record["summary"]["runners_dropped"] = dropped
    return record
