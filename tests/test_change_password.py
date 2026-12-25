"""Réglages › Mot de passe (owner, 25 Dec 2026): changed there, this session kept and the others signed out."""
import re

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.services.auth import hash_password, verify_password

OLD, NEW = "ancien-mot-1", "nouveau-mot-2"


@pytest.fixture
async def account(client: AsyncClient, db_session: AsyncSession, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    told: list[str] = []
    monkeypatch.setattr("app.services.email.send_password_changed_email", told.append)
    user = User(email="pw@x.fr", firstname="Zoé", password_hash=hash_password(OLD), email_verified=True)
    db_session.add(user)
    await db_session.flush()

    async def sign_in() -> AsyncClient:
        browser = AsyncClient(transport=client._transport, base_url="https://test")
        assert (await browser.post("/auth/login", data={"email": "pw@x.fr", "password": OLD})).status_code == 302
        return browser

    here, elsewhere = await sign_in(), await sign_in()
    yield user, here, elsewhere, told
    await here.aclose()
    await elsewhere.aclose()


async def _change(browser: AsyncClient, current: str, new: str):
    page = (await browser.get("/settings")).text
    form = page.split('action="/settings/password"')[1].split("</form>")[0]
    token = re.search(r'name="csrf_token" value="([^"]+)"', form)[1]
    return await browser.post("/settings/password", data={"current": current, "password": new, "csrf_token": token})


async def test_changed_here_and_signed_out_elsewhere(account):
    user, here, elsewhere, told = account
    r = await _change(here, OLD, NEW)
    assert r.status_code == 303 and r.headers["location"] == "/settings#password"
    page = await here.get("/settings")
    assert page.status_code == 200 and "Mot de passe changé." in page.text
    assert verify_password(NEW, user.password_hash) and told == ["pw@x.fr"]
    assert (await elsewhere.get("/settings")).status_code != 200


@pytest.mark.parametrize("current, new, said", [("faux-mot-9", NEW, "Mot de passe actuel incorrect."),
                                                (OLD, "court", "entre 8 et 1 024 caractères")])
async def test_refused_changes_nothing(account, current, new, said):
    user, here, elsewhere, told = account
    await _change(here, current, new)
    assert said in (await here.get("/settings")).text
    assert verify_password(OLD, user.password_hash) and told == []
    assert (await elsewhere.get("/settings")).status_code == 200


async def test_without_the_form_token_or_an_unlimited_number_of_guesses(account):
    user, here, _, _ = account
    assert (await here.post("/settings/password", data={"current": OLD, "password": NEW})).status_code == 403
    for _ in range(10):
        await _change(here, "faux-mot-9", NEW)
    await _change(here, OLD, NEW)
    assert "Trop de tentatives" in (await here.get("/settings")).text and verify_password(OLD, user.password_hash)


async def test_forgotten_the_link_goes_to_the_accounts_own_address(account, monkeypatch):
    """« Mot de passe oublié ? » (owner, 25 Dec 2026, « c'est l'état de l'art ? »): nothing to type, and nothing
    changes until the link is followed. The eye lets each field be read."""
    user, here, elsewhere, _ = account
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr("app.services.email.send_password_reset_email", lambda *a: sent.append(a))
    page = (await here.get("/settings")).text
    assert page.count('class="pf-pw-eye"') == 2
    form = page.split('action="/settings/password/forgot"')[1].split("</form>")[0]
    token = re.search(r'name="csrf_token" value="([^"]+)"', form)[1]
    assert (await here.post("/settings/password/forgot", data={"csrf_token": "x"})).status_code == 403
    assert (await here.post("/settings/password/forgot", data={"csrf_token": token})).status_code == 303
    assert [a[0] for a in sent] == ["pw@x.fr"] and user.password_reset_token
    assert verify_password(OLD, user.password_hash)
    assert "Lien envoyé à pw@x.fr" in (await here.get("/settings")).text
    assert (await elsewhere.get("/settings")).status_code == 200, "nobody is signed out by asking"
