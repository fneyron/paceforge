"""Refresh failures cannot damage the corpus or approve a worse pacing model."""

import copy
import gzip
import json
import math
import subprocess
from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from scripts.race_data import maintenance as m
from scripts.race_data import refresh, state_store
from scripts.race_data.review_model import review


def race_record():
    points = [
        {
            "pointId": str(i),
            "name": f"CP {i}",
            "distance": km * 1000,
            "altitude": alt,
            "gainElevation": gain,
            "latitude": 45.0,
            "longitude": 6.0,
        }
        for i, km, alt, gain in ((0, 0, 100, 0), (1, 25, 600, 800), (2, 50, 100, 1200))
    ]
    passings = [
        [str(i), f"2026-10-01T{hour}:00:00+00:00", None, 0]
        for i, hour in ((0, "06"), (1, "11"), (2, "16"))
    ]
    return {
        "summary": {
            "tenant": "example_2026",
            "race": "50k",
            "name": "Mountain 50k",
            "date": "2026-10-01",
            "distance_km": 50,
            "elevation_gain": 1200,
        },
        "info": {
            "name": "Mountain 50k",
            "distance": 50,
            "elevationGain": 1200,
            "startDate": "2026-10-01T06:00:00+00:00",
        },
        "points": points,
        "runners": {
            str(i): {"time_s": 36000, "passings": copy.deepcopy(passings)} for i in range(12)
        },
    }


class Source:
    requests = 0

    def __init__(self, missing_bib=None):
        self.record = race_record()
        self.missing_bib = missing_bib
        self.calls = []

    def json(self, url, tenant=None):
        self.requests += 1
        self.calls.append(url)
        record = self.record
        if url.endswith("/event-context"):
            return {"selector": [{"raceId": "50k", "name": "Mountain 50k", "status": "FINISHED"}]}
        if url.endswith("/static"):
            return {"info": record["info"], "points": record["points"]}
        if "/progressive?" in url:
            return {"runners": [{"bib": bib, "isFinisher": True} for bib in record["runners"]]}
        if "/runners/" in url:
            bib = url.split("/runners/")[1].split("?")[0]
            if bib == self.missing_bib:
                return None
            return {
                "resume": {"raceTime": "10:00:00", "info": {"name": "Not retained"}},
                "detail": {
                    "passings": [
                        {"pointId": p[0], "datetimeIn": p[1], "datetimeOut": p[2]}
                        for p in record["runners"][bib]["passings"]
                    ]
                },
            }
        raise AssertionError(url)


def prepare(tmp_path, monkeypatch):
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    (catalog / "utmb_tenants.json").write_text(
        json.dumps({"example_2026": {"races": [["50k", "Mountain 50k", "FINISHED"]]}})
    )
    (catalog / "livetrail_events.json").write_text(
        json.dumps({"example": {"id": "example", "year": 2026, "endDate": "2026-10-01"}})
    )
    monkeypatch.setattr(m, "HERE", catalog)
    root = tmp_path / "races"
    path = root / "utmb/example_2026/50k.json.gz"
    assert m.store_archive(path, race_record())
    args = SimpleNamespace(
        root=str(root),
        report=str(tmp_path / "report.json"),
        max_races=2,
        max_editions=1,
        max_runners=10,
        only=["utmb/example_2026/50k"],
    )
    return path, args


def test_refresh_fetches_existing_runner_times_and_keeps_larger_sample(tmp_path, monkeypatch):
    path, args = prepare(tmp_path, monkeypatch)
    source = Source()
    source.record["runners"]["0"]["passings"][1][1] = "2026-10-01T11:05:00+00:00"
    report = refresh.refresh(args, source, date(2026, 10, 10))
    updated = json.loads(gzip.decompress(path.read_bytes()))
    assert report["status"] == "complete" and len(report["updated"]) == 1
    assert len(updated["runners"]) == 12  # manual limit 10 never cuts an existing sample
    assert updated["runners"]["0"]["passings"][1][1].endswith("11:05:00+00:00")
    assert len([url for url in source.calls if "/runners/" in url]) == 12
    assert "Not retained" not in json.dumps(updated)


