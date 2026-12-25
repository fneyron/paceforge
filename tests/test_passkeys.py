"""Signing in without a password (docs/connexion-sans-mot-de-passe.md): a passkey made in Réglages opens the account on
the site and in the phone app; nothing else does. The device is a software one: the real checks run on its answers."""
import hashlib
import json
import re
import secrets
import struct
from urllib.parse import parse_qs, urlsplit

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import select
from webauthn.helpers import bytes_to_base64url

from app.config import settings
from app.models import Passkey, User
from app.services.auth import hash_password

SITE = "https://paceforge.test"
PASSWORD = "un-bon-mot-de-passe"


class Device:
    """What a phone does with a passkey, its private key kept here."""

    def __init__(self, origin: str = SITE):
        self.key, self.id, self.origin = ec.generate_private_key(ec.SECP256R1()), secrets.token_bytes(16), origin

    def _said(self, kind: str, challenge: str) -> bytes:
        return json.dumps({"type": kind, "challenge": challenge, "origin": self.origin, "crossOrigin": False}).encode()

    def _data(self, rp: str, flags: int, more: bytes = b"") -> bytes:
        return hashlib.sha256(rp.encode()).digest() + bytes([flags]) + struct.pack(">I", 0) + more

    def make(self, options: dict, flags: int = 0x45) -> dict:
        at = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: at.x.to_bytes(32, "big"), -3: at.y.to_bytes(32, "big")})
        data = self._data(options["rp"]["id"], flags, bytes(16) + struct.pack(">H", 16) + self.id + cose)
        return {"id": bytes_to_base64url(self.id), "rawId": bytes_to_base64url(self.id), "type": "public-key", "response": {
            "clientDataJSON": bytes_to_base64url(self._said("webauthn.create", options["challenge"])),
            "attestationObject": bytes_to_base64url(cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data}))}}

    def answer(self, options: dict, flags: int = 0x05) -> dict:
        said, data = self._said("webauthn.get", options["challenge"]), self._data(options["rpId"], flags)
        signature = self.key.sign(data + hashlib.sha256(said).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": bytes_to_base64url(self.id), "rawId": bytes_to_base64url(self.id), "type": "public-key", "response": {
            "clientDataJSON": bytes_to_base64url(said), "authenticatorData": bytes_to_base64url(data),
            "signature": bytes_to_base64url(signature)}}


@pytest.fixture
async def athlete(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "BASE_URL", SITE)
    client.base_url = SITE  # the session cookie is Secure
    sent = []
    monkeypatch.setattr("app.routers.signin.send_passkey_added_email", lambda *a: sent.append(a))
    user = User(email="lea@example.org", firstname="Léa", email_verified=True, password_hash=hash_password(PASSWORD))
    db_session.add(user)
    await db_session.commit()
    user.mails = sent
    return user


async def password_login(client):
    r = await client.post("/auth/login", data={"email": "lea@example.org", "password": PASSWORD})
    assert r.status_code == 302 and r.headers["location"] == "/sante"


async def add(client, device: Device, **kw):
    asked = (await client.post("/settings/passkeys/options")).json()
    return await client.post("/settings/passkeys", json={"state": asked["state"],
                                                         "credential": device.make(asked["options"], **kw)})


async def passkey_login(client, device: Device, **more):
    asked = (await client.post("/auth/passkey/options")).json()
    return await client.post("/auth/passkey/login", json={"state": asked["state"],
                                                          "credential": device.answer(asked["options"]), **more})


async def signed_in(client) -> bool:
    return (await client.get("/settings", follow_redirects=False)).status_code == 200


async def test_a_passkey_made_in_reglages_opens_the_account(client, db_session, athlete):
    device = Device()
    await password_login(client)
    assert "Non activé" in (await client.get("/settings")).text
    assert (await add(client, device)).json() == {"ok": True}
    assert athlete.mails == [("lea@example.org", "Appareil")]
    page = (await client.get("/settings")).text
    assert "Activé" in page and 'aria-label="Retirer Appareil"' in page
    client.cookies.clear()
    assert not await signed_in(client)
    r = await passkey_login(client, device, next="simulator")
    assert r.json() == {"next": "/simulator"}
    assert await signed_in(client)


async def test_removed_it_opens_nothing_and_the_device_is_told(client, db_session, athlete):
    device = Device()
    await password_login(client)
    await add(client, device)
    page = (await client.get("/settings")).text
    action = re.search(r'action="(/settings/passkeys/\d+/delete)"', page)[1]
    assert (await client.post(action)).status_code == 403  # without the page's token
    token = re.search(r'name="csrf_token" value="([^"]+)"', page)[1]
    assert (await client.post(action, data={"csrf_token": token})).status_code == 303
    client.cookies.clear()
    r = await passkey_login(client, device)
    assert r.status_code == 400 and r.json()["unknown"] is True
    assert not await signed_in(client)


