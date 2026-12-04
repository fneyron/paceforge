"""Weekly collection entry point: python -m scripts.race_data.refresh.

The catalog is seeded from the known event identifiers. Current and previous
editions are rediscovered from the public API; no hard-coded calendar year.
Recent results are checked weekly, older archives rotate through a bounded
queue. State and archives are persisted together by the race-data workflow.
"""

from __future__ import annotations

import argparse
import gzip
import json
import time
from datetime import date, timedelta
from pathlib import Path

from scripts.race_data import dataset
from scripts.race_data import maintenance as m

# Measured on the stored reports (Oct.-Nov. 2026): a downloaded race costs about 200 requests
# (metadata, ranking, track, one per sampled finisher), an out-of-scope race 1, and a request
# 0.6 s with the 0.5 s spacing. 48 downloads ~ 9,800 requests ~ 100 min: under the 12,000-request
# cap and the 180-minute step, which the time budget below never lets a run reach.
DEFAULT_MAX_RACES = 48
DEFAULT_MAX_MINUTES = 150
# Out-of-scope races cost one request and no place, but the races read per run stay bounded.
EXAMINED_PER_PLACE = 5
# Past editions of the known catalog (utmb_tenants.json, years before the previous one) are
# queued too, after the never-read races of the current and previous year: 2,671 finished races
# of 2019-2024 had never been attempted (owner, 4 Dec. 2026). The catalog holds nothing older.
FIRST_PAST_YEAR = 2019
LOCKBOX_BASELINE = m.HERE / "lockbox_baseline.json"


def past_edition_held(tenant, root, known):
    """Why a past edition stays out of the queue, or None. ``xml_archive``: the edition is already
    in the corpus as a LiveTrail XML archive (the same race twice, re-verified by the XML route).
    ``livetrail_event``: an event the baseline knows only from its LiveTrail archives, whose
    editions serve as LiveTrail validation; in the ``utmb`` format the lockbox rule (per source)
    would put its other editions in the reserve, splitting one event across two sides. Held back
    rather than changing either rule (docs/race-data-maintenance.md)."""
    if any((root / "livetrail" / tenant).glob("*.json.gz")):
        return "xml_archive"
    event = tenant.rsplit("_", 1)[0]
    if known and event in known.get("livetrail", set()) and event not in known.get("utmb", set()):
        return "livetrail_event"
    return None


def read_json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def catalog_candidates(events, tenants, today):
    prefixes = set(events) | {key.rsplit("_", 1)[0] for key in tenants}
    result = {}
    for prefix in sorted(prefixes):
        m.safe_id(prefix)
        event = events.get(prefix, {})
        history = {h.get("year"): h for h in event.get("history", [])}
        if event.get("year"):
            history[event["year"]] = event
        for year in (today.year, today.year - 1):
            meta = history.get(year, {})
            ended = m.day(meta.get("endDate") or meta.get("startDate"))
            if ended and ended > today - timedelta(days=2):
                continue  # allow final rankings to settle after the event
            result[f"{prefix}_{year}"] = ended
    return result


def discover(client, events, tenants, entries, today, maximum, errors, only):
    candidates = catalog_candidates(events, tenants, today)
    if only:
        candidates = {
            key: value
            for key, value in candidates.items()
            if any(item.startswith(f"utmb/{key}/") for item in only)
        }
    due = [
        (key, ended)
        for key, ended in candidates.items()
        if m.is_due(
            entries.get("catalog/" + key, {}),
            ended or (today if key.endswith(f"_{today.year}") else None),
            today,
        )
    ]
    due.sort(
        key=lambda item: (
            entries.get("catalog/" + item[0], {}).get("attempted_at", ""),
            -(item[1] or date(today.year - 1, 1, 1)).toordinal(),
            item[0],
        )
    )
    for tenant, ended in due[:maximum]:
        entry = entries.setdefault("catalog/" + tenant, {})
        try:
            context = client.json(m.API + "/event-context", tenant)
            if context is None:
                m.mark(entry, "unavailable")
                continue
            if not isinstance(context.get("selector"), list):
                raise m.IncompleteDownloadError("Invalid event catalog")
            tenants[tenant] = {
                "event": context.get("eventName"),
                "races": [
                    [r["raceId"], r.get("name"), r.get("status")] for r in context["selector"]
                ],
                "date": ended.isoformat() if ended else None,
            }
            m.mark(entry, "ok")
        except m.RequestBudgetError:
            raise
        except Exception as exc:
            errors.append({"item": "catalog/" + tenant, "error": type(exc).__name__})
            m.mark(entry, "failed")
    return max(0, len(due) - maximum)