def test_partial_download_preserves_archive_and_is_not_stamped_success(tmp_path, monkeypatch):
    path, args = prepare(tmp_path, monkeypatch)
    before = path.read_bytes()
    report = refresh.refresh(args, Source(missing_bib="5"), date(2026, 10, 10))
    assert report["status"] == "partial" and report["errors"]  # a targeted run: its race failed
    assert [f["item"] for f in report["failed"]] == ["utmb/example_2026/50k"]
    assert path.read_bytes() == before
    state = json.loads((path.parents[2] / "maintenance.json").read_text())
    entry = state["entries"]["utmb/example_2026/50k"]
    assert entry["status"] == "failed" and "checked_at" not in entry


def test_missing_finish_or_non_monotonic_timing_cannot_replace_archive(tmp_path):
    path = tmp_path / "utmb/example_2026/50k.json.gz"
    record = race_record()
    m.store_archive(path, record)
    original = path.read_bytes()
    for passings in (
        record["runners"]["0"]["passings"][:-1],
        list(reversed(record["runners"]["0"]["passings"])),
    ):
        bad = copy.deepcopy(record)
        bad["runners"]["0"]["passings"] = passings
        if (
            len(passings) == 3
        ):  # order of API rows is irrelevant; timestamps themselves must be monotonic
            bad["runners"]["0"]["passings"][1][1] = "2026-10-01T18:00:00+00:00"
        with pytest.raises(m.IncompleteDownloadError):
            m.store_archive(path, bad)
        assert path.read_bytes() == original
    assert not list(path.parent.glob("tmp*.json.gz"))


def big_record(size=40):
    record = race_record()
    template = record["runners"]["0"]
    record["runners"] = {str(i): copy.deepcopy(template) for i in range(size)}
    return record


def test_a_few_broken_finishers_are_left_out_not_the_whole_race(tmp_path):
    path = tmp_path / "utmb/example_2026/50k.json.gz"
    record = big_record(40)  # 5 % of 40: two finishers may be left out
    record["runners"]["3"]["passings"][1][1] = "2026-10-01T18:00:00+00:00"  # backwards
    record["runners"]["7"]["passings"] = record["runners"]["7"]["passings"][:-1]  # no finish
    assert m.store_archive(path, copy.deepcopy(record))
    stored = json.loads(gzip.decompress(path.read_bytes()))
    assert len(stored["runners"]) == 38 and not {"3", "7"} & set(stored["runners"])
    assert stored["summary"]["runners_dropped"] == 2 and stored["summary"]["runners_sampled"] == 38
    from scripts.race_data import dataset

    assert len(dataset.load_utmb(path)["runners"]) == 38  # the calibration reader reads them all
    record["runners"]["9"]["passings"][2][1] = "2026-10-01T10:00:00+00:00"  # a third: too many
    before = path.read_bytes()
    with pytest.raises(m.IncompleteDownloadError):
        m.store_archive(path, copy.deepcopy(record))
    assert path.read_bytes() == before


def test_a_finisher_without_timing_is_left_out_within_the_share(tmp_path, monkeypatch):
    path, args = prepare(tmp_path, monkeypatch)
    source = Source(missing_bib="5")
    source.record = big_record(40)
    args.max_runners = 40
    report = refresh.refresh(args, source, date(2026, 10, 10))
    stored = json.loads(gzip.decompress(path.read_bytes()))
    assert report["status"] == "complete" and "5" not in stored["runners"]
    assert len(stored["runners"]) == 39 and stored["summary"]["runners_dropped"] == 1


def test_catalog_follows_calendar_year_and_excludes_unfinished_events():
    events = {
        "new": {"year": 2027, "endDate": "2027-05-20"},
        "done": {"year": 2027, "endDate": "2027-04-01"},
    }
    candidates = refresh.catalog_candidates(events, {"legacy_2024": {}}, date(2027, 5, 1))
    assert "new_2027" not in candidates and "done_2027" in candidates
    assert (
        "legacy_2027" in candidates
        and "legacy_2026" in candidates
        and "legacy_2024" not in candidates
    )


