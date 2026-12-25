"""« Continuer avec Apple / Google » (docs/connexion-sans-mot-de-passe.md): the provider's signed token, for this browser
only, opens its account, joins the one of an address the provider runs, or makes one with a birth date."""
import re
import time
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select

from app.config import settings
from app.models import Passkey, User
from app.models.signin_identity import SigninIdentity
from app.services import identities
from app.services.auth import hash_password

SITE = "https://paceforge.test"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ADULT = "1990-05-04"


@pytest.fixture
async def site(client, monkeypatch):
    monkeypatch.setattr(settings, "BASE_URL", SITE)
    monkeypatch.setattr(settings, "SIGNIN_APPLE_CLIENT_ID", "fr.paceforge.web")
    monkeypatch.setattr(settings, "SIGNIN_GOOGLE_CLIENT_ID", "42.apps.googleusercontent.com")
    client.base_url = SITE
    client.mails = []
    monkeypatch.setattr("app.routers.signin.send_identity_added_email", lambda *a: client.mails.append(a))
    monkeypatch.setattr("app.routers.signin.send_verification_email", lambda *a: client.mails.append(a))

    async def key(provider, kid):
        return KEY.public_key()
    monkeypatch.setattr(identities, "_key", key)
    return client


async def come_back(client, provider="google", start="", key=KEY, extra=None, **claims):
    """To the provider and back: what its page posts."""
    r = await client.get(f"/auth/{provider}/start{start}")
    assert r.status_code == 303
    asked = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    assert asked["response_mode"] == "form_post" and asked["redirect_uri"] == f"{SITE}/auth/{provider}/callback"
    said = {"iss": identities.PROVIDERS[provider].issuers[0], "aud": asked["client_id"], "sub": "p-1", "iat": time.time(),
            "exp": time.time() + 600, "nonce": asked["nonce"], "email": "lea@gmail.com", "email_verified": True} | claims
    return await client.post(f"/auth/{provider}/callback", headers={"origin": "https://accounts.google.com"}, data={
        "state": asked["state"], "id_token": jwt.encode(said, key, algorithm="RS256", headers={"kid": "k"}), **(extra or {})})


async def account(db, **kw):
    user = User(**{"email": "lea@gmail.com", "email_verified": True, "password_hash": hash_password("un-bon-mot-de-passe")} | kw)
    db.add(user)
    await db.commit()
    return user


def person(r):
    return re.search(r'name="person" value="([^"]+)"', r.text).group(1)


async def test_offered_only_once_set_and_google_never_alone(site, monkeypatch):
    page = (await site.get("/auth/login")).text
    assert "Continuer avec Apple" in page and "Continuer avec Google" in page
    monkeypatch.setattr(settings, "SIGNIN_APPLE_CLIENT_ID", "")
    assert "data-identity" not in (await site.get("/auth/login")).text
    assert (await site.get("/auth/google/start")).status_code == 404


async def test_a_new_person_gives_a_birth_date_and_is_in(site, db_session):
    r = await come_back(site, given_name="Léa")
    assert r.status_code == 200 and 'value="Léa"' in r.text and "Date de naissance" in r.text
    young = await site.post("/auth/finaliser", data={"person": person(r), "birth_date": f"{time.gmtime().tm_year - 10}-01-01"})
    assert "au moins 15 ans" in young.text and not (await db_session.scalars(select(User))).all()
    done = await site.post("/auth/finaliser", data={"person": person(r), "firstname": "Léa", "birth_date": ADULT})
    assert done.status_code == 303 and done.headers["location"] == "/sante"
    user = await db_session.scalar(select(User))
    assert (user.email, user.email_verified, user.password_hash, user.firstname) == ("lea@gmail.com", True, None, "Léa")
    assert (await site.get("/settings")).status_code == 200
    await site.post("/auth/logout")
    assert (await come_back(site)).headers["location"] == "/sante"  # the second time, straight in


async def test_joins_the_account_of_an_address_the_provider_runs(site, db_session):
    user = await account(db_session)
    r = await come_back(site, "apple", email_verified="true")
    assert r.status_code == 303 and site.mails == [("lea@gmail.com", "Apple")]
    assert (await db_session.scalar(select(SigninIdentity))).user_id == user.id
    await db_session.refresh(user)
    assert user.password_hash


async def test_another_address_at_google_never_opens_an_account(site, db_session):
    await account(db_session, email="lea@example.org")
    r = await come_back(site, email="lea@example.org")
    assert r.status_code == 200 and "Connecte-toi avec ton mot de passe" in r.text
    assert (await db_session.scalar(select(SigninIdentity))) is None


async def test_an_account_made_in_someone_s_name_is_taken_back(site, db_session):
    user = await account(db_session, email_verified=False)
    db_session.add(Passkey(user_id=user.id, credential_id=b"x", public_key=b"y", name="?"))
    await db_session.commit()
    before = user.session_version or 0
    assert (await come_back(site)).status_code == 303
    await db_session.refresh(user)
    assert user.email_verified and user.password_hash is None and user.session_version == before + 1
    assert (await db_session.scalar(select(Passkey))) is None


@pytest.mark.parametrize("wrong", [{"nonce": "x"}, {"aud": "someone-else"}, {"iss": "https://evil.example"},
                                   {"exp": 1}, {"key": rsa.generate_private_key(public_exponent=65537, key_size=2048)}])
async def test_a_token_that_is_not_ours_opens_nothing(site, db_session, wrong):
    await account(db_session)
    r = await come_back(site, **wrong)
    assert r.status_code == 200 and "n’a pas abouti" in r.text


async def test_another_browser_s_answer_opens_nothing(site, db_session):
    await account(db_session)
    r = await site.get("/auth/google/start")
    asked = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    token = jwt.encode({"iss": "https://accounts.google.com", "aud": asked["client_id"], "sub": "p", "iat": time.time(),
                        "exp": time.time() + 60, "nonce": asked["nonce"], "email": "lea@gmail.com", "email_verified": True},
                       KEY, algorithm="RS256", headers={"kid": "k"})
    site.cookies.clear()
    r = await site.post("/auth/google/callback", data={"state": asked["state"], "id_token": token})
    assert "n’a pas abouti" in r.text


async def test_cancelled_there(site):
    r = await site.get("/auth/apple/start")
    asked = parse_qs(urlsplit(r.headers["location"]).query)
    r = await site.post("/auth/apple/callback", data={"state": asked["state"][0], "error": "user_cancelled_authorize"})
    assert r.status_code == 200 and "Apple n’a pas abouti" in r.text


async def test_in_the_app_the_sheet_goes_back_to_it(site, db_session):
    await account(db_session)
    link = (await site.post("/auth/app/begin/google")).json()["link"]
    ticket = urlsplit(link).fragment
    page = (await site.get(urlsplit(link).path)).text
    assert "/auth/google/start" in page and ticket
    r = await come_back(site, start=f"?ticket={ticket}")
    code = re.search(r'href="paceforge://signin\?code=([^"&]+)"', r.text).group(1)
    r = await site.get(f"/auth/app/finish?code={code}")
    assert r.headers["location"] == "/sante"


async def test_someone_without_a_password_can_choose_one(site, db_session):
    await account(db_session, password_hash=None)
    await come_back(site)
    page = (await site.get("/settings")).text
    assert 'href="/auth/forgot-password"' in page and "Aucun" in page