def discover_sportips(client, catalog, entries, today, errors):
    """Refresh the Sportips events of the seed catalog (sportips_events.json, by event base such
    as ``UTTDM26``): their races, distances and status (2 requests an event). Due like the UTMB
    Live catalog: weekly while the event is recent, then less often; a missing event backs off."""
    for base in sorted(catalog):
        m.safe_id(base)
        context = catalog[base]
        ended = m.day(context.get("date"))
        if ended and ended > today - timedelta(days=2):
            continue  # allow final rankings to settle after the event
        entry = entries.setdefault("catalog/sportips/" + base, {})
        if not m.is_due(entry, ended or today, today):
            continue
        try:
            found = m.sp.event(client, base)
            if found is None:
                m.mark(entry, "unavailable")
                continue
            catalog[base] = m.sp.catalog_entry(base, found)
            m.mark(entry, "ok")
        except m.RequestBudgetError:
            raise
        except Exception as exc:
            errors.append({"item": "catalog/sportips/" + base, "error": type(exc).__name__})
            m.mark(entry, "failed")


def sportips_candidates(todo, catalog):
    """The finished races of the discovered Sportips events that the catalog already places in
    scope (solo, 40-180 km, a running race by name): an out-of-scope race costs no request.
    The collector checks the scope again on the race's own metadata."""
    for base, context in catalog.items():
        m.safe_id(base)
        edition = context.get("edition")
        if not edition:
            continue  # not discovered yet
        m.safe_id(edition)
        for cid, name, status, distance, kind in context.get("races", []):
            m.safe_id(cid)
            key = f"sportips/{edition}/{cid}"
            if (
                status != "finished"
                or kind != "solo"
                or not m.sp.MIN_KM <= float(distance or 0) <= m.sp.MAX_KM
                or not m.is_running(name, edition, cid)
                or key in todo
            ):
                continue
            todo[key] = {"source": "sportips", "edition": edition, "race": cid, "base": base,
                         "date": context.get("date"), "exists": False}


