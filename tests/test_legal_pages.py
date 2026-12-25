"""The legal pages (mentions légales, CGU, the privacy policy), the public pages' landmarks and footer, and the
sign-in forms: labelled help, errors announced and tied to their field, the legal line, the intent carried from
« Créer mon plan » through sign-up to the race plans."""
import re

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models.user import User

LEGAL = ("/privacy", "/mentions-legales", "/cgu")
PUBLIC = ("/", "/methode") + LEGAL
AUTH = ("/auth/login", "/auth/register", "/auth/forgot-password", "/auth/reset-password?token=x",
        "/auth/check-email")


def _text(html: str) -> str:
    body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).replace("&nbsp;", " ").replace("&#8239;", " ")


async def test_legal_notice(client: AsyncClient):
    r = await client.get("/mentions-legales")
    assert r.status_code == 200
    text = _text(r.text)
    # the publisher is Hello Stay since 2026-11-15 (owner: « met Hello Stay en éditeur »), registry facts only
    for expected in ("PaceForge est édité par Hello Stay", "RCS de Paris sous le numéro 979\u00a0645\u00a0082",
                     "58 rue de Monceau, 75008 Paris", "au capital de 1\u00a0000\u00a0€", "+33\u00a06\u00a077\u00a093\u00a091\u00a014",
                     "Directeur de la publication : Florent Neyron, gérant",
                     "OVH SAS, 2 rue Kellermann, 59100 Roubaix, France", "+33 9 72 10 10 07",
                     "Gravelines", "Propriété du contenu"):
        assert expected in text, expected
    assert 'href="mailto:contact@paceforge.fr"' in r.text
    assert 'href="/privacy"' in r.text and 'href="/cgu"' in r.text


async def test_terms(client: AsyncClient):
    r = await client.get("/cgu")
    assert r.status_code == 200
    text = _text(r.text)
    for expected in ("gratuit", "tel quel, sans garantie", "estimations indicatives", "ta sécurité et tes décisions",
                     "n’est pas un dispositif médical", "ne remplace pas l’avis d’un médecin", "au moins 15 ans",
                     "supprimer à tout moment", "droit français"):
        assert expected in text, expected
    assert 'href="/privacy"' in r.text


async def test_privacy_policy_is_complete(client: AsyncClient):
    html = (await client.get("/privacy")).text
    text = _text(html)
    for expected in (
        "Hello Stay", "979\u00a0645\u00a0082", "Florent Neyron", "Finalité", "Base légale", "Durée",
        "Consentement explicite (art. 9.2.a RGPD)", "Intérêt légitime", "Contrat",
        "Apple Santé", "Health Connect", "tests de lactate", "masse grasse",
        "valable 24 h", "1 h", "90 jours", "8 semaines",
        "OVH SAS", "Gravelines", "Strava", "États-Unis, hors UE", "COROS", "Garmin", "Open-Meteo", "Overpass",
        "OpenFreeMap", "CARTO", "Amazon Web Services",
        "Télécharger mes données", "retirer ton consentement", "rectifier", "limitation", "opposer", "directives", "CNIL",
        "sous un mois", "15 ans", "Pas de décision automatique", "paceforge_session", "pf_known", "ancien outil nutrition",
    ):
        assert expected in text, expected
    assert 'href="/mobile/privacy"' in html and 'href="https://www.cnil.fr"' in html
    assert "mailto:contact@paceforge.fr" in html
    # what is not true must not be said: no error tracker in production, no off-site backup yet
    assert "Sentry" not in html and "copie chiffrée" not in html
    assert "sans être utilisé, jusqu’à sa refonte" not in text


async def test_the_phone_privacy_page_agrees(client: AsyncClient):
    html = (await client.get("/mobile/privacy")).text
    assert "consentement" in html and 'href="/privacy"' in html


async def test_the_policy_says_what_is_true_now(client: AsyncClient):
    """2026-10-31: the consent's own list and text, the profile's weight and max HR and their basis, COROS « Monde »
    in the United States, the phone's 180 days, the browser's storage keys, the export from a browser, Strava read
    only."""
    from app.routers.mobile import TOKEN_LIFETIME
    from app.services import health_consent

    html = (await client.get("/privacy")).text
    text = _text(html)
    assert health_consent.DATA[1:] in text and "VO2" not in text
    for paragraph in health_consent.TEXT:
        assert _text(paragraph) in text
    for expected in ("Profil sportif (Réglages)", "Poids, sexe, date de naissance et FC maximale que tu saisis", "Monde (États-Unis)",
                     f"expire {TOKEN_LIFETIME.days} jours après son dernier envoi", "pf.map3d",
                     "pf-view", "depuis un navigateur (pas dans l’app du téléphone)", "accès en lecture seule",
                     "Refuser et effacer", "Mise à jour le 25 décembre 2026"):
        assert expected in text, expected
    # the feel left (2026-10-31): no longer collected, its answers given before still said where they are
    plain = text.replace("\xa0", " ")
    assert "ressenti" not in health_consent.DATA and "noter ton ressenti" not in plain
    assert ("Les réponses au « Ressenti du jour » notées jusqu’au 31 octobre 2026, fonction retirée depuis, restent "
            "enregistrées jusqu’au retrait de ton consentement ou la suppression de ton compte") in plain
    assert "elles figurent dans « Télécharger mes données »" in plain
    # collecting less (the feel) needed no new consent; collecting more (the muscle tests, 2026-12-18; the skin temperature, 2026-12-25) does
    assert health_consent.HEALTH_CONSENT_VERSION.startswith("2026-12-25") and "tests musculaires" in health_consent.DATA
    assert "température de peau" in health_consent.DATA


