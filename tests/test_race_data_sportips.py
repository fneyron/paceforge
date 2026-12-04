"""Sportips results: discovered, converted to the utmb record shape, read by the calibration reader,
kept in the lockbox. Recorded answers of the public API (Ultra Trail des Troupes de Marine 2026,
58.8 km), trimmed to 15 finishers and two runners who did not finish, without any name."""

import gzip
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from scripts.race_data import collect_sportips as sp
from scripts.race_data import dataset, refresh, state_store
from scripts.race_data import maintenance as m

FIXTURES = Path(__file__).parent / "fixtures" / "sportips"
TODAY = date(2026, 12, 7)


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


class Source:
    """The public API as recorded; counts requests like the polite client."""

    def __init__(self, event=True):
        self.requests, self.max_requests, self.calls = 0, 12000, []
        self.event = event

    def json(self, url, tenant=None):
        self.requests += 1
        self.calls.append(("GET", url))
        if url.startswith(sp.API + "/event/get.php?base="):
            return fixture("event.json") if self.event else {"success": False, "data": None}
        raise AssertionError(url)

    def post_json(self, url, body):
        self.requests += 1
        self.calls.append(("POST", url))
        if url == sp.API + "/races/get.php":
            assert body["event_id"] == 104
            return fixture("races.json")
        if url == sp.API + "/runners/checkpoints/get.php":
            assert body["id_race"] == 541
            return fixture("passings.json")
        if url == sp.API + "/checkpoints/get.php":
            return fixture("checkpoints.json")
        raise AssertionError(url)

    def get(self, url, tenant=None):
        self.requests += 1
        self.calls.append(("GET", url))
        assert url.endswith(".gpx")
        return SimpleNamespace(text=(FIXTURES / "track.gpx").read_text())

    def close(self):
        pass


def run(tmp_path, source, **limits):
    catalog = tmp_path / "catalog"
    catalog.mkdir(exist_ok=True)
    for name in ("utmb_tenants.json", "livetrail_events.json"):
        (catalog / name).write_text("{}")
    if not (catalog / "sportips_events.json").exists():
        (catalog / "sportips_events.json").write_text(json.dumps({"UTTDM26": {}}))
    args = SimpleNamespace(root=str(tmp_path / "races"), report=str(tmp_path / "report.json"),
                           catalog_dir=str(catalog), max_races=5, max_editions=5, max_runners=200,
                           only=[], max_minutes=20)
    for key, value in limits.items():
        setattr(args, key, value)
    return refresh.refresh(args, source, limits.pop("today", TODAY))


def test_a_sportips_race_is_collected_validated_and_read_like_a_utmb_race(tmp_path):
    source = Source()
    report = run(tmp_path, source)
    assert report["status"] == "complete" and not report["failed"]
    # the relay and the 24 km are out of scope from the catalog alone: never read, no request
    assert report["new"] == ["sportips/uttdm_2026/541"] and report["excluded"] == []
    assert report["by_source"] == {"sportips": {"new": 1}}
    # discovery (event + races), then event + races + checkpoints + track + every passing at once
    assert source.requests == 2 + 5 <= 2 + refresh.estimate_requests({"source": "sportips"}, None, 200)
    path = tmp_path / "races/sportips/uttdm_2026/541.json.gz"
    record = json.loads(gzip.decompress(path.read_bytes()))
    text = json.dumps(record, ensure_ascii=False)
    assert "runner_name" not in text and "firstname" not in text and "club" not in text
    assert record["summary"]["finishers"] == 15 and record["summary"]["runners_sampled"] == 15
    points = record["points"]
    # start, four aid stations, finish; the start-area "presence" check is not a course point
    assert [p["distance"] for p in points] == [0, 15500, 27800, 35700, 49200, 58710]
    gains = [p["gainElevation"] for p in points]
    assert gains[0] == 0 and gains == sorted(gains) and 1000 < gains[-1] <= 1757
    assert all(p["altitude"] is not None for p in points)
    race = dataset.load_utmb(path)  # the calibration reader
    assert race["id"] == "sportips/uttdm_2026/541" and race["source"] == "sportips"
    assert race["has_track"] and race["surface"] is None  # a GPX carries no terrain class
    assert len(race["runners"]) == 15 and race["start"].startswith("2026-11-21T09:59:02+01:00")
    first = min(race["runners"], key=lambda r: r["time_s"])
    assert first["arr"][0] == 0 and first["arr"][-1] == first["time_s"] == 21021
    catalog = json.loads((tmp_path / "catalog/sportips_events.json").read_text())
    assert catalog["UTTDM26"]["edition"] == "uttdm_2026" and catalog["UTTDM26"]["id"] == 104
    assert report["backlog"]["never_attempted_by_source"] == {}