def race_candidates(root, events, tenants, today, entries=None, held=None, known=None):
    """Every race the queue knows: stored archives, races of the UTMB Live catalog (the current
    and previous year, editions the weekly discovery found, and past editions since
    FIRST_PAST_YEAR flagged ``past``), and LiveTrail XML editions. ``held`` counts the past
    editions' races left out, by reason (past_edition_held)."""
    if known is None:
        known = dataset.known_events(LOCKBOX_BASELINE)
    held = {} if held is None else held
    todo = {}
    for path in sorted(root.glob("*/*/*.json.gz")):
        record = json.loads(gzip.decompress(path.read_bytes()))
        source, edition = path.parts[-3:-1]
        cid = path.name.removesuffix(".json.gz")
        m.safe_id(edition)
        m.safe_id(cid)
        key = f"{source}/{edition}/{cid}"
        summary = record["summary"]
        race_date = summary.get("date")
        year = edition.rsplit("_", 1)[-1]
        if not race_date and year.isdigit() and int(year) < today.year:
            # LiveTrail XML archives carry no date: the last day of the edition's year bounds it
            race_date = f"{int(year):04d}-12-31"
        todo[key] = {
            "source": source,
            "edition": edition,
            "race": cid,
            "date": race_date,
            "base": record.get("base"),
            "exists": True,
        }
    # A modern LiveTrail race uses the same JSON endpoint/format as UTMB Live.
    # An edition the weekly discovery found keeps its races in the queue after New Year: on
    # 1 Jan 2027 the 843 never-attempted races of 2025 would otherwise have left it unread.
    entries = entries or {}
    for tenant, context in tenants.items():
        m.safe_id(tenant)
        year = int(tenant.rsplit("_", 1)[-1])
        discovered = entries.get("catalog/" + tenant, {}).get("status") == "ok"
        past = year < today.year - 1 and not discovered
        if past and year < FIRST_PAST_YEAR:
            continue
        reason = past_edition_held(tenant, root, known) if past else None
        for cid, name, status in context.get("races", []):
            m.safe_id(cid)
            key = f"utmb/{tenant}/{cid}"
            if status != "FINISHED" or not m.is_running(name, tenant, cid) or key in todo:
                continue
            if reason:
                held[reason] = held.get(reason, 0) + 1
                continue
            todo[key] = {
                "source": "utmb",
                "edition": tenant,
                "race": cid,
                # a past edition of the seed catalog carries no date: the last day of its year
                # bounds it, as for the XML archives (never older than the race)
                "date": context.get("date") or (f"{year:04d}-12-31" if past else None),
                "exists": False,
                "past": past,
            }
    # Previously downloaded XML archives already carry their verified source URL.
    # The recent history also discovers new courses on the old XML platform.
    for event in events.values():
        for history in event.get("history", []):
            base = str(history.get("url") or "").rstrip("/")
            ended = m.day(history.get("endDate") or history.get("startDate"))
            if (
                history.get("year", 0) < today.year - 1
                or "/histo/" not in base
                or (ended and ended > today - timedelta(days=2))
            ):
                continue
            edition = m.safe_id(base.rsplit("/", 1)[-1])
            key = f"livetrail/{edition}/*"
            todo[key] = {
                "source": "livetrail",
                "edition": edition,
                "race": "*",
                "base": base,
                "date": ended.isoformat() if ended else None,
                "exists": False,
            }
    return todo


def never_read(key, todo, entries):
    return not todo[key]["exists"] and not entries.get(key, {}).get("attempted_at")