async def test_the_browser_storage_named_by_the_policy_is_all_there_is():
    import pathlib

    root = pathlib.Path(__file__).parents[1] / "app"
    keys = set()
    for path in [*root.glob("static/js/*.js"), *root.glob("templates/**/*.html")]:
        keys |= set(re.findall(r"localStorage\.(?:get|set|remove)Item\('([^']+)'", path.read_text()))
    assert keys == {"pf.map3d"}, keys


async def test_the_phone_privacy_page_has_its_own_title_and_a_public_first_link(client: AsyncClient):
    from app.services import health_consent

    html = (await client.get("/mobile/privacy")).text
    assert "<title>Confidentialité de l’app · PaceForge</title>" in html and '<meta name="description"' in html
    first = re.search(r'<main>\s*<a href="([^"]+)"', html)[1]
    assert first == "/privacy"  # never the login, for a reader signed out
    assert all(_text(paragraph) in _text(html) for paragraph in health_consent.TEXT)
    assert "Ressenti" not in html and "ressenti" not in html  # the feel left the app (2026-10-31)
    visible = re.sub(r"<[^>]+>", " ", re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S))
    assert not re.search(r"\w ([:;?!])", visible), "a plain space before : ; ? !"


async def test_terms_say_how_they_change_and_how_the_service_would_end(client: AsyncClient):
    text = _text((await client.get("/cgu")).text)
    assert "annoncée dans l’app ou par e-mail" in text and "sa date figure en haut de cette page" in text
    assert "prévenu à l’avance, le temps de télécharger tes données" in text


@pytest.mark.parametrize("path", LEGAL)
async def test_the_legal_pages_go_back_where_they_were_opened(client: AsyncClient, path):
    html = (await client.get(path)).text
    # static/js/back.js turns it into the page it was opened from (tests/browser/back.cjs); the home page otherwise
    assert re.search(r'<a href="/" class="pf-back">.*?Accueil</a>', html) and "/static/js/back.js" in html


@pytest.mark.parametrize("path", PUBLIC + ("/nowhere",) + AUTH)
async def test_public_pages_have_one_main_landmark_and_the_legal_footer(client: AsyncClient, path):
    r = await client.get(path)
    html = r.text
    assert html.count("<main") == 1 and '<main id="main-content" tabindex="-1"' in html, path
    if path != "/nowhere":
        footer = html[html.rfind("<footer"):]
        for link in ('href="/privacy"', 'href="/cgu"', 'href="/mentions-legales"', 'href="mailto:contact@paceforge.fr"'):
            assert link in footer, (path, link)
    assert "gmail" not in html


@pytest.mark.parametrize("path", PUBLIC + ("/nowhere",))
async def test_public_header_pages_offer_the_skip_link(client: AsyncClient, path):
    html = (await client.get(path)).text
    assert '<a href="#main-content" class="pf-skip-link">Aller au contenu</a>' in html


async def test_landing_promises_only_what_it_does(client: AsyncClient):
    text = _text((await client.get("/")).text)
    # Garmin only once its official connection is open (the former e-mail and password login closed on 4 Dec. 2026)
    assert "Gratuit · COROS · Strava en option" in text and "Garmin" not in text
    assert "COROS, Garmin ou Strava" not in text
    assert "Ton compte a été supprimé." not in text


async def test_landing_confirms_an_account_deletion(client: AsyncClient):
    html = (await client.get("/?account_deleted=1")).text
    assert re.search(r'role="status">Ton compte a été supprimé\.<', html)


async def test_methode_headings_keep_their_words_apart(client: AsyncClient):
    text = _text((await client.get("/methode")).text)
    for name in ("La pente", "La fatigue", "La nuit", "Tes arrêts"):
        assert f"{name} sur courses réelles" in text and f"{name}sur" not in text


async def test_methode_sign_up_leads_to_the_plans(client: AsyncClient):
    html = (await client.get("/methode")).text
    assert 'href="/auth/register?next=simulator"' in html