def test_editions_found_by_the_weekly_discovery_stay_queued_after_new_year(tmp_path):
    tenants = {
        "found_2025": {"races": [["50k", "Trail 50k", "FINISHED"]], "date": "2025-06-01"},
        "seed_2024": {"races": [["50k", "Trail 50k", "FINISHED"]]},
    }
    entries = {"catalog/found_2025": {"status": "ok"}, "catalog/seed_2024": {"status": "unavailable"}}
    todo = refresh.race_candidates(tmp_path, {}, tenants, date(2027, 1, 4), entries)
    # the seed's 2024 edition is a past edition now: queued too, dated by its year's last day
    assert set(todo) == {"utmb/found_2025/50k", "utmb/seed_2024/50k"}
    assert not todo["utmb/found_2025/50k"]["past"] and todo["utmb/seed_2024/50k"]["past"]
    assert todo["utmb/seed_2024/50k"]["date"] == "2024-12-31"
    assert set(refresh.race_candidates(tmp_path, {}, tenants, date(2026, 12, 28), entries)) == {
        "utmb/found_2025/50k", "utmb/seed_2024/50k"}


def test_past_editions_come_after_the_recent_never_read_races_newest_year_first(tmp_path):
    today = date(2026, 12, 7)
    tenants = {
        f"trail_{year}": {"races": [["50k", "Trail 50k", "FINISHED"], ["bike", "VTT 50", "FINISHED"]]}
        for year in (2018, 2019, 2021, 2024, 2025, 2026)
    }
    tenants["trail_2026"]["date"] = None  # undated current edition: still before the past ones
    todo = refresh.race_candidates(tmp_path, {}, tenants, today, {"catalog/trail_2025": {"status": "ok"}})
    assert "utmb/trail_2018/50k" not in todo  # before FIRST_PAST_YEAR
    assert not any("/bike" in key for key in todo)
    path = tmp_path / "utmb/trail_2025/old.json.gz"
    path.parent.mkdir(parents=True)
    path.write_bytes(gzip.compress(json.dumps({"summary": {"date": "2025-12-01"}}).encode()))
    todo = refresh.race_candidates(tmp_path, {}, tenants, today, {"catalog/trail_2025": {"status": "ok"}})
    retry = {"status": "failed", "misses": 5, "attempted_at": "2026-08-01T03:30:00+00:00"}
    todo["utmb/trail_2025/retry"] = {"source": "utmb", "edition": "trail_2025", "race": "retry",
                                     "date": "2025-06-01", "exists": False}
    entries = {"utmb/trail_2025/retry": retry}
    ordered = [key for key, _ in refresh.select_due(todo, entries, today, 48)]
    # the old archive keeps its reserved place; then the never-read races of 2025-2026, the past
    # editions newest year first, the retry
    assert ordered == ["utmb/trail_2025/old", "utmb/trail_2025/50k", "utmb/trail_2026/50k",
                       "utmb/trail_2024/50k", "utmb/trail_2021/50k", "utmb/trail_2019/50k",
                       "utmb/trail_2025/retry"]
    # the catch-up nights: never-read races only, no re-verification, no retry
    caught = [key for key, _ in refresh.select_due(todo, entries, today, 48, catch_up=True)]
    assert caught == ordered[1:6]


