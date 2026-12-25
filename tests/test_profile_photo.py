"""The athlete's photo at the top of the app and of Réglages, and the profile's first name (owner, 25 Dec 2026)."""
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_current_user
from app.models.user import User

PHOTO = "https://example.com/avatar.jpg"


@pytest.fixture
async def as_user(client: AsyncClient, db_session: AsyncSession, test_user: User, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    client._transport.app.dependency_overrides[get_current_user] = lambda: test_user  # type: ignore[attr-defined]
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        yield c


def _entry(html: str) -> str:
    """The app's way to Réglages, on a tab's title line."""
    return html[html.index('class="pf-app-settings"'):].split("</a>")[0]


@pytest.mark.parametrize("path", ["/sante", "/coaching", "/simulator", "/activities"])
async def test_every_tab_shows_the_photo_and_it_opens_reglages(as_user: AsyncClient, path: str):
    entry = _entry((await as_user.get(path)).text)
    assert f'src="{PHOTO}"' in entry and 'href="paceforge://devices"' in entry and 'aria-label="Réglages"' in entry


async def test_without_a_photo_the_initial(as_user: AsyncClient, db_session: AsyncSession, test_user: User):
    test_user.firstname = "élodie"
    for url in (None, "avatar/athlete/large.png"):  # Strava's answer for an athlete without a photo
        test_user.profile_picture_url = url
        await db_session.flush()
        entry = _entry((await as_user.get("/simulator")).text)
        assert "<img" not in entry and ">É</span>" in entry
    assert (User(email="zoe@x.fr").initial, User().initial) == ("Z", "?")


async def test_the_first_name_is_changed_in_the_profile(as_user: AsyncClient, db_session: AsyncSession, test_user: User):
    page = await as_user.post("/settings", data={"firstname": "  Zoé "})
    assert page.status_code == 200 and test_user.firstname == "Zoé" and 'value="Zoé"' in page.text
    await as_user.post("/settings", data={"weight_kg": "62"})  # a form without the field leaves it
    assert test_user.firstname == "Zoé"


async def test_a_refused_ftp_keeps_the_saved_one(as_user: AsyncClient, test_user: User, monkeypatch):
    monkeypatch.setattr("app.routers.settings.cycling_enabled", lambda: True)
    test_user.ftp_watts = 250
    for typed in ("9000", "abc"):
        await as_user.post("/settings", data={"ftp_watts": typed})
        assert test_user.ftp_watts == 250
    await as_user.post("/settings", data={"ftp_watts": ""})
    assert test_user.ftp_watts is None


async def test_the_app_connects_the_phones_health_from_its_row(as_user: AsyncClient):
    row = (await as_user.get("/settings")).text.split('id="apple-sante"')[1].split("</details>")[0]
    assert 'pf-native-only"><a href="/mobile/devices"' in row  # it used to say « Installe l’app » inside the app
