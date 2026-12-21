"""Public pages: landing (/, /landing) and /methode.

The figures come from app/data/model_stats.json through app.services.model_stats;
nothing on these pages may promise AI or bike features. One exception since the owner's decision of 4 Dec 2026
(docs/decisions.md): the privacy policy names the AI that adjusts a plan — its « IA » section, the provider —, and
only while that feature exists; never an « coach IA », never a model's name, and never on the marketing pages.
"""

import json
import re

import pytest
from httpx import AsyncClient

from app.dependencies import get_optional_user
from app.services import model_stats
from app.services.model_stats import NNBSP, fmt_date, fmt_dec, fmt_int, load_model_stats

FAKE = {
    "updated": "2026-03-07",
    "dataset": {
        "races": 1234,
        "events": 456,
        "finisher_results": 98765,
        "checkpoint_passages": 2345678,
        "sources": {"utmb_live": 234, "livetrail": 1000},
    },
    "fit": {
        "races": 131, "finisher_results": 23456, "train_races": 84, "train_finisher_results": 15432,
        "note": "curve fitted on UTMB Live races 50-170 km with a GPS track",
    },
    "validation": {
        "held_out_races": 47,
        "held_out_events": 7,
        "mean_abs_gap_min_before": 30.8,
        "mean_abs_gap_min_after": 17.4,
        "races_improved": 39,
    },
}

PUBLIC_PATHS = ("/", "/landing", "/methode")


@pytest.fixture
def stats_file(tmp_path, monkeypatch):
    """Point the loader at a temporary stats file; returns a writer."""
    path = tmp_path / "model_stats.json"
    monkeypatch.setattr(model_stats, "STATS_PATH", path)

    def write(data):
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    return write


def test_french_number_formatting():
    assert fmt_int(995) == "995"
    assert fmt_int(119512) == f"119{NNBSP}512"
    assert fmt_int(1175720) == f"1{NNBSP}175{NNBSP}720"
    assert fmt_dec(21.5) == "21,5"
    assert fmt_dec(25.0) == "25"
    assert fmt_date("2026-10-04") == "4 octobre 2026"
    assert fmt_int(None) == "" and fmt_dec("x") == "" and fmt_date("bad") == ""


def test_loader_reads_the_real_file():
    raw = json.loads(model_stats.STATS_PATH.read_text(encoding="utf-8"))
    s = load_model_stats()
    assert s["dataset"]["races"] == fmt_int(raw["dataset"]["races"])
    assert s["dataset"]["finisher_results"] == fmt_int(raw["dataset"]["finisher_results"])
    assert s["validation"]["gap_after"] == fmt_dec(raw["validation"]["mean_abs_gap_min_after"])
    assert s["has_dataset"] and s["has_validation"]


def test_loader_missing_file_gives_empty_values(stats_file, tmp_path, monkeypatch):
    monkeypatch.setattr(model_stats, "STATS_PATH", tmp_path / "absent.json")
    s = load_model_stats()
    assert s["dataset"]["races"] == "" and s["validation"]["gap_after"] == ""
    assert not s["has_dataset"] and not s["has_validation"]
    assert s["validation"]["transjeju_2026"] is None


def test_loader_broken_file_gives_empty_values(stats_file):
    path = stats_file(FAKE)
    path.write_text("{not json", encoding="utf-8")
    s = load_model_stats()
    assert not s["has_dataset"]


def test_loader_picks_up_a_refresh(stats_file):
    path = stats_file(FAKE)
    assert load_model_stats()["dataset"]["races"] == f"1{NNBSP}234"
    data = json.loads(json.dumps(FAKE))
    data["dataset"]["races"] = 1300
    path.write_text(json.dumps(data), encoding="utf-8")
    import os

    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    assert load_model_stats()["dataset"]["races"] == f"1{NNBSP}300"


