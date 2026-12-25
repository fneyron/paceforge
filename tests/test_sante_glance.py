"""Santé read at a glance (owner, 2026-12-24: « Il y a des I partout beaucoup de texte rends ça plus visuel stp »)."""
import pathlib
import re
from datetime import date, timedelta

from jinja2 import Environment, FileSystemLoader

from app.services import viz

ROOT = pathlib.Path(__file__).resolve().parents[1]
DAYS = [date(2026, 12, 24) - timedelta(days=9 - i) for i in range(10)]


def _card(values, sources, mean, mean_sources=None):
    return viz.night_card("vfc", DAYS, values, band=[(67, 81)] * 10, prov=[False] * 10, mean=mean, unit="ms",
                          unit_long="ms", name="VFC", sources=sources, mean_sources=mean_sources, compact=True)


def test_a_night_without_a_measure_never_cuts_the_usual_band():
    """His capture: a night without a measure read as a change of watch, the band came out in pieces."""
    values = [70, None, 72, None, None, 75, 71, None, 70, None]
    c = _card(values, ["COROS" if v else None for v in values], [70] * 10, ["COROS"] * 10)
    assert len(c["band"]) == 1 and c["edge_lo"].count("M") == 1
    assert set(c["ec"]["groups"]) == {"COROS"}


def test_a_real_change_of_watch_still_cuts_it():
    values = [70, 71, None, 72, 75, 71, None, 70, 70, 70]
    sources = ["COROS", "COROS", None, "COROS", "Garmin", "Garmin", None, "Garmin", "Garmin", "Garmin"]
    c = _card(values, sources, [70] * 10, sources)
    assert len(c["band"]) == 2
    assert c["ec"]["groups"] == ["COROS"] * 4 + ["Garmin"] * 6


def test_a_stretch_without_a_mean_is_joined_dashed_on_one_watch_only():
    mean = [70, 71, None, None, 73, None, 74, 74, 74, 74]
    one = _card([70] * 10, ["COROS"] * 10, mean, ["COROS"] * 10)
    assert one["ec"]["bridges"] == [[[1, 71], [4, 73]], [[4, 73], [6, 74]]]
    assert one["mean_gap"].count("M") == 2
    two = _card([70] * 10, ["COROS"] * 10, mean, ["COROS"] * 4 + ["Garmin"] * 6)
    assert two["ec"]["bridges"] == [[[4, 73], [6, 74]]]


def test_a_tip_never_makes_the_page_slide_sideways():
    """Owner's capture (2026-12-24): a long tip kept on one line made Santé wider than the phone. The gestures
    themselves: tests/browser/health-touch.cjs."""
    js = (ROOT / "app/static/js/sante-charts.js").read_text()
    css = (ROOT / "app/static/css/interface.css").read_text()
    assert "max-width: min(280px, 100%); white-space: normal" in js
    assert "#main-content:has(.pf-sante4) { overflow-x: clip; }" in css


def test_the_thirty_days_say_training_once_in_the_key():
    """Owner's capture (2026-12-24, 23:34): the word printed over the strip ran into a tall bar."""
    js = (ROOT / "app/static/js/sante-charts.js").read_text()
    assert 'text: "entraînement"' not in js
    assert "entraînement</span>" in (ROOT / "app/templates/partials/sante_charts.html").read_text()


def test_the_app_keeps_its_dark_ground_above_a_page_pulled_down():
    """Owner's capture (2026-12-24, 23:34): react-native-webview's background is white unless told."""
    app = (ROOT / "mobile/App.tsx").read_text()
    dark = re.search(r"\.dark \{.*?--pf-bg: (\d+) (\d+) (\d+);", (ROOT / "app/static/css/theme.css").read_text(), re.S)
    assert "style={[styles.web, night && styles.darkWeb]} refreshControlLightMode={night}" in app
    assert "darkWeb: { backgroundColor: '#%02x%02x%02x' }" % tuple(map(int, dark.groups())) in app


def test_the_guide_draws_every_chart_and_keeps_its_words_few():
    """« Le I graphique c’est mieux qu’un pavé non ? » (owner, 2026-12-24): a drawing per chart, a few words, no wall."""
    page = (ROOT / "app/templates/partials/sante_page.html").read_text()
    draw = (ROOT / "app/templates/partials/_guide_drawings.html").read_text()
    words = dict(re.findall(r'^    "([\w-]+)": "([^"]+)",$', draw, re.M))
    keys = set(re.findall(r"notes\.append\(\('([\w-]+)', '", page)) | {"vfc", "fc", "tendance-weight", "tendance-body_fat", "zones"}
    assert keys == set(words)
    assert all(len(w) <= 45 for w in words.values())
    env = Environment(loader=FileSystemLoader(ROOT / "app/templates"), autoescape=True)
    for key in words:
        svg = env.from_string("{% import 'partials/_guide_drawings.html' as g %}{{ g.drawing(k) }}").render(k=key)
        assert re.search(r"<(path|rect|circle) ", svg), key


def test_what_changes_no_decision_waits_folded_at_the_foot_of_the_page():
    """« Est ce que tout les indicateurs sont utile ? », then « ça fait scientifique peut être utile ? » (owner,
    2026-12-25): nothing removed, folded; the sleep's regularity sits with the sleep."""
    page = (ROOT / "app/templates/partials/sante_page.html").read_text()
    fold = page[page.index('<details id="plus-loin" class="pf-health-panel">'):]
    fold = fold[:fold.index("</details>")]
    assert 'id="apres-effort"' in fold and 'id="reserve-d-prime"' in fold and "ch.insight(i, more=true)" in fold
    assert page.index('id="sommeil"') < page.index('"equalto", "regularity"') < page.index('id="recuperation"')
    # the lactate card must not take the name of the charts' macros, read again below it
    assert not re.search(r"{% set ch =", page)
    # drawn when it opens: a closed card has no size
    assert '!el.closest("details:not([open])")' in (ROOT / "app/static/js/sante-charts.js").read_text()