async def test_register_form_is_labelled_and_states_its_rule(client: AsyncClient):
    html = (await client.get("/auth/register")).text
    assert 'autocomplete="given-name"' in html and 'autocomplete="family-name"' in html
    assert 'autocomplete="email"' in html and 'autocomplete="new-password"' in html
    assert re.search(r'for="lastname"[^>]*>Nom <span[^>]*>\(facultatif\)</span>', html)
    assert 'aria-describedby="password-help"' in html and '<p id="password-help" class="pf-field-help">8 caractères minimum.</p>' in html
    assert "placeholder=\"8 caractères minimum\"" not in html
    assert 'autofocus' in html and 'role="alert"' not in html and "aria-invalid" not in html
    legal = re.search(r"En créant un compte, tu acceptes .*?</p>", html, re.S)[0]
    assert 'href="/cgu"' in legal and 'href="/privacy"' in legal and "politique de confidentialité" in legal
    nbsp = "\N{NO-BREAK SPACE}"
    assert _text(legal).strip() == (f"En créant un compte, tu acceptes les CGU et confirmes avoir au moins 15{nbsp}ans. "
                                    f"Tes données{nbsp}: politique de confidentialité .")  # the CGU only are accepted


async def test_register_errors_are_announced_on_their_field(client: AsyncClient, test_user, db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    test_user.email = "taken@x.fr"
    await db_session.flush()
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        html = (await c.post("/auth/register", data={"birth_date": "1990-05-17", "email": "taken@x.fr", "password": "pw-12345678"})).text
        assert '<div id="form-error" class="mb-4 pf-note !text-danger" role="alert">' in html
        email = re.search(r'<input type="email"[^>]*>', html, re.S)[0]
        assert 'aria-invalid="true"' in email and 'aria-describedby="form-error"' in email
        assert "autofocus" not in html
        html = (await c.post("/auth/register", data={"birth_date": "1990-05-17", "email": "new@x.fr", "password": "short"})).text
        password = re.search(r'<input type="password"[^>]*>', html, re.S)[0]
        assert 'aria-invalid="true"' in password and 'aria-describedby="password-help form-error"' in password


async def test_login_errors_are_announced_on_both_fields(client: AsyncClient):
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        html = (await c.post("/auth/login", data={"email": "nobody@x.fr", "password": "wrong-password"})).text
    assert 'id="form-error"' in html and 'role="alert"' in html and "autofocus" not in html
    for field in re.findall(r'<input type="(?:email|password)"[^>]*>', html, re.S):
        assert 'aria-invalid="true"' in field and 'aria-describedby="form-error"' in field
    assert 'autocomplete="current-password"' in html


async def test_reset_form_states_its_rule(client: AsyncClient):
    html = (await client.get("/auth/reset-password?token=x")).text
    assert 'autocomplete="new-password"' in html and 'aria-describedby="password-help"' in html


async def test_create_my_plan_lands_on_the_plans_after_the_first_login(client: AsyncClient, db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    sent = []
    monkeypatch.setattr("app.routers.auth.send_verification_email", lambda email, token: sent.append(token) or True)
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        page = (await c.get("/auth/register?next=simulator")).text
        assert '<input type="hidden" name="next" value="simulator">' in page
        form = {"birth_date": "1990-05-17", "email": "plan@x.fr", "password": "pw-12345678", "next": "simulator"}
        assert (await c.post("/auth/register", data=form)).status_code == 302
        assert "Email vérifié" in (await c.get("/auth/verify-email", params={"token": sent[0]})).text
        assert 'value="simulator"' in (await c.get("/auth/login")).text
        r = await c.post("/auth/login", data={"email": "plan@x.fr", "password": "pw-12345678"})
        assert r.status_code == 302 and r.headers["location"] == "/simulator"
        # used once: the next login goes home
        await c.post("/auth/logout")
        r = await c.post("/auth/login", data={"email": "plan@x.fr", "password": "pw-12345678"})
        assert r.headers["location"] == "/sante"
    assert (await db_session.execute(select(User).where(User.email == "plan@x.fr"))).scalar_one().email_verified


@pytest.mark.parametrize("next_value", ["https://evil.example/", "//evil.example", "/settings", "javascript:x"])
async def test_only_known_destinations_follow_a_sign_up(client: AsyncClient, db_session, monkeypatch, next_value):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    monkeypatch.setattr("app.routers.auth.send_verification_email", lambda *a: True)
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        assert 'name="next"' not in (await c.get("/auth/register", params={"next": next_value})).text
        await c.post("/auth/register", data={"birth_date": "1990-05-17", "email": "x@x.fr", "password": "pw-12345678", "next": next_value})
        user = (await db_session.execute(select(User).where(User.email == "x@x.fr"))).scalar_one()
        user.email_verified = True
        await db_session.flush()
        r = await c.post("/auth/login", data={"email": "x@x.fr", "password": "pw-12345678", "next": next_value})
        assert r.headers["location"] == "/sante"