@pytest.mark.asyncio
async def test_landing_renders_real_numbers(client: AsyncClient):
    raw = json.loads(model_stats.STATS_PATH.read_text(encoding="utf-8"))
    r = await client.get("/")
    assert r.status_code == 200
    html = r.text
    assert "Ta forme et tes courses" in html  # 2026-10-09: the whole product, every watch
    assert "Crée ton compte" in html and "sans Strava et sans montre connectée" in html
    assert fmt_int(raw["dataset"]["races"]) in html
    assert fmt_int(raw["dataset"]["finisher_results"]) in html
    assert fmt_dec(raw["validation"]["mean_abs_gap_min_after"]) + "&nbsp;min" in html
    assert 'href="/methode"' in html


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/", "/landing"])
async def test_landing_numbers_come_from_the_json(client: AsyncClient, stats_file, path):
    stats_file(FAKE)
    html = (await client.get(path)).text
    for expected in (
        f"1{NNBSP}234",               # dataset.races
        f"98{NNBSP}765",              # dataset.finisher_results
        "17,4&nbsp;min",              # validation.mean_abs_gap_min_after
        "sur 47 courses de test",  # validation.held_out_races
    ):
        assert expected in html, expected
    # each number once: the passages count, the training base and the file's date live on /methode only (the km
    # range is the landing's one limit since 4 Dec. 2026)
    for gone in (f"2{NNBSP}345{NNBSP}678", f"15{NNBSP}432", ">84<", "7 mars 2026"):
        assert gone not in html, gone
    assert html.count(f"98{NNBSP}765") == 1 and html.count(f"1{NNBSP}234") == 1
    # fit.races / fit.finisher_results count the test races too: never shown as the training base
    assert f"23{NNBSP}456" not in html and ">131<" not in html
    # the real numbers are not hard-coded in the template (the assets' build hash, ?v=…, aside: any digits)
    text = re.sub(r"\?v=[0-9a-f]+", "", html)
    assert "995" not in text and f"119{NNBSP}512" not in text and "21,5" not in text
    assert "de 50 à 170&nbsp;km" in html and html.count("de 50 à 170&nbsp;km") == 1


@pytest.mark.asyncio
async def test_methode_numbers_come_from_the_json(client: AsyncClient, stats_file):
    stats_file(FAKE)
    r = await client.get("/methode")
    assert r.status_code == 200
    html = r.text
    assert "Comment PaceForge estime ton temps" in html
    for expected in (
        f"1{NNBSP}234", "456 événements", f"98{NNBSP}765", f"2{NNBSP}345{NNBSP}678",
        ">234<", f">1{NNBSP}000<",            # sources
        ">84<", f">15{NNBSP}432<",             # fit (training races only)
        ">7<", ">47<",                         # held-out events / races
        "30,8&nbsp;min", "17,4&nbsp;min", ">39<",
        "de 50 à 170&nbsp;km",
    ):
        assert expected in html, expected
    assert "data-transjeju" not in html
    assert ">131<" not in html and f"23{NNBSP}456" not in html
    text = re.sub(r"\?v=[0-9a-f]+", "", html)  # the assets' build hash: any digits
    assert "995" not in text and "21,5" not in text
    # the held-out events were looked at while some settings were chosen: never « jamais vues »
    assert "sur lesquelles la courbe n'est pas ajustée" in html and "un peu optimiste" in html
    assert "jamais vues" not in html


@pytest.mark.asyncio
async def test_methode_shows_transjeju_only_with_an_all_finishers_gap(client: AsyncClient, stats_file):
    data = json.loads(json.dumps(FAKE))
    data["validation"]["transjeju_2026"] = {"bib": "10", "mean_abs_gap_min": 9.9}  # one runner
    stats_file(data)
    html = (await client.get("/methode")).text
    assert "data-transjeju" not in html and "9,9" not in html

    data["validation"]["transjeju_2026"]["all_finishers_mean_abs_gap_min"] = 30.1
    data["validation"]["transjeju_2026"]["finisher_results"] = 364
    stats_file(data)
    html = (await client.get("/methode")).text
    assert "data-transjeju" in html
    assert "Trans Jeju 2026" in html and "30,1&nbsp;min" in html and "364 finishers" in html
    assert "9,9" not in html


# Shape written by the refit scripts (scripts/race_data): mean_abs_gap_min_before
# equals _after (both = the app as it ships), the previous version is legacy_*,
# the training split only sits in the fit note, Trans Jeju carries one bib's gap.
REFIT_SHAPE = {
    "updated": "2026-10-04",
    "dataset": {
        "races": 782, "events": 165, "finisher_results": 106587, "checkpoint_passages": 927165,
        "sources": {"utmb_live": 169, "livetrail": 613},
    },
    "fit": {
        "races": 115, "finisher_results": 21400,
        "note": "fitted on UTMB Live races 40-180 km with a GPS track (train events: 71 races, 12464 finishers)."
                " Refit on 121 races (train events 74 races, 29596 finishers): not adopted",
    },
    "validation": {
        "held_out_races": 47, "held_out_events": 6,
        "mean_abs_gap_min_before": 18.61, "mean_abs_gap_min_after": 18.61, "races_improved": 0,
        "legacy_mean_abs_gap_min": 21.92, "races_improved_vs_legacy": 42,
        "transjeju_2026": {"bib": "10", "mean_abs_gap_min": 9.9, "all_finishers_mean_abs_gap_min": 30.1},
    },
}