def select_due(todo, entries, today, maximum, only=(), catch_up=False):
    """Every due race, in the order the batch takes them; the batch stops at ``maximum`` downloads.

    Never-read races of the current and previous year come first, then the never-read past
    editions, newest year first, then races of the last 90 days and retries (oldest attempt,
    most recent race first); two places go to older archives first so they are never starved.
    Out-of-scope and unavailable races do not use a place (``refresh`` counts downloads).
    ``catch_up``: never-read races only (the catch-up nights), no reserve.
    """
    due = [
        (key, item)
        for key, item in todo.items()
        if (not only or key in only)
        and (not catch_up or never_read(key, todo, entries))
        and m.is_due(entries.get(key, {}), m.day(item.get("date")), today)
    ]
    due.sort(
        key=lambda pair: (
            not never_read(pair[0], todo, entries),
            bool(pair[1].get("past")) and never_read(pair[0], todo, entries),
            entries.get(pair[0], {}).get("attempted_at", ""),
            -(m.day(pair[1].get("date")) or date.min).toordinal(),
            pair[0],
        )
    )
    if catch_up:
        return due
    recent, old = [], []
    for pair in due:
        race_date = m.day(pair[1].get("date"))
        (
            recent
            if not pair[1]["exists"] or (race_date and race_date >= today - timedelta(days=90))
            else old
        ).append(pair)
    reserve = min(2, len(old), maximum // 4)
    return old[:reserve] + recent + old[reserve:]


def estimate_requests(item, previous, max_runners):
    """Upper bound of one race's requests without retries: metadata, ranking and track (UTMB
    Live), or course list and ranking (LiveTrail XML), then one per sampled finisher. A
    Sportips race reads its event, races, checkpoints, track and every passing at once: 5."""
    if item["source"] == "sportips":
        return 5
    sample = max(max_runners, len((previous or {}).get("runners", {})))
    return sample + (3 if item["source"] == "utmb" else 2)


def miss(report, entry, key, exc):
    """A 404 is remembered as unavailable (backed off, not a failed run); anything else failed."""
    if entry.get("status") in m.MISSES:
        report["repeated_misses"] += 1
    if isinstance(exc, m.UnavailableError):
        m.mark(entry, "unavailable")
        report["unavailable"].append(key)
        return
    m.mark(entry, "failed")
    report["failed"].append({"item": key, "error": type(exc).__name__, "detail": str(exc)[:180]})


# A race that fails stays out of the corpus (its previous archive, if any, is kept) and comes
# back with the back-off; the run stays complete. When most races fail it is the collection
# itself that is broken (an API change, a block): the run is partial and nothing is evaluated.
# Races that were already missing and miss again say nothing about the collection: left out.
SYSTEMIC_MIN = 4


def systemic(report, examined, retried):
    misses = len(report["failed"]) + len(report["unavailable"]) - report["repeated_misses"]
    return misses >= SYSTEMIC_MIN and misses * 2 > max(examined - retried, 1)


def backlog(todo, entries, today, held=None):
    """What is left, by kind: never attempted (by year), archives due for re-verification (by
    source), the verdicts or misses due again, and the past editions' races held out of the
    queue (by reason, past_edition_held)."""
    result = {"never_attempted": {}, "archives_due": {}, "excluded_due": 0, "unavailable_due": 0,
              "failed_due": 0, "past_editions_held": dict(sorted((held or {}).items()))}
    for key, item in todo.items():
        entry = entries.get(key, {})
        if not m.is_due(entry, m.day(item.get("date")), today):
            continue
        status = entry.get("status")
        if status in ("excluded", "unavailable", "failed"):
            result[status + "_due"] += 1
        elif item["exists"]:
            group = result["archives_due"]
            group[item["source"]] = group.get(item["source"], 0) + 1
        elif not entry:
            race_date = m.day(item.get("date"))
            year = str(race_date.year) if race_date else "undated"
            result["never_attempted"][year] = result["never_attempted"].get(year, 0) + 1
            by_source = result.setdefault("never_attempted_by_source", {})
            by_source[item["source"]] = by_source.get(item["source"], 0) + 1
    result["never_attempted"] = dict(sorted(result["never_attempted"].items()))
    result["never_attempted_by_source"] = dict(sorted(
        result.get("never_attempted_by_source", {}).items()))
    for name in ("never_attempted", "archives_due"):
        result[name]["total"] = sum(result[name].values())
    return result


def by_source(report):
    """The report's outcomes counted per source (utmb, livetrail, sportips)."""
    counts = {}
    for name in ("new", "reverified", "excluded", "unavailable", "failed"):
        for item in report.get(name, []):
            key = item["item"] if isinstance(item, dict) else item
            source = counts.setdefault(key.split("/", 1)[0], {})
            source[name] = source.get(name, 0) + 1
    return dict(sorted(counts.items()))


def refresh(args, client=None, today=None):
    today = today or date.today()
    root = Path(args.root)
    root.mkdir(parents=True, exist_ok=True)
    state_path = root / "maintenance.json"
    state = read_json(state_path, {"version": 1, "entries": {}})
    if state.get("version") != 1:
        raise ValueError("Unsupported collection state version")
    entries = state["entries"]
    catalog_dir = Path(getattr(args, "catalog_dir", m.HERE))
    events = read_json(catalog_dir / "livetrail_events.json", {})
    tenants_path = catalog_dir / "utmb_tenants.json"
    tenants = read_json(tenants_path, {})
    sportips_path = catalog_dir / "sportips_events.json"
    # Sportips is read only when the run asks for it (--sportips): its terms are silent on automated reading, so
    # the workflow keeps it off until the owner has Sportips' agreement (docs/race-data-sources.md)
    sportips = read_json(sportips_path, {}) if getattr(args, "sportips", True) else {}
    catch_up = bool(getattr(args, "catch_up", False)) and not args.only
    held = {}
    report = {
        "started_at": m.utc_now(),
        "scope": args.only or ("catch-up" if catch_up else "scheduled queue"),
        "new": [],
        "reverified": [],
        "updated": [],
        "unchanged": [],
        "excluded": [],
        "unavailable": [],
        "failed": [],
        "repeated_misses": 0,
        "errors": [],
    }
    own_client = client is None
    client = client or m.PublicClient(args.delay, args.max_requests)
    todo, examined, retried = {}, 0, 0
    try:
        if catch_up:  # the catch-up nights read never-read races only: no discovery
            report["catalog_deferred"] = None
        else:
            report["catalog_deferred"] = discover(
                client, events, tenants, entries, today, args.max_editions, report["failed"],
                args.only,
            )
            m.save_json(tenants_path, tenants)
            if sportips and (not args.only or any(k.startswith("sportips/") for k in args.only)):
                discover_sportips(client, sportips, entries, today, report["failed"])
                m.save_json(sportips_path, sportips)
        todo = race_candidates(root, events, tenants, today, entries, held)
        sportips_candidates(todo, sportips)
        for key in args.only:
            if key not in todo:
                raise ValueError(f"Unknown requested race: {key}")
        ordered = select_due(todo, entries, today, args.max_races, args.only, catch_up)
        report["races_deferred"] = 0
        cache = {}
        downloads = examined = retried = 0
        max_examined = EXAMINED_PER_PLACE * args.max_races
        max_requests = getattr(client, "max_requests", None)
        deadline = time.monotonic() + 60 * getattr(args, "max_minutes", DEFAULT_MAX_MINUTES)
        stop = None
        for position, (key, item) in enumerate(ordered):
            if stop is None and downloads >= args.max_races:
                stop = "race_limit"
            elif stop is None and examined >= max_examined:
                stop = "examined_limit"
            elif stop is None and time.monotonic() >= deadline:
                stop = "time_budget"
            if stop:
                report["races_deferred"] += len(ordered) - position
                break
            entry = entries.setdefault(key, {})
            if item["race"] == "*":
                entry["attempted_at"] = m.utc_now()
            try:
                if item["source"] == "livetrail":
                    base = item["base"]
                    if base not in cache:
                        cache[base] = m.xml_courses(client, base)
                    courses = cache[base]
                else:
                    courses = {item["race"]: None}
                if item["race"] != "*":
                    courses = {item["race"]: courses[item["race"]]}
            except m.RequestBudgetError:
                raise
            except Exception as exc:
                miss(report, entry, key, exc)
                m.save_json(state_path, state)
                continue
            finished = True
            for cid, course in courses.items():
                race_key = f"{item['source']}/{item['edition']}/{cid}"
                race_entry = entries.setdefault(race_key, {})
                if item["race"] == "*" and not m.is_due(race_entry, m.day(item.get("date")), today):
                    continue
                path = root / item["source"] / item["edition"] / (m.safe_id(cid) + ".json.gz")
                previous = None
                if path.exists():
                    previous = json.loads(gzip.decompress(path.read_bytes()))
                cost = estimate_requests(item, previous, args.max_runners)
                if downloads >= args.max_races or examined >= max_examined:
                    stop = stop or ("race_limit" if downloads >= args.max_races else "examined_limit")
                elif max_requests is not None and client.requests + cost > max_requests:
                    stop = "request_budget"  # stop cleanly instead of failing half-way through
                if stop:
                    report["races_deferred"] += 1
                    finished = False
                    break
                examined += 1
                retried += race_entry.get("status") in m.MISSES
                try:
                    if item["source"] == "utmb":
                        record = m.collect_json(
                            client, item["edition"], cid, args.max_runners, previous
                        )
                    elif item["source"] == "sportips":
                        record = m.collect_sportips(
                            client, item["edition"], item["base"], cid, args.max_runners,
                            previous,
                        )
                    else:
                        record = m.collect_xml(
                            client,
                            item["edition"],
                            cid,
                            item["base"],
                            course,
                            args.max_runners,
                            previous,
                        )
                    if record is None:
                        report["excluded"].append(race_key)
                    else:
                        downloads += 1
                        changed = m.store_archive(path, record)
                        report["updated" if changed else "unchanged"].append(race_key)
                        report["new" if previous is None else "reverified"].append(race_key)
                        if race_key in todo:
                            todo[race_key]["exists"] = True
                    m.mark(race_entry, "ok" if record else "excluded")
                except m.RequestBudgetError:
                    raise
                except Exception as exc:
                    if not isinstance(exc, m.UnavailableError):
                        downloads += 1  # a download was started: it used its place
                    miss(report, race_entry, race_key, exc)
                    finished = finished and isinstance(exc, m.UnavailableError)
                m.save_json(state_path, state)
            if item["race"] == "*" and finished:
                m.mark(entry, "ok")
            m.save_json(state_path, state)
        report["stopped_by"] = stop or "queue_empty"
    except m.RequestBudgetError:
        report["errors"].append({"item": "collection", "error": "request_budget_reached"})
    except Exception as exc:
        report["errors"].append(
            {"item": "collection", "error": type(exc).__name__, "detail": str(exc)[:180]}
        )
    finally:
        if own_client:
            client.close()
        report.update(
            finished_at=m.utc_now(),
            requests=client.requests,
            corpus_sha256=m.digest_corpus(root),
            archives=len(list(root.glob("*/*/*.json.gz"))),
        )
        report["backlog"] = backlog(todo, entries, today, held)
        report["by_source"] = by_source(report)
        if systemic(report, examined, retried):
            report["errors"].append({"item": "collection", "error": "most_races_failed"})
        elif args.only and report["failed"]:  # a targeted run asked for these very races
            report["errors"].append({"item": "collection", "error": "requested_race_failed"})
        report["status"] = "partial" if report["errors"] else "complete"
        m.save_json(state_path, state)
        m.save_json(Path(args.report), report)
        print(
            json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in report.items()}),
            flush=True,
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(m.REPO / "data/races"))
    parser.add_argument("--catalog-dir", default=str(m.HERE))
    parser.add_argument("--report", default="reports/race-data/collection.json")
    parser.add_argument("--max-races", type=int, default=DEFAULT_MAX_RACES)
    parser.add_argument("--max-editions", type=int, default=120)
    parser.add_argument("--max-runners", type=int, default=200)
    parser.add_argument("--max-requests", type=int, default=12000)
    parser.add_argument("--delay", type=float, default=0.5)
    parser.add_argument("--max-minutes", type=float, default=DEFAULT_MAX_MINUTES)
    parser.add_argument("--only", nargs="*", default=[])
    parser.add_argument("--sportips", action="store_true", help="also read the Sportips seed catalog")
    parser.add_argument(
        "--catch-up",
        action="store_true",
        help="read never-read races only (no discovery, no re-verification); does nothing when "
        "none is left",
    )
    args = parser.parse_args()
    if not (
        1 <= args.max_races <= 60
        and 1 <= args.max_editions <= 300
        and 10 <= args.max_runners <= 2000
        and 0.2 <= args.delay <= 10
        and 1 <= args.max_requests <= 30000
        and 5 <= args.max_minutes <= 170
    ):
        parser.error("Collection limits out of bounds")
    report = refresh(args)
    raise SystemExit(1 if report["errors"] else 0)


if __name__ == "__main__":
    main()