def test_a_new_source_lands_in_the_lockbox_never_in_the_fit_or_its_validation():
    """The lockbox rule is per source and the baseline holds only utmb and livetrail: every Sportips
    event is absent from it, so in the reserve, even one whose name a known event shares."""
    known = dataset.known_events(Path("scripts/race_data/lockbox_baseline.json"))
    assert set(known) == {"utmb", "livetrail"}
    for event in ("uttdm", "transjeju", "saintelyon"):
        assert dataset.in_lockbox({"event": event, "source": "sportips"}, known)


def test_the_split_keeps_a_new_source_out_of_train_and_test():
    pytest.importorskip("numpy")  # fit_model's own imports
    from scripts.race_data import fit_model as fm

    races = [{"event": "uttdm", "source": "sportips"}, {"event": "transjeju", "source": "utmb"},
             {"event": "lavaredo", "source": "utmb"}]
    train, test, _ = fm.split(races)
    assert {r["event"] for r in train} == {"lavaredo"} and {r["event"] for r in test} == {"transjeju"}
    assert fm.lockbox(races) == [races[0]]


def test_the_fit_inputs_still_read_only_utmb_and_livetrail():
    import inspect

    from scripts.race_data import level_benchmark

    assert dataset.races.__defaults__ == (("utmb", "livetrail"),)
    assert '(root / "utmb")' in inspect.getsource(level_benchmark)


def test_an_event_sportips_does_not_serve_is_backed_off(tmp_path):
    report = run(tmp_path, Source(event=False))
    state = json.loads((tmp_path / "races/maintenance.json").read_text())["entries"]
    assert state["catalog/sportips/UTTDM26"]["status"] == "unavailable"
    assert report["new"] == [] and report["status"] == "complete"


def test_scope_and_editions():
    races = {r["id"]: r for r in fixture("races.json")["data"]}
    assert sp.in_scope(races[541], "uttdm_2026")
    assert not sp.in_scope(races[541] | {"loop_number": 3}, "uttdm_2026")  # a lap race
    assert not sp.in_scope(races[540], "uttdm_2026")  # relay
    assert not sp.in_scope(races[542], "uttdm_2026")  # 24 km
    assert sp.edition_of("UTTDM26", "2026-11-21") == "uttdm_2026"
    assert sp.edition_of("DUOT26_3", "2026-05-01") == "duot3_2026"
    with pytest.raises(sp.SportipsError):
        sp.edition_of("UTTDM26", None)


def test_only_sportips_hosts_and_plain_gpx_are_read():
    assert sp.check_url("https://admin.sportips.fr/uploads/race/1/t.gpx")
    for url in ("http://inscription.sportips.fr/x.gpx", "https://example.org/x.gpx"):
        with pytest.raises(sp.SportipsError):
            sp.check_url(url)
    with pytest.raises(sp.SportipsError):
        sp.parse_gpx('<?xml version="1.0"?><!DOCTYPE gpx [<!ENTITY a "b">]><gpx/>')
    track = sp.parse_gpx((FIXTURES / "track.gpx").read_text())
    assert len(track) > 100 and track[0][0] == 0 and 55000 < track[-1][0] < 59500
    assert all(p[4] is None for p in track)


def test_the_polite_client_reads_public_post_endpoints_with_the_same_rules(monkeypatch):
    monkeypatch.setattr(m.time, "sleep", lambda _: None)
    client = m.PublicClient(max_requests=3)
    client.client.close()
    seen = []

    def handle(request):
        seen.append((request.method, json.loads(request.content)))
        if len(seen) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"success": True, "data": []})

    client.client = httpx.Client(transport=httpx.MockTransport(handle))
    assert client.post_json(sp.API + "/races/get.php", {"event_id": 1}) == {"success": True, "data": []}
    assert seen == [("POST", {"event_id": 1})] * 2 and client.requests == 2
    client.close()


def test_the_sportips_catalog_persists_with_the_corpus():
    assert "scripts/race_data/sportips_events.json" in state_store.PATHS
    seeds = json.loads(Path("scripts/race_data/sportips_events.json").read_text())
    assert seeds and all(m.safe_id(base) for base in seeds)


def test_sportips_is_read_only_when_the_run_asks_for_it(tmp_path):
    """The workflow keeps Sportips off until its agreement is on file: without --sportips, no request, no archive."""
    source = Source()
    report = run(tmp_path, source, sportips=False)
    assert report["status"] == "complete" and report["new"] == [] and source.requests == 0
    assert not (tmp_path / "races/sportips").exists()
    assert 'add_argument("--sportips", action="store_true"' in Path(refresh.__file__).read_text()  # off by default
    workflow = (Path(__file__).parents[1] / ".github/workflows/race-data.yml").read_text()
    assert "SPORTIPS: 'false'" in workflow and '[ "$SPORTIPS" = true ] && extra+=(--sportips)' in workflow