def test_loader_reads_the_refit_shape(stats_file):
    stats_file(REFIT_SHAPE)
    s = load_model_stats()
    assert s["fit"]["train_races"] == "71" and s["fit"]["train_finisher_results"] == f"12{NNBSP}464"
    v = s["validation"]
    assert v["gap_before"] == "21,9" and v["gap_after"] == "18,6" and v["races_improved"] == "42"
    assert v["bar_before_pct"] == 100 and v["bar_after_pct"] == 85
    assert v["transjeju_2026"] == {"gap_after": "30,1", "finishers": ""}


def test_loader_hides_an_empty_comparison(stats_file):
    data = json.loads(json.dumps(REFIT_SHAPE))
    for k in ("legacy_mean_abs_gap_min", "races_improved_vs_legacy"):
        del data["validation"][k]
    stats_file(data)
    v = load_model_stats()["validation"]
    assert v["gap_before"] == "" and v["races_improved"] == "" and v["gap_after"] == "18,6"


@pytest.mark.asyncio
async def test_methode_with_the_refit_shape(client: AsyncClient, stats_file):
    stats_file(REFIT_SHAPE)
    html = (await client.get("/methode")).text
    text = re.sub(r"[ \t\r\n]+", " ", re.sub(r"<[^>]+>", " ", html))
    assert "Version précédente de PaceForge 21,9&nbsp;min" in text
    assert "Modèle actuel 18,6&nbsp;min" in text
    assert "fait mieux sur 42 courses sur 47" in text
    assert "réglée sur 71 courses UTMB Live qui ont une trace GPS" in text and f"12{NNBSP}464 finishers" in text
    assert text.count("de 40 à 180&nbsp;km") == 1  # the km range once, in the limits
    assert "30,1&nbsp;min" in text and "9,9" not in text

    data = json.loads(json.dumps(REFIT_SHAPE))
    for k in ("legacy_mean_abs_gap_min", "races_improved_vs_legacy"):
        del data["validation"][k]
    stats_file(data)
    text = re.sub(r"[ \t\r\n]+", " ", re.sub(r"<[^>]+>", " ", (await client.get("/methode")).text))
    assert "Version précédente" not in text and "fait mieux sur" not in text
    assert "Modèle actuel 18,6&nbsp;min" in text


@pytest.mark.asyncio
async def test_landing_has_no_training_split_teaser(client: AsyncClient, stats_file):
    """The training split lives on /methode: the landing shows the band's numbers once."""
    stats_file(REFIT_SHAPE)
    text = re.sub(r"[ \t\r\n]+", " ", re.sub(r"<[^>]+>", " ", (await client.get("/")).text))
    assert f"12{NNBSP}464" not in text and "D'où viennent" not in text and "D&#39;où viennent" not in text
    assert f"21{NNBSP}400" not in text and "115 courses" not in text


@pytest.mark.asyncio
async def test_landing_meta_makes_no_dataset_claim(client: AsyncClient, stats_file):
    stats_file(REFIT_SHAPE)
    html = (await client.get("/")).text
    meta = " ".join(re.findall(r'<meta[^>]+content="([^"]*)"', html))
    assert "782" not in meta and "de vraies courses" in meta


@pytest.mark.asyncio
async def test_og_url_follows_the_page(client: AsyncClient):
    html = (await client.get("/methode")).text
    assert '<meta property="og:url" content="https://paceforge.fr/methode">' in html


@pytest.mark.asyncio
@pytest.mark.parametrize("path", PUBLIC_PATHS)
async def test_public_pages_without_stats_file(client: AsyncClient, tmp_path, monkeypatch, path):
    monkeypatch.setattr(model_stats, "STATS_PATH", tmp_path / "absent.json")
    r = await client.get(path)
    assert r.status_code == 200
    assert "data-stats" not in r.text and "data-validation" not in r.text
    assert "None" not in r.text and "&nbsp;min d'écart" not in r.text


@pytest.mark.asyncio
async def test_methode_logged_in_keeps_public_layout(client: AsyncClient, test_user):
    client._transport.app.dependency_overrides[get_optional_user] = lambda: test_user  # type: ignore[attr-defined]
    r = await client.get("/methode")
    assert r.status_code == 200
    assert "Mes courses" in r.text and 'href="/simulator"' in r.text
    assert "pf-sidebar" not in r.text and "Se connecter" not in r.text


@pytest.mark.asyncio
async def test_methode_logged_out_offers_sign_up(client: AsyncClient):
    r = await client.get("/methode")
    assert r.status_code == 200
    assert 'href="/auth/register"' in r.text and 'href="/auth/login"' in r.text


def _visible_and_meta(html: str) -> str:
    """Text a visitor or a link preview can see: body text plus meta/og/title contents."""
    meta = " ".join(re.findall(r'<meta[^>]+content="([^"]*)"', html))
    title = " ".join(re.findall(r"<title>(.*?)</title>", html, re.S))
    body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    body = re.sub(r"<[^>]+>", " ", body)
    return f"{meta} {title} {body}"


