"""The public pages' figures (owner, 4 Dec. 2026: « met à jour les pages marketing en mettant en avant les données
utilisés »): each one shown equals its single source (app/data/model_stats.json, read by app.services.model_stats, or
the code's constant), carries its date, and no page hard-codes one. The words the pages may not say stay out; Garmin
stays out while its official connection is closed; the headings keep their order."""
import importlib.util
import json
import re
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.services import coaching_pace, model_stats, nights
from app.services.model_stats import NNBSP, fmt_date, fmt_dec, fmt_int

ROOT = Path(__file__).resolve().parent.parent
RAW = json.loads(model_stats.STATS_PATH.read_text(encoding="utf-8"))
PAGES = ("/", "/landing", "/methode")


def _text(html: str) -> str:
    body = re.sub(r"<script.*?</script>|<style.*?</style>|<!--.*?-->", " ", html, flags=re.S)
    body = re.sub(r"<[^>]+>", " ", body).replace("&nbsp;", " ").replace("&#39;", "'")
    return re.sub(r"[ \t\r\n]+", " ", body)


def _meta(html: str) -> str:
    return " ".join(re.findall(r'<meta[^>]+content="([^"]*)"', html) + re.findall(r"<title>(.*?)</title>", html, re.S))


# ── each figure shown is its source's ────────────────────────────────────────

async def test_the_landing_shows_each_family_with_its_source_and_date(client: AsyncClient):
    ds, va, st = RAW["dataset"], RAW["validation"], RAW["studies"]
    text = _text((await client.get("/")).text)
    for expected in (
        f"{fmt_int(ds['races'])} courses", f"de {fmt_int(ds['events'])} événements",
        f"{fmt_int(ds['finisher_results'])} finishers", f"de {ds['years'][0]} à {ds['years'][1]}",
        f"{fmt_dec(va['mean_abs_gap_min_after'])} min d’écart moyen aux points de passage",
        f"sur {va['held_out_races']} courses de test, {fmt_int(va['held_out_finishers'])} finishers",
        f"Courses au {fmt_date(ds['measured'])}", f"écart mesuré le {fmt_date(va['measured'])}",
        f"{nights.BAND_DAYS} nuits pour tes valeurs habituelles",
        f"{coaching_pace.WINDOW_DAYS // 7} semaines de meilleurs efforts",
        f"{st['cited_in_rules']} études citées par les règles", f"Comptées le {fmt_date(st['measured'])}",
        "de 40 à 180 km. Plus court ou plus long, il est moins sûr.",
    ):
        assert expected in text, expected
    # what the gap measures, said next to it
    assert "pas la prédiction de ton temps final" in text
    assert "Ni revente, ni publicité, ni apprentissage automatique. Serveur en France." in text


async def test_methode_shows_the_definitions_and_the_dates(client: AsyncClient):
    ds, va, st = RAW["dataset"], RAW["validation"], RAW["studies"]
    text = _text((await client.get("/methode")).text)
    for expected in (
        f"{fmt_int(ds['races'])} courses, issues de {fmt_int(ds['events'])} événements, de {ds['years'][0]} à {ds['years'][1]}",
        f"{fmt_int(ds['checkpoint_passages'])} temps de passage",
        f"{fmt_int(ds['finishers_per_race']['median'])} par course en médiane",
        f"Courses au {fmt_date(ds['measured'])}.",
        f"{fmt_int(va['held_out_finishers'])} finishers", f"Mesuré le {fmt_date(va['measured'])}.",
        "de l'écart entre l'heure prévue et l'heure réelle",
        f"lues sur {nights.BAND_DAYS} nuits (complètes dès {nights.MIN_BAND_NIGHTS} nuits mesurées)",
        f"des {coaching_pace.WINDOW_DAYS // 7} dernières semaines, avec au moins {coaching_pace.MIN_RUNS} sorties",
        f"{st['cited_in_rules']} études, revues et recommandations publiées",
        f"Comptées le {fmt_date(st['measured'])}.",
    ):
        assert expected in text, expected
    # the corpus by distance band: every band's count as text, its bar hidden from screen readers
    html = (await client.get("/methode")).text
    bands = re.search(r'<ul class="pf-mbands[^>]*>(.*?)</ul>', html, re.S)[1]
    for key, label in (("40-60", "40 à 60 km"), ("60-100", "60 à 100 km"), ("100-140", "100 à 140 km"),
                       ("140-180", "140 à 180 km")):
        assert re.search(rf"<span>{label}</span>.*?<b>{fmt_int(ds['by_band'][key])}</b>", bands, re.S), label
    assert bands.count('aria-hidden="true"') == 4


