"""Garmin's brand guidelines for connecting an account (« Authenticating applications », the Garmin API Brand
Guidelines; developer.garmin.com/brand-guidelines/connect): the app's full name, « Garmin Connect », never
abbreviated, and the Garmin Connect tile, Garmin's own image, unaltered (« Please do not alter these images »),
88 px high at least. Shown wherever PaceForge offers to connect Garmin, only to an account the official connection
is open to (docs/official-connectors.md › « Contrat Garmin »)."""
import hashlib
import re
import struct
from pathlib import Path

import pytest

from app.config import settings
from tests.test_mobile import login

ROOT = Path(__file__).resolve().parents[1]
TILE = ROOT / "app/static/img/garmin-connect-tile.png"
# the file as Garmin's dynamic URL served it on 5 Dec. 2026 (gc-app-tile/xhdpi/gc-app-tile_@240.png): any change to
# it (recompressed, recoloured, rounded, cropped) breaks this pin. Never update it but with Garmin's own new file.
TILE_SHA256 = "6a523348b7b3e936fae6c3abf5738d1063425e6afe67a6db4c0436a5cff08175"
APP_TILE = ROOT / "mobile/assets/connections/garmin.png"
TILE_TAG = re.compile(r'<img src="/static/img/garmin-connect-tile\.png\?v=1" width="88" height="88" '
                      r'alt="Garmin Connect" class="pf-gc-tile">')
NONCE = "e" * 64


@pytest.fixture
def garmin_on(monkeypatch):
    monkeypatch.setattr(settings, "GARMIN_CONNECT_ENABLED", True)
    monkeypatch.setattr(settings, "GARMIN_CONNECT_CLIENT_ID", "garmin-client")
    monkeypatch.setattr(settings, "GARMIN_CONNECT_CLIENT_SECRET", "garmin-secret")


def _pilot(monkeypatch, *ids: int) -> None:
    monkeypatch.setattr(settings, "OFFICIAL_CONNECTORS_PILOT_USERS", ", ".join(str(i) for i in ids))


# ── the file itself ─────────────────────────────────────────────────────────

def test_the_tile_is_garmins_file_unaltered():
    data = TILE.read_bytes()
    assert hashlib.sha256(data).hexdigest() == TILE_SHA256
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", data[16:24]) == (240, 240)


def test_the_app_shows_a_byte_identical_copy():
    assert APP_TILE.read_bytes() == TILE.read_bytes()
    screen = (ROOT / "mobile/src/DevicesScreen.tsx").read_text()
    assert "../assets/connections/garmin.png" in screen
    tile_style = re.search(r"gcTile: \{([^}]*)\}", screen)
    assert tile_style and "width: 88" in tile_style.group(1) and "height: 88" in tile_style.group(1)
    assert "borderRadius" not in tile_style.group(1) and "tintColor" not in tile_style.group(1)


def test_every_page_shows_it_at_88_px_and_nothing_alters_it():
    tags = []
    for path in (ROOT / "app/templates").rglob("*.html"):
        for line in path.read_text().splitlines():
            if "garmin-connect-tile.png" in line:
                assert TILE_TAG.search(line), f"{path.name}: {line.strip()}"
                tags.append(path.name)
    assert {"official_connection.html", "sante_first.html", "connection.html", "mobile.html"} <= set(tags)
    css = (ROOT / "app/static/css/interface.css").read_text()
    rules = re.findall(r"([^{}]*\.pf-gc-tile[^{}]*)\{([^}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S))
    assert rules, "the tile's rule"
    for selector, body in rules:
        assert ".dark" not in selector, "the same image in dark mode, never inverted"
        for prop in re.findall(r"(border-radius|filter|opacity|background|mix-blend-mode|transform)\s*:\s*([^;]+)", body):
            assert prop[1].strip() in ("0", "none", "1"), (selector, prop)
    main = next(body for selector, body in rules if selector.strip() == ".pf-gc-tile")
    assert "width: 88px" in main and "height: 88px" in main and "min-height: 88px" in main
    # before the AI adjustments' block, which stays the last of the file
    assert css.index(".pf-gc-tile") < css.index("/* ── Coaching › the plan adjusted by an AI")


# ── who sees it ─────────────────────────────────────────────────────────────

async def test_an_account_the_pilot_opens_garmin_to_sees_the_tile_and_the_full_name(client, test_user, garmin_on,
                                                                                    monkeypatch):
    _pilot(monkeypatch, test_user.id + 1000, test_user.id)
    login(client, test_user)
    settings_page = (await client.get("/settings")).text
    block = settings_page.split('id="official-garmin"', 1)[1].split('id="official-', 1)[0]
    assert TILE_TAG.search(block) and "Connecter Garmin Connect" in block and "Garmin Connect™" in block
    test_user.strava_access_token = None
    sante = (await client.get("/sante")).text
    assert TILE_TAG.search(sante) and "Connecter Garmin Connect</a>" in sante
    assert "Connecter Garmin</a>" not in sante and "Connecter Garmin ›" not in sante
    assert "Garmin Connect ou Strava" in (await client.get("/activities")).text
    # the connection page an older app opens: the official flow, never the closed sentence
    page = (await client.get("/connections/garmin")).text
    assert TILE_TAG.search(page) and 'href="/connect/garmin?next=devices"' in page and "Connecter Garmin Connect" in page
    assert "pas disponible" not in page
    # the app's sign-in sheet: « Connecter Garmin Connect », the tile, « Continuer avec Garmin Connect »
    sheet = (await client.get("/mobile/oauth/garmin/confirm")).text
    assert TILE_TAG.search(sheet) and "<h1>Connecter Garmin Connect</h1>" in sheet
    assert "Continuer avec Garmin Connect" in sheet


async def test_another_account_sees_neither_the_tile_nor_garmin(client, test_user, garmin_on, monkeypatch):
    _pilot(monkeypatch, test_user.id + 1000)
    login(client, test_user)
    for path in ("/settings", "/sante", "/activities"):
        html = (await client.get(path)).text
        assert "garmin-connect-tile" not in html and "Garmin Connect" not in html, path
        assert "Connecter Garmin" not in html, path
    page = (await client.get("/connections/garmin")).text
    assert "garmin-connect-tile" not in page and "/connect/garmin" not in page
    assert (await client.get("/mobile/oauth/garmin/confirm")).status_code == 404


@pytest.mark.parametrize("path", ["/", "/methode", "/privacy", "/cgu", "/mentions-legales", "/auth/login"])
async def test_public_pages_never_show_the_tile(client, garmin_on, monkeypatch, path):
    _pilot(monkeypatch, 1)  # open to one account: signed out, not offered
    response = await client.get(path)
    if response.status_code == 404:
        pytest.skip(f"{path}: no such page")
    assert "garmin-connect-tile" not in response.text and "Connecter Garmin" not in response.text, path