def test_past_editions_already_in_the_corpus_or_of_livetrail_only_events_are_held(tmp_path):
    known = {"utmb": {"transjeju"}, "livetrail": {"chiltern50", "oldxml"}}
    race = [["100k", "Ultra 100", "FINISHED"]]
    tenants = {"transjeju_2021": {"races": race}, "chiltern50_2022": {"races": race},
               "oldxml_2023": {"races": race}, "brandnew_2020": {"races": race},
               "chiltern50_2026": {"races": race, "date": "2026-07-01"}}
    xml = tmp_path / "livetrail/oldxml_2023/100k.json.gz"
    xml.parent.mkdir(parents=True)
    xml.write_bytes(gzip.compress(json.dumps({"summary": {}, "base": "https://livetrail.net/histo/oldxml_2023",
                                              "runners": {}}).encode()))
    held = {}
    todo = refresh.race_candidates(tmp_path, {}, tenants, date(2026, 12, 7), {}, held, known)
    utmb = {key for key in todo if key.startswith("utmb/")}
    # a known utmb event's past edition follows its side; a new event's goes to the lockbox; the
    # current edition of a LiveTrail-known event is queued as before
    assert utmb == {"utmb/transjeju_2021/100k", "utmb/brandnew_2020/100k", "utmb/chiltern50_2026/100k"}
    assert held == {"xml_archive": 1, "livetrail_event": 1}
    report = refresh.backlog(todo, {}, date(2026, 12, 7), held)
    assert report["past_editions_held"] == {"livetrail_event": 1, "xml_archive": 1}
    assert report["never_attempted"] == {"2020": 1, "2021": 1, "2026": 1, "total": 3}


def test_a_catch_up_night_reads_never_read_races_only_and_costs_nothing_when_none_is_left(
    tmp_path, monkeypatch
):
    scopes = {"a10k": 10, "d50k": 50}
    monkeypatch.setattr(m, "utc_now", lambda: "2026-10-10T03:30:00+00:00")
    report, source = batch(tmp_path, monkeypatch, scopes, catch_up=True)
    assert report["scope"] == "catch-up" and report["catalog_deferred"] is None
    assert not any(url.endswith("/event-context") for url in source.calls)
    assert report["new"] == ["utmb/example_2026/d50k"] and report["excluded"] == ["utmb/example_2026/a10k"]
    report, source = batch(tmp_path, monkeypatch, scopes, catch_up=True, today=date(2026, 10, 17))
    # the 50 km is due for its weekly re-verification, the 10 km verdict is kept: nothing to read
    assert report["requests"] == 0 and source.calls == [] and report["stopped_by"] == "queue_empty"
    assert report["status"] == "complete"
    report, source = batch(tmp_path, monkeypatch, scopes, today=date(2026, 10, 17))
    assert report["reverified"] == ["utmb/example_2026/d50k"]  # the weekly run still re-verifies


def test_final_results_older_than_a_year_are_reverified_yearly(tmp_path):
    today = date(2026, 12, 7)
    checked = {"checked_at": "2026-06-01T03:30:00+00:00"}
    assert m.is_due(checked, date(2026, 3, 1), today)  # under a year old: every 90 days
    assert not m.is_due(checked, date(2024, 10, 1), today)
    assert m.is_due({"checked_at": "2025-12-01"}, date(2024, 10, 1), today)
    record = {"summary": {"name": "x"}, "base": "https://livetrail.net/histo/old_2019", "runners": {}}
    for edition in ("old_2019", "now_2026"):
        path = tmp_path / "livetrail" / edition / "100k.json.gz"
        path.parent.mkdir(parents=True)
        path.write_bytes(gzip.compress(json.dumps(record).encode()))
    todo = refresh.race_candidates(tmp_path, {}, {}, today)
    assert todo["livetrail/old_2019/100k"]["date"] == "2019-12-31"  # an upper bound, never older
    assert todo["livetrail/now_2026/100k"]["date"] is None


def test_recent_results_rechecked_weekly_old_archives_rotate():
    today = date(2026, 10, 10)
    entry = {"checked_at": "2026-10-03T03:30:00+00:00"}
    assert m.is_due(entry, date(2026, 10, 1), today)
    assert not m.is_due(entry, date(2024, 10, 1), today)
    assert not m.is_due({"checked_at": "2026-10-09"}, date(2026, 10, 1), today)
    todo = {f"race{i}": {"exists": True, "date": "2026-10-01"} for i in range(8)}
    todo["old"] = {"exists": True, "date": "2024-10-01"}
    ordered = refresh.select_due(todo, {}, today, 4)
    assert len(ordered) == 9 and "old" in dict(ordered[:4])  # an old archive is never starved