async def test_what_is_refused(client, db_session, athlete):
    device = Device()
    # nobody signed in: no passkey to make
    assert (await client.post("/settings/passkeys/options", follow_redirects=False)).status_code == 303
    await password_login(client)
    assert (await add(client, Device("https://paceforge.fr.exemple.com"))).status_code == 400  # a copied page
    assert (await add(client, device, flags=0x41)).status_code == 400  # neither face, finger nor code asked
    await add(client, device)
    client.cookies.clear()
    asked = (await client.post("/auth/passkey/options")).json()
    copied = Device("https://paceforge.fr.exemple.com")
    copied.key, copied.id = device.key, device.id
    assert (await client.post("/auth/passkey/login", json={"state": asked["state"], "credential": copied.answer(
        asked["options"])})).status_code == 400
    # another key under the same id
    asked = (await client.post("/auth/passkey/options")).json()
    forged = Device()
    forged.id = device.id
    assert (await client.post("/auth/passkey/login", json={"state": asked["state"], "credential": forged.answer(
        asked["options"])})).status_code == 400
    for wrong in ({}, {"id": bytes_to_base64url(device.id)}, {"id": bytes_to_base64url(device.id), "response": "x"}):
        asked = (await client.post("/auth/passkey/options")).json()
        assert (await client.post("/auth/passkey/login", json={"state": asked["state"], "credential": wrong})
                ).status_code == 400, wrong
    assert not await signed_in(client)
    # an answer serves once
    asked = (await client.post("/auth/passkey/options")).json()
    body = {"state": asked["state"], "credential": device.answer(asked["options"])}
    assert (await client.post("/auth/passkey/login", json=body)).status_code == 200
    client.cookies.clear()
    assert (await client.post("/auth/passkey/login", json=body)).status_code == 400
    assert (await client.post("/auth/passkey/login", json=body, headers={"origin": "https://exemple.com"})).status_code == 403


async def test_a_reset_password_removes_every_passkey(client, db_session, athlete, monkeypatch):
    monkeypatch.setattr("app.routers.auth.send_password_changed_email", lambda *a: True)
    sent = []
    monkeypatch.setattr("app.routers.auth.send_password_reset_email", lambda to, token: sent.append(token))
    await password_login(client)
    await add(client, Device())
    await client.post("/auth/forgot-password", data={"email": "lea@example.org"})
    r = await client.post("/auth/reset-password", data={"token": sent[0], "password": "un-autre-mot-de-passe"})
    assert r.status_code == 302
    assert (await db_session.scalars(select(Passkey))).all() == []


def _code(answer) -> str:
    where = answer.json()["next"]
    assert where.startswith("paceforge://signin?code=")
    return parse_qs(urlsplit(where).query)["code"][0]


async def test_the_app_signs_in_through_the_system_sheet(client, db_session, athlete):
    device = Device()
    await password_login(client)
    await add(client, device)
    client.cookies.clear()

    async def sheet() -> tuple[dict, str]:
        """The app's page asks for the link; the sheet, which has none of its cookies, signs in and closes."""
        client.cookies.clear()
        link = (await client.post("/auth/app/begin/passkey")).json()["link"]
        assert link.startswith(f"{SITE}/mobile/signin/passkey#")
        page = dict(client.cookies)
        client.cookies.clear()
        assert "data-passkey-sheet" in (await client.get("/mobile/signin/passkey")).text
        code = _code(await passkey_login(client, device, app=link.split("#")[1]))
        assert not await signed_in(client), "the sheet itself is signed in to nothing"
        client.cookies.clear()
        return page, code

    page, code = await sheet()
    # a code seen elsewhere (another app, another browser) opens nothing
    r = await client.get("/auth/app/finish", params={"code": code})
    assert r.headers["location"] == "/auth/login" and not await signed_in(client)
    client.cookies.update(page)
    r = await client.get("/auth/app/finish", params={"code": code})
    assert r.status_code == 303 and r.headers["location"] == "/sante"
    assert await signed_in(client)
    client.cookies.clear()
    client.cookies.update(page)
    assert (await client.get("/auth/app/finish", params={"code": code})).headers["location"] == "/auth/login"  # once
    # a link of another time: the sheet closes on « expire »
    assert (await passkey_login(client, device, app="vieux")).json() == {"next": "paceforge://signin?resultat=expire"}


async def test_the_app_makes_its_passkey_in_the_sheet(client, db_session, athlete):
    await password_login(client)
    link = (await client.post("/settings/passkeys/app")).json()["link"]
    assert link.startswith(f"{SITE}/mobile/signin/ajouter#")
    client.cookies.clear()
    ticket = link.split("#")[1]
    r = await client.post("/mobile/signin/ajouter", data={"ticket": ticket})
    assert r.headers["location"] == "/mobile/signin/ajouter/compte"
    shown = (await client.get("/mobile/signin/ajouter/compte")).text
    assert "lea@example.org" in shown and "paceforge://signin?resultat=ok" in shown
    assert (await add(client, Device())).status_code == 200
    client.cookies.clear()
    r = await client.post("/mobile/signin/ajouter", data={"ticket": ticket})  # once
    assert r.headers["location"] == "paceforge://signin?resultat=expire"


async def test_the_login_page_offers_it(client):
    page = (await client.get("/auth/login")).text
    assert 'autocomplete="username webauthn"' in page and "data-passkey-login" in page and "passkey.js" in page

