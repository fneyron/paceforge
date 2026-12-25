"""Oura and WHOOP in the phone app (16 Dec. 2026): their rows only while their official connection is offered to the
account, the sign-in sheet through their official flow back to the app, « Synchroniser » queuing their pull,
« Déconnecter » erasing their data as Réglages does."""
from urllib.parse import parse_qs, urlsplit

from httpx import AsyncClient
from sqlalchemy import select

from app.config import settings
from app.models.health import HealthMetric
from tests.test_mobile import login
from tests.test_official_connectors_oura_whoop import (  # noqa: F401 (fixtures)
    D, _link, fake, no_commit, oura_on, queued, whoop_on)

NONCE = "d" * 64


async def _status(client: AsyncClient) -> dict:
    client.headers["Accept"] = "application/json"
    return (await client.get(f"/mobile/connections?nonce={NONCE}")).json()


async def test_closed_while_off_offered_once_active(client, test_user, monkeypatch):
    login(client, test_user)
    payload = await _status(client)
    assert "oura" not in payload["providers"] and "whoop" not in payload["details"]  # off: not a word
    assert (await client.post(f"/mobile/connections?nonce={NONCE}&provider=oura&action=link")).status_code == 400
    assert (await client.get("/mobile/oauth/whoop")).status_code == 404
    monkeypatch.setattr(settings, "OURA_ENABLED", True)
    monkeypatch.setattr(settings, "OURA_CLIENT_ID", "oura-client")
    monkeypatch.setattr(settings, "OURA_CLIENT_SECRET", "oura-secret")
    payload = await _status(client)
    assert payload["official"]["oura"] and "oura" not in payload.get("closed", {})
    assert "whoop" not in payload["providers"]
    r = await client.post(f"/mobile/connections?nonce={NONCE}&provider=oura&action=link")
    assert r.json()["link"].startswith(f"{settings.BASE_URL.rstrip('/')}/mobile/oauth/oura#")
    # a pilot that leaves this account out: closed again
    monkeypatch.setattr(settings, "OFFICIAL_CONNECTORS_PILOT_USERS", str(test_user.id + 1000))
    assert (await _status(client))["closed"]["oura"]


async def test_the_sheet_starts_their_official_flow_and_returns_to_the_app(client, db_session, test_user, oura_on,
                                                                           whoop_on, no_commit):
    from app.services import health_consent

    login(client, test_user)
    test_user.health_consent_at = None
    await db_session.flush()
    for provider, name in (("oura", "Oura"), ("whoop", "WHOOP")):
        r = await client.post(f"/mobile/connections?nonce={NONCE}&provider={provider}&action=link")
        ticket = r.json()["link"].split("#", 1)[1]
        async with AsyncClient(transport=client._transport, base_url="https://test") as sheet:
            r = await sheet.post(f"/mobile/oauth/{provider}", data={"ticket": ticket})
            assert r.headers["location"] == f"/mobile/oauth/{provider}/confirm"
            confirm = (await sheet.get(r.headers["location"])).text
            assert f"Connecter {name}" in confirm and f"/connect/{provider}?next=app" in confirm
            assert ('action="/sante/consentement"' in confirm) is (provider == "oura")  # health data: consent first
            health_consent.record(test_user)
            await db_session.flush()
            r = await sheet.get(f"/connect/{provider}?next=app")
            state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
            r = await sheet.get(f"/connect/{provider}/callback?error=access_denied&state={state}")
            assert r.headers["location"] == f"paceforge://devices?connection={provider}&result=cancelled"


async def test_sync_queues_their_pull_and_disconnect_erases(client, db_session, test_user, oura_on, whoop_on, fake,
                                                            queued, no_commit):
    login(client, test_user)
    conn = await _link(db_session, test_user, "oura")
    db_session.add(HealthMetric(user_id=test_user.id, date=D, metric="sleep", value=420, source="Oura"))
    await db_session.flush()
    payload = await _status(client)
    assert payload["providers"]["oura"] == "connected" and "oura" not in payload.get("closed", {})
    assert payload["details"]["oura"]["notice"] == "Déconnecter supprime tes données Oura de PaceForge."
    r = await client.post(f"/mobile/connections?nonce={NONCE}&provider=oura&action=sync")
    assert r.json()["result"] == "Synchronisation lancée." and queued["oura_sync"] == [[conn.id, False]]
    r = await client.post(f"/mobile/connections?nonce={NONCE}&provider=oura&action=disconnect")
    assert r.json()["result"] == "Oura déconnecté. Tes données Oura sont supprimées de PaceForge."
    assert r.json()["providers"]["oura"] == "disconnected"
    assert not (await db_session.execute(select(HealthMetric.id).where(HealthMetric.source == "Oura"))).first()
    r = await client.post(f"/mobile/connections?nonce={NONCE}&provider=whoop&action=sync")
    assert r.json()["result"] == "WHOOP n’est pas connecté."


async def test_wahoo_signs_in_through_the_sheet_too(client, db_session, test_user, no_commit, monkeypatch):
    """Its « Connecter » used to open the phone's browser, signed in to nothing (25 Dec. 2026)."""
    login(client, test_user)
    assert "wahoo" not in (await _status(client))["providers"]
    monkeypatch.setattr(settings, "WAHOO_CLOUD_ENABLED", True)
    monkeypatch.setattr(settings, "WAHOO_CLOUD_CLIENT_ID", "wahoo-client")
    monkeypatch.setattr(settings, "WAHOO_CLOUD_CLIENT_SECRET", "wahoo-secret")
    test_user.health_consent_at = None  # activities only: no consent to health data asked
    await db_session.flush()
    payload = await _status(client)
    assert payload["official"]["wahoo"] and payload["providers"]["wahoo"] == "disconnected"
    r = await client.post(f"/mobile/connections?nonce={NONCE}&provider=wahoo&action=link")
    ticket = r.json()["link"].split("#", 1)[1]
    async with AsyncClient(transport=client._transport, base_url="https://test") as sheet:
        r = await sheet.post("/mobile/oauth/wahoo", data={"ticket": ticket})
        confirm = (await sheet.get(r.headers["location"])).text
        assert 'href="/connect/wahoo?next=app"' in confirm and "/sante/consentement" not in confirm
        r = await sheet.get("/connect/wahoo?next=app")
        state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
        r = await sheet.get(f"/connect/wahoo/callback?error=access_denied&state={state}")
        assert r.headers["location"] == "paceforge://devices?connection=wahoo&result=cancelled"
