"""The way back (docs/navigation.md; the script itself: tests/browser/back.cjs)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "app/templates"


def test_every_page_has_the_way_back_script_before_the_other_scripts():
    base = (TEMPLATES / "base.html").read_text()
    assert base.index("/static/js/back.js") < base.index("/static/js/page-state.js")


def test_a_new_event_leads_back_to_coaching_not_to_the_list():
    form = (TEMPLATES / "event_form.html").read_text()
    assert form.count("else '/coaching'") == 2  # « ‹ Coaching » and « Annuler »


def test_the_ways_back_use_the_one_class():
    # an old hand-made « ‹ Mes courses » would not follow where the person came from
    for page in TEMPLATES.rglob("*.html"):
        for link in re.findall(r'<a href="/simulator"[^>]*>', page.read_text()):
            assert "pf-back" in link or "aria-current" in link or "pf-" in link, f"{page.name}: {link}"


def test_the_event_page_links_to_a_route_that_exists():
    assert "/simulator/route/" not in (TEMPLATES / "event.html").read_text()
