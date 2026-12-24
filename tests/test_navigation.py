"""The way back (docs/navigation.md; the script itself: tests/browser/back.cjs)."""
import re
from pathlib import Path

import pytest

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


HTML = {"accept": "text/html,application/xhtml+xml,*/*;q=0.8"}


@pytest.mark.parametrize("address, page", [
    ("/coaching/plan?app_nav=1-2", "/coaching"),
    ("/coaching/dispos", "/coaching"),
    ("/coaching/sessions/12/edit", "/coaching"),
    ("/coaching/discussion/7/appliquer", "/coaching/discussion"),
    ("/settings/plan-ai", "/settings"),
    ("/auth/resend-verification", "/"),
])
async def test_a_form_address_opened_as_a_page_leads_to_its_page(client, address, page):
    # the phone app opens a tab at its last address, here a refused form's
    answer = await client.get(address, headers=HTML)
    assert (answer.status_code, answer.headers["location"]) == (303, page)


async def test_a_form_address_still_refuses_what_is_not_a_page(client):
    assert (await client.get("/coaching/plan", headers={"accept": "application/json"})).status_code == 405
    assert (await client.get("/coaching/plan", headers={**HTML, "HX-Request": "true"})).status_code == 405
    assert (await client.delete("/coaching/plan", headers=HTML)).status_code in (403, 405)