@pytest.mark.asyncio
@pytest.mark.parametrize("path", PUBLIC_PATHS + ("/privacy", "/mentions-legales", "/cgu"))
async def test_public_pages_make_no_ai_or_bike_claims(client: AsyncClient, path):
    html = (await client.get(path)).text
    text = _visible_and_meta(html)
    assert not re.search(r"\bIA\b", text), "AI claim on a public page"
    assert "Claude" not in html
    assert not re.search(r"intelligence artificielle", text, re.I)
    assert not re.search(r"v[ée]lo|cyclisme|triathlon", text, re.I)
    assert "coach IA" not in html


@pytest.mark.asyncio
@pytest.mark.parametrize("path", PUBLIC_PATHS + ("/privacy", "/mentions-legales", "/cgu"))
async def test_with_the_plan_s_ai_on_only_the_privacy_policy_names_it(client: AsyncClient, path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "PLAN_AI_ENABLED", True)
    monkeypatch.setattr(settings, "PLAN_AI_MODEL", "model-under-test")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "key-under-test")
    html = (await client.get(path)).text
    text = _visible_and_meta(html)
    assert "Claude" not in html and "coach IA" not in html and "model-under-test" not in html
    assert not re.search(r"v[ée]lo|cyclisme|triathlon", text, re.I)
    if path == "/privacy":  # the AI transparency statement: what, to whom, consent, no training, never Garmin
        assert re.search(r"\bIA\b", text) and "Anthropic" in text and 'id="ia"' in html
        assert not re.search(r"\bcoach\b", text, re.I)
    else:
        assert not re.search(r"\bIA\b", text), "AI claim on a public page"
        assert not re.search(r"intelligence artificielle", text, re.I) and "Anthropic" not in html
    if path in ("/", "/methode"):  # the data sentence stays true: no training, and where the adjustment is processed
        assert "apprentissage automatique" not in text
        assert "n’entraînent aucun modèle" in text and "prestataire hors UE" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/", "/methode", "/privacy", "/mentions-legales", "/cgu"])
async def test_public_footer_links(client: AsyncClient, path):
    html = (await client.get(path)).text
    footer = html[html.rfind("<footer"):]
    assert 'href="/methode"' in footer and 'href="/privacy"' in footer
    assert 'href="/cgu"' in footer and 'href="/mentions-legales"' in footer
    assert 'href="mailto:contact@paceforge.fr"' in footer and "gmail" not in html


def test_manifest_makes_no_ai_claim():
    from pathlib import Path

    static = Path(model_stats.__file__).resolve().parent.parent / "static"
    assert "IA" not in json.loads((static / "manifest.json").read_text(encoding="utf-8"))["description"]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/", "/methode"])
async def test_oura_and_whoop_named_only_with_their_written_agreement(client: AsyncClient, path, monkeypatch):
    """Active connectors stay unnamed on the public pages until PUBLIC_PAGES_NAME lists them, and while a pilot
    limits them (docs/official-connectors.md › « Sur les pages publiques »)."""
    from app.config import settings

    for p in ("OURA", "WHOOP", "WITHINGS"):
        monkeypatch.setattr(settings, f"{p}_ENABLED", True)
        monkeypatch.setattr(settings, f"{p}_CLIENT_ID", "id")
        monkeypatch.setattr(settings, f"{p}_CLIENT_SECRET", "secret")
    monkeypatch.setattr(settings, "OFFICIAL_CONNECTORS_PILOT_USERS", "")
    text = _visible_and_meta((await client.get(path)).text)
    assert "Oura" not in text and "WHOOP" not in text and "Withings" not in text

    monkeypatch.setattr(settings, "PUBLIC_PAGES_NAME", "oura, whoop, withings")
    text = _visible_and_meta((await client.get(path)).text)
    assert "ta bague Oura" in text and "ton bracelet WHOOP" in text and "Withings" in text

    monkeypatch.setattr(settings, "OFFICIAL_CONNECTORS_PILOT_USERS", "1")  # a pilot: not open to everyone yet
    text = _visible_and_meta((await client.get(path)).text)
    assert "Oura" not in text and "WHOOP" not in text


@pytest.mark.asyncio
async def test_landing_lists_what_the_app_does(client: AsyncClient):
    """The landing says what PaceForge does today (owner, 21 Dec. 2026), the plan's parts only while every account
    has the plan."""
    text = _visible_and_meta((await client.get("/")).text)
    for words in ("Ce que tu y trouves", "Ta forme, chaque matin", "Ta course, le jour J", "Tes appareils"):
        assert words in text
    from app.features import coaching_for_everyone
    if coaching_for_everyone():
        for words in ("Ton plan d’entraînement", "Seuils lactate", "Tests musculaires", "Partage ton plan"):
            assert words in text