async def test_the_athletes_windows_come_from_the_code(client: AsyncClient, monkeypatch):
    """A page never says « 60 nuits » while the code reads another window."""
    monkeypatch.setattr(nights, "BAND_DAYS", 45)
    monkeypatch.setattr(coaching_pace, "WINDOW_DAYS", 11 * 7)
    for path in ("/", "/methode"):
        text = _text((await client.get(path)).text)
        assert "45 nuits" in text or "sur 45 nuits" in text, path
        assert "60 nuits" not in text and "16 semaines" not in text and "16 dernières" not in text, path


async def test_the_study_rules_take_their_figures_from_the_code(client: AsyncClient, monkeypatch):
    from app.services import coaching_plan as cp

    monkeypatch.setattr(cp, "SPIKE", 0.15)
    text = _text((await client.get("/methode")).text)
    assert "de plus de 15 % ta plus longue sortie des 30 derniers jours" in text
    assert "de plus de 10 %" not in text


FAKE = {
    "updated": "2025-01-02",
    "dataset": {"measured": "2025-01-02", "races": 4321, "events": 321, "finisher_results": 76543,
                "checkpoint_passages": 654321, "years": [2011, 2019], "finishers_per_race": {"median": 77},
                "by_band": {"40-60": 11, "60-100": 12, "100-140": 13, "140-180": 14}},
    "fit": {"note": "fitted on races 45-175 km (train events: 9 races, 999 finishers)"},
    "validation": {"measured": "2025-01-03", "held_out_races": 33, "held_out_events": 5, "held_out_finishers": 4444,
                   "mean_abs_gap_min_before": 25.55, "mean_abs_gap_min_after": 12.34},
    "studies": {"measured": "2025-01-04", "cited_in_rules": 57},
}


@pytest.mark.parametrize("path", PAGES)
async def test_no_page_hard_codes_a_figure(client: AsyncClient, tmp_path, monkeypatch, path):
    """With other numbers in the file, the pages show those and none of the real ones."""
    stats = tmp_path / "model_stats.json"
    stats.write_text(json.dumps(FAKE), encoding="utf-8")
    monkeypatch.setattr(model_stats, "STATS_PATH", stats)
    html = (await client.get(path)).text
    text = re.sub(r"\?v=[0-9a-f]+", "", _text(html))
    shown = [fmt_int(4321), fmt_int(76543), "12,3 min", "de 45 à 175 km", "2 janvier 2025"]
    shown += [fmt_int(654321), "4 444", "3 janvier 2025"] if path == "/methode" else []
    shown += ["57 études"] if path == "/methode" else ["57", "4 janvier 2025"]
    for expected in shown:
        assert expected.replace("4 444", fmt_int(4444)) in text, (path, expected)
    ds, va, st = RAW["dataset"], RAW["validation"], RAW["studies"]
    for real in (fmt_int(ds["races"]), fmt_int(ds["finisher_results"]), fmt_int(ds["checkpoint_passages"]),
                 fmt_int(va["held_out_finishers"]), fmt_dec(va["mean_abs_gap_min_after"]) + " min",
                 f"{st['cited_in_rules']} études", fmt_date(ds["measured"]), fmt_date(va["measured"]),
                 f"de {ds['years'][0]} à {ds['years'][1]}"):
        assert real not in text, (path, real)