def batch(tmp_path, monkeypatch, scopes, **limits):
    """A catalog of 50 km and 20 km races, one tenant; returns the report of one scheduled run."""
    today = limits.pop("today", date(2026, 10, 10))
    catalog = tmp_path / "catalog"
    catalog.mkdir(parents=True, exist_ok=True)
    races = [[cid, f"Race {cid}", "FINISHED"] for cid in scopes]
    (catalog / "utmb_tenants.json").write_text(json.dumps({"example_2026": {"races": races}}))
    (catalog / "livetrail_events.json").write_text("{}")
    monkeypatch.setattr(m, "HERE", catalog)
    source = Source()
    source.max_requests = limits.pop("max_requests", 12000)
    original = source.json

    def json_for(url, tenant=None):
        if url.endswith("/event-context"):
            if tenant != "example_2026":
                return None
            return {"selector": [{"raceId": c, "name": n, "status": s} for c, n, s in races]}
        answer = original(url, tenant)
        if url.endswith("/static"):
            cid = url.split("/races/")[1].split("/")[0]
            answer = copy.deepcopy(answer)
            answer["info"]["distance"] = scopes[cid]
        return answer

    source.json = json_for
    args = SimpleNamespace(root=str(tmp_path / "races"), report=str(tmp_path / "report.json"),
                           max_races=2, max_editions=5, max_runners=10, only=[])
    for key, value in limits.items():
        setattr(args, key, value)
    return refresh.refresh(args, source, today), source


def test_out_of_scope_races_do_not_use_the_weekly_places(tmp_path, monkeypatch):
    scopes = {"a10k": 10, "b20k": 20, "c25k": 25, "d50k": 50, "e60k": 60, "f70k": 70}
    report, _ = batch(tmp_path, monkeypatch, scopes)
    assert len(report["updated"]) == 2  # the two places go to downloads
    assert sorted(report["excluded"]) == ["utmb/example_2026/a10k", "utmb/example_2026/b20k",
                                          "utmb/example_2026/c25k"]
    assert report["races_deferred"] == 1 and report["stopped_by"] == "race_limit"
    assert report["status"] == "complete"


def test_the_batch_stops_cleanly_before_the_request_cap(tmp_path, monkeypatch):
    # metadata 1 + ranking 1 + 10 finishers per race (estimated 13 with the track): after the
    # first race (12 requests) the second would cross the cap of 24, so it waits for next week
    report, source = batch(tmp_path, monkeypatch, {"d50k": 50, "e60k": 60}, max_requests=24)
    assert report["status"] == "complete" and report["stopped_by"] == "request_budget"
    assert len(report["updated"]) == 1 and report["races_deferred"] == 1
    assert source.requests == 12
    report, _ = batch(tmp_path / "late", monkeypatch, {"d50k": 50}, max_minutes=0)
    assert report["stopped_by"] == "time_budget" and report["races_deferred"] == 1


def test_out_of_scope_verdict_is_remembered_and_misses_back_off():
    today = date(2026, 12, 7)
    recent = date(2026, 11, 20)
    excluded = {"status": "excluded", "checked_at": "2026-11-30T03:30:00+00:00"}
    assert not m.is_due(excluded, recent, today)  # no longer weekly while the race is recent
    assert not m.is_due(excluded | {"checked_at": "2026-01-01"}, recent, today)
    assert m.is_due(excluded | {"checked_at": "2025-12-01"}, recent, today)  # re-read after a year
    entry = {}
    gaps = []
    for _ in range(7):
        m.mark(entry, "unavailable", "2026-12-07T03:30:00+00:00")
        gaps.append(m.interval_days(entry, recent, today))
    assert gaps == [6, 13, 27, 55, 90, 90, 90] and entry["misses"] == 7
    assert "checked_at" not in entry  # a miss is not a verification
    assert not m.is_due(entry, recent, date(2027, 3, 6)) and m.is_due(entry, recent, date(2027, 3, 7))
    m.mark(entry, "failed", "2027-03-08T03:30:00+00:00")
    assert entry["misses"] == 8  # unavailable then failed: still consecutive misses
    m.mark(entry, "ok", "2027-03-15T03:30:00+00:00")
    assert "misses" not in entry and entry["checked_at"].startswith("2027-03-15")
    m.mark(entry, "failed", "2027-03-22T03:30:00+00:00")
    assert entry["misses"] == 1 and m.interval_days(entry, recent, today) == 6


def test_a_race_the_source_does_not_serve_is_unavailable_not_a_failed_run(tmp_path, monkeypatch):
    path, args = prepare(tmp_path, monkeypatch)
    before = path.read_bytes()
    source = Source()
    original = source.json
    source.json = lambda url, tenant=None: None if url.endswith("/static") else original(url, tenant)
    report = refresh.refresh(args, source, date(2026, 10, 10))
    assert report["status"] == "complete" and not report["errors"]
    assert report["unavailable"] == ["utmb/example_2026/50k"] and path.read_bytes() == before
    state = json.loads((path.parents[2] / "maintenance.json").read_text())
    entry = state["entries"]["utmb/example_2026/50k"]
    assert entry["status"] == "unavailable" and entry["misses"] == 1 and "checked_at" not in entry


def test_a_failed_race_stays_out_without_making_the_scheduled_run_partial(tmp_path, monkeypatch):
    scopes = {"a10k": 10, "d50k": 50, "e60k": 60}
    source_json = Source.json

    def broken(self, url, tenant=None):  # every finisher of the 50 km lacks timing
        if "/races/" in url:
            self.race = url.split("/races/")[1].split("/")[0]
        if "/runners/" in url and getattr(self, "race", None) == "d50k":
            return None
        return source_json(self, url, tenant)

    monkeypatch.setattr(Source, "json", broken)
    report, _ = batch(tmp_path, monkeypatch, scopes, max_races=1)
    assert report["status"] == "complete" and not report["errors"]  # the evaluation may run
    assert [f["item"] for f in report["failed"]] == ["utmb/example_2026/d50k"]
    assert report["excluded"] == ["utmb/example_2026/a10k"] and report["new"] == []
    assert report["backlog"]["never_attempted"] == {"undated": 1, "total": 1}  # e60k waits
    assert report["backlog"]["failed_due"] == 0  # backed off
    assert not (tmp_path / "races/utmb/example_2026/d50k.json.gz").exists()
    report, _ = batch(tmp_path / "next", monkeypatch, {"e60k": 60})
    assert report["new"] == ["utmb/example_2026/e60k"] and report["reverified"] == []


def test_most_races_failing_is_a_broken_collection(tmp_path, monkeypatch):
    monkeypatch.setattr(Source, "json", lambda self, url, tenant=None: (
        {"selector": [{"raceId": c, "name": c, "status": "FINISHED"} for c in "abcde"]}
        if url.endswith("/event-context") and tenant == "example_2026" else {}))
    monkeypatch.setattr(m, "utc_now", lambda: "2026-10-10T03:30:00+00:00")
    report, _ = batch(tmp_path, monkeypatch, dict.fromkeys("abcde", 50), max_races=5)
    assert len(report["failed"]) == 5 and report["status"] == "partial"
    assert report["errors"] == [{"item": "collection", "error": "most_races_failed"}]
    # the same five failing again when their back-off ends say nothing new: the run is complete
    monkeypatch.setattr(m, "utc_now", lambda: "2026-10-17T03:30:00+00:00")
    report, _ = batch(tmp_path, monkeypatch, dict.fromkeys("abcde", 50), max_races=5,
                      today=date(2026, 10, 17))
    assert len(report["failed"]) == 5 and report["repeated_misses"] == 5
    assert report["status"] == "complete"


def test_http_retry_is_bounded_and_respects_request_budget(monkeypatch):
    monkeypatch.setattr(m.time, "sleep", lambda _: None)
    client = m.PublicClient(max_requests=2)
    client.client.close()
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": "1"})

    client.client = httpx.Client(transport=httpx.MockTransport(handle))
    with pytest.raises(m.RequestBudgetError):
        client.get("https://utmblive-api.utmb.world/event-context")
    assert len(calls) == 2
    client.close()