async def test_a_missing_file_hides_the_figures_not_the_page(client: AsyncClient, tmp_path, monkeypatch):
    monkeypatch.setattr(model_stats, "STATS_PATH", tmp_path / "absent.json")
    for path in ("/", "/methode"):
        r = await client.get(path)
        assert r.status_code == 200
        text = _text(r.text)
        assert "études citées" not in text and "Courses au" not in text and "Comptées le" not in text
        assert "Tes propres mesures" in text or "Tes données" in text  # the athlete's data: the code's windows


# ── the single source stays true ─────────────────────────────────────────────

def _counter():
    spec = importlib.util.spec_from_file_location("count_cited_studies", ROOT / "scripts/count_cited_studies.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def test_the_studies_count_is_the_docs_and_the_codes():
    """studies.cited_in_rules is recounted: a study added to a rule and its « Sources » (or removed) fails here
    until model_stats.json is refreshed (docs/race-data-maintenance.md › « Chiffres publics »)."""
    cited = _counter().cited_in_rules()
    assert RAW["studies"]["cited_in_rules"] == len(cited), [f"{n} {y}" for n, y, _ in cited]
    names = {f"{n} {y}" for n, y, _ in cited}
    # the examples the pages show are among them
    for s in model_stats.study_examples():
        author, year = re.match(r"([^\s,]+)[^,]*, (\d{4})", s["who"]).groups()
        assert any(x.startswith(author) and x.endswith(year) for x in names), s["who"]


def test_the_counter_reads_suffixed_years_and_particles():
    names = {f"{n} {y}" for n, y, _ in _counter().cited_in_rules()}
    assert {"Plews 2013a", "Plews 2013b", "Van Dongen 2003", "Morton 1990", "Frandsen 2025"} <= names
    assert "Van Hooren 2018" not in names  # listed in the docs, named in no rule of the code


def test_the_figures_have_their_dates():
    assert RAW["dataset"]["measured"] and RAW["validation"]["measured"] and RAW["studies"]["measured"]
    s = model_stats.load_model_stats()
    assert s["dataset"]["measured"] and s["validation"]["measured"] and s["studies"]["measured"]


def test_the_corpus_bands_add_up():
    ds = RAW["dataset"]
    assert sum(ds["by_band"].values()) == ds["races"]
    assert ds["sources"]["utmb_live"] + ds["sources"]["livetrail"] == ds["races"]


def test_no_template_writes_a_figure_of_the_families():
    """The figures live in model_stats: the public templates write none of today's values."""
    ds, va, st = RAW["dataset"], RAW["validation"], RAW["studies"]
    values = {str(ds["races"]), fmt_int(ds["finisher_results"]), str(ds["finisher_results"]), str(ds["events"]),
              fmt_dec(va["mean_abs_gap_min_after"]), str(va["held_out_finishers"]),
              fmt_int(va["held_out_finishers"]), str(ds["checkpoint_passages"])}
    for name in ("login.html", "methode.html"):
        src = (ROOT / "app/templates" / name).read_text(encoding="utf-8")
        src = re.sub(r"<svg\b.*?</svg>", "", src, flags=re.S)  # a drawing's coordinates are no figure
        for v in values:
            assert not re.search(rf"(?<![\d,]){re.escape(v)}(?![\d,])", src), (name, v)
        # the studies' count with its word: alone it may be any other number (100 m of D+, a width of 100 %)
        assert not re.search(rf"(?<![\d,]){st['cited_in_rules']}(?:&nbsp;|\s|<[^>]*>)*(?:études|références)", src), name
        assert not re.search(r"\b(?:60|16) (?:nuits|semaines)\b", src), name


# ── what the pages may not say ───────────────────────────────────────────────

@pytest.mark.parametrize("path", PAGES)
async def test_the_pages_keep_to_plain_words(client: AsyncClient, path):
    html = (await client.get(path)).text
    seen = _text(html) + " " + _meta(html)
    assert not re.search(r"\bIA\b|intelligence artificielle|machine learning", seen, re.I)
    assert not re.search(r"\bcoach", seen, re.I), "never « coach » on a public page"
    assert not re.search(r"partenaire|certifi|sponsor|officiel de|recommandé par", seen, re.I)
    assert not re.search(r"Claude|Anthropic|GPT|Gemini|Mistral|Llama", html)
    assert "Garmin" not in seen  # its official connection is not open (tests/test_garmin_closed.py)


@pytest.mark.parametrize("path", ("/", "/landing"))
async def test_the_landing_names_no_timing_company(client: AsyncClient, path):
    seen = _text((await client.get(path)).text)
    assert "résultats de courses" in seen.lower() or "Des résultats de courses réels" in seen
    assert "UTMB" not in seen and "LiveTrail" not in seen


async def test_garmin_appears_only_once_its_official_connection_opens(client: AsyncClient, monkeypatch):
    from app.routers import dashboard

    monkeypatch.setitem(dashboard.templates.env.globals, "garmin_offered", lambda: True)
    text = _text((await client.get("/")).text)
    assert "Gratuit · COROS, Garmin · Strava en option" in text
    assert "ta montre COROS ou Garmin, Strava ou ton téléphone" in text


async def test_without_the_plan_for_everyone_its_rules_and_count_go(client: AsyncClient, monkeypatch):
    from app.routers import dashboard

    monkeypatch.setattr(dashboard, "coaching_for_everyone", lambda: False)
    for path in ("/", "/methode"):
        text = _text((await client.get(path)).text)
        assert "études citées par les règles" not in text and "études, revues et recommandations" not in text
        assert "ta plus longue sortie" not in text and "ton plan d’entraînement" not in text.lower()
    text = _text((await client.get("/methode")).text)
    assert "Bosquet et al., 2007" in text  # the race page's taper and Santé's rules stay


# ── layout: headings, meta, links ────────────────────────────────────────────

@pytest.mark.parametrize("path", PAGES)
async def test_headings_go_down_one_level_at_a_time(client: AsyncClient, path):
    levels = [int(h) for h in re.findall(r"<h([1-6])\b", (await client.get(path)).text)]
    assert levels[0] == 1 and levels.count(1) == 1, levels
    assert all(b <= a + 1 for a, b in zip(levels, levels[1:])), levels


async def test_the_landing_data_section_is_headed_and_its_blocks_labelled(client: AsyncClient):
    html = (await client.get("/")).text
    section = re.search(r'<section class="pf-ldata" aria-labelledby="donnees">(.*?)</section>', html, re.S)[1]
    assert '<h2 id="donnees"' in section
    for fam, h3 in (("races", "donnees-courses"), ("athlete", "donnees-toi"), ("studies", "donnees-etudes")):
        assert re.search(rf'aria-labelledby="{h3}" data-family="{fam}"', section) and f'<h3 id="{h3}"' in section
    # every link stays on the site (the phone app's WebView keeps it), each tile has its label
    assert all(h.startswith("/") for h in re.findall(r'href="([^"]+)"', section))
    # a tile reads in order: its number (unit in it), its label, its meaning
    tiles = re.findall(r'<li class="pf-ltile[^"]*"[^>]*>(.*?)</li>', section, re.S)
    assert len(tiles) == 6
    for tile in tiles:
        assert re.match(r'<span class="pf-ltile-n">[^<]+</span> <span class="pf-ltile-l">[^<]+</span>\s*'
                        r'<span class="pf-ltile-m">', tile), tile


@pytest.mark.parametrize("path", ("/", "/methode"))
async def test_meta_says_the_data_without_a_number(client: AsyncClient, path):
    html = (await client.get(path)).text
    description = re.search(r'<meta name="description" content="([^"]*)">', html)[1]
    og = re.search(r'<meta property="og:description" content="([^"]*)">', html)[1]
    assert description == og and 60 <= len(description) <= 160
    assert not re.search(r"\d", description), "a figure in a link preview goes stale in caches"
    assert "études publiées" in description or "les études" in description


async def test_the_landing_is_the_anonymous_visitors_page(client: AsyncClient):
    r = await client.get("/")
    assert r.status_code == 200 and 'href="/auth/register"' in r.text and 'href="/methode"' in r.text
    assert f"{NNBSP}" in r.text  # French thousands separators in the figures