def good_candidate():
    rows = {f"race{i}": {"current": 20.0, "fit": 19.0} for i in range(20)}
    buckets = {str(i): {"current": 20.0, "fit": 19.0} for i in range(4)}
    return {
        "train_events": [f"train{i}" for i in range(8)],
        "test_events": [f"test{i}" for i in range(4)],
        "selected": {"model": "fit_hours"},
        "validation": {
            "held_out_races": 20,
            "held_out_runners": 1500,
            # the primary metric (mean |ln(predicted / actual)| x 100) with its event-bootstrap CI, per band
            "primary": {"current": 4.5, "fit": 4.3, "diff": -0.2, "ci95": [-0.3, -0.1],
                        "by_band": {str(i): {"current": 4.5, "fit": 4.3} for i in range(4)}},
            "mean_abs_gap": {"current": 20.0, "fit": 19.0},
            "by_group": copy.deepcopy(buckets),
            "by_band": copy.deepcopy(buckets),
            "per_race": rows,
            "guards": {
                f"utmb/transjeju_{year}/100m": {"current": 10.0, "fit_hours": 9.0}
                for year in (2025, 2026)
            },
            "livetrail": {
                "courses_scored": 30,
                "mean_abs_gap": {"current": 20.0, "fit_hours": 19.0},
            },
        },
    }


def test_eligible_candidate_still_requires_production_validation():
    result = review(good_candidate())
    assert result["status"] == "eligible_for_review" and result["failed_checks"] == []
    assert result["published"] is False and result["production_path_verified"] is False


@pytest.mark.parametrize(
    "change", ["gain_inside_the_noise", "band_regression", "nan", "inconsistent_ci", "leakage", "missing_band",
               "missing_primary"]
)
def test_quality_gate_rejects_bad_or_incomplete_evidence(change):
    candidate = good_candidate()
    data = candidate["validation"]
    primary = data["primary"]
    if change == "gain_inside_the_noise":  # the event-bootstrap CI reaches 0
        primary.update(diff=-0.1, ci95=[-0.25, 0.02])
    elif change == "band_regression":  # one band worse by more than 2 % on the primary metric
        primary["by_band"]["0"]["fit"] = 4.6
    elif change == "nan":
        primary["fit"] = float("nan")
    elif change == "inconsistent_ci":
        primary["ci95"] = [-0.1, -0.05]
    elif change == "leakage":
        candidate["test_events"][0] = "train0"
    elif change == "missing_band":
        primary["by_band"].pop("0")
    else:
        data.pop("primary")
    assert review(candidate)["status"] == "rejected"


def test_per_race_results_and_the_guards_are_diagnostics_not_vetoes():
    candidate = good_candidate()
    data = candidate["validation"]
    data["guards"] = {}
    data["per_race"]["race0"]["fit"] = 30.0  # one race much worse
    data["mean_abs_gap"]["fit"] = 20.5  # minutes worse, the scale-free primary metric better
    result = review(candidate)
    assert result["status"] == "eligible_for_review" and result["failed_checks"] == []
    flagged = {d["name"] for d in result["diagnostics"] if not d["ok"]}
    assert {"races_worse", "minutes", "guard:utmb/transjeju_2025/100m"} <= flagged
    # and a band within 2 % is no regression
    data["primary"]["by_band"]["0"]["fit"] = 4.59
    assert review(candidate)["status"] == "eligible_for_review"


def test_persistent_branch_roundtrip_does_not_change_application(tmp_path, monkeypatch):
    bare, repo = tmp_path / "remote.git", tmp_path / "repo"
    subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    monkeypatch.chdir(repo)
    state_store.git("config", "user.email", "test@example.com")
    state_store.git("config", "user.name", "Test")
    state_store.git("remote", "add", "origin", str(bare))
    (repo / "app.py").write_text("application stays here")
    archive = repo / "data/races/utmb/example_2026/race.json.gz"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"original")
    state_store.git("add", ".")
    state_store.git("commit", "-m", "seed")
    state_store.git("push", "origin", "main")
    original_main = state_store.git("rev-parse", "HEAD")
    archive.write_bytes(b"updated")
    saved = state_store.save()
    assert saved != original_main and state_store.git("rev-parse", "HEAD") == original_main
    assert "app.py" not in state_store.git("ls-tree", "--name-only", saved)
    archive.write_bytes(b"local stale copy")
    (repo / "app.py").write_text("unrelated local edit")
    state_store.restore()
    assert archive.read_bytes() == b"updated"
    assert (repo / "app.py").read_text() == "unrelated local edit"
    archive.write_bytes(b"second update")
    next_commit = state_store.save()
    assert state_store.git("rev-parse", next_commit + "^") == saved


def test_the_lockbox_holds_the_events_first_collected_after_the_baseline():
    """fit_model.py SPLIT: an event the corpus of 2026-10-05 did not hold is in neither train nor test (scored
    once per release by lockbox.py); a new edition of a known event follows its event's side."""
    from pathlib import Path

    from scripts.race_data import dataset

    known = dataset.known_events(Path("scripts/race_data/lockbox_baseline.json"))
    assert known and "transjeju" in known["utmb"] and "utmb" in known["utmb"] and len(known["livetrail"]) > 100
    assert not dataset.in_lockbox({"event": "transjeju", "source": "utmb"}, known)  # its 2027 edition too
    assert dataset.in_lockbox({"event": "newrace", "source": "utmb"}, known)
    assert dataset.in_lockbox({"event": "transjeju", "source": "livetrail"}, known)  # per source
    assert dataset.known_events(Path("missing.json")) is None
    assert not dataset.in_lockbox({"event": "newrace"}, None)  # no baseline: no lockbox


def test_the_level_benchmark_checks_strong_runners_apart(tmp_path):
    """The finish-time benchmark by UTMB index band too, with the exponent fitted in each band and its
    leave-one-event-out CI: the law must not fit strong runners worse than the others."""
    np = pytest.importorskip("numpy")
    from scripts.race_data import level_benchmark as lb

    rng = np.random.default_rng(3)
    for e in range(6):
        for name, km, dp in (("50K", 50.0, 2500), ("100K", 100.0, 5000), ("100M", 165.0, 9000)):
            runners = {}
            for j, i in enumerate(rng.integers(420, 880, 60)):
                hours = math.exp(-3.9 + 1.25 * math.log(km + dp / 100) - 0.9 * math.log(i / 600) + rng.normal(0, 0.05))
                runners[str(j)] = {"index": int(i), "time_s": int(hours * 3600)}
            folder = tmp_path / "utmb" / f"event{e}_2025"
            folder.mkdir(parents=True, exist_ok=True)
            doc = {"summary": {"name": name}, "info": {"elevationGain": dp},
                   "points": [{"distance": 0}, {"distance": km * 1000}], "runners": runners}
            (folder / f"{name.lower()}.json.gz").write_bytes(gzip.compress(json.dumps(doc).encode()))
    baseline = tmp_path / "baseline.json"  # event5 first collected after the baseline: the lockbox
    baseline.write_text(json.dumps({"events": {"utmb": [f"event{e}" for e in range(5)]}}))
    out = lb.benchmark(tmp_path, baseline=baseline)
    assert out["events"] == 5 and out["finishers"] == 5 * 3 * 60  # the lockbox's event never read
    assert set(out["by_level"]) == {"index 0-550", "index 550-650", "index 650-750", "index 750+"}
    assert set(out["k_by_level"]) == set(out["by_level"])
    for row in out["k_by_level"].values():  # the exponent the data were made with, in every band
        assert row["ci95"][0] <= row["k"] <= row["ci95"][1] and abs(row["k"] - 1.25) < 0.05
    box = lb.lockbox_level(tmp_path, baseline=baseline)  # scored apart, once per release by lockbox.py
    assert box["events"] == ["event5"] and box["finishers"] == 3 * 60 and box["mae_pct"] < 10
    assert 0 <= box["coverage_pct"] <= 100
