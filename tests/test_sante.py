"""Santé v4 (SANTE_V4_SPEC.md): one page, WHOOP/Oura-like, from past
activities and the nights only. The routes (login, not connected, no data
yet, a failure, the old views' links, the old range swap, the opening
sync), Santé kept in both navs alongside the
daily dashboard, the owner's 8 Oct 2026 as a fixture (his real COROS nights,
the Transjeju 100M as a plain activity: 02/10 21:00 in Korea, 16h53), a rich
Garmin wearer, an empty user, and what must never come back: tabs, the
check-in, a race chip or flag, « séance », the filler sentences."""

import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from html import unescape
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import Activity
from app.models.health import HealthMetric
from app.models.lactate import LactateTest
from app.models.route import Route
from app.models.user import User
from app.services import nights as nt
from app.services import sante
from tests import test_coros
from tests.owner_v4 import D8, seed_owner_v4
from tests.test_coros import _link
from tests.test_nights import night_rows

# the COROS test fixtures (a linked athlete, commits turned into flushes)
as_user, no_commit = test_coros.as_user, test_coros.no_commit
ROOT = Path(__file__).resolve().parent.parent
BRAND = ("Récup COROS", "calculée par COROS", "Training Readiness", "Body Battery", "Score de sommeil", "×1,",
         "forte hausse", "84 %", "VO2", "Stress de jour", "fatigue %", "Fraîcheur")
NEVER = ("pas jugée", "autour de la course",
         "Comment je vais", "⚑", "J‑", "Jour de course", "Footing facile", "Reprise",
         "Forme du jour", "Cœur la nuit",
         # v4.1: no sync status (Réglages'), no Charge card (Activités'), no unlabelled tick on the Charge ring
         "pas encore reçue", "Charge · 14 jours", 'id="charge"',
         "pf-ring-tick", "pf-sync-btn",
         # v4.4 (owner: « Sommeil 100, Charge récente 20 avec les donuts au-dessus, on comprend rien »): no
         # sub-score, no « Détail du score », no Charge; 2026-10-08 (« Fais comme WHOOP »): three dials, no single
         # ring with its state's word next to it, no « En bref » rows
         "Détail du score", "Pas encore dans le score", "pf-contrib", "pf-ring-charge",
         'class="pf-rings"', "En bref", "pf-fact", "pf-sante-top", "pf-state-word", "pf-nhero")


def _add(db: AsyncSession, user: User, metric: str, d: date, value: float, details=None, source="COROS"):
    db.add(HealthMetric(user_id=user.id, date=d, metric=metric, value=value, source=source, details=details,
                        n_samples=1))


def _main(html: str) -> str:
    """The page's own content (the top bar and the tab bar left out)."""
    return html.split('id="main-content"', 1)[1].split("</main>", 1)[0]


def _visible(html: str) -> str:
    """The values a reader sees before opening anything: no script, no closed fold, no chart axis (the SVGs'
    tick labels are a scale, not a value), no tag, no aria attribute."""
    from html.parser import HTMLParser

    html = re.sub(r"<dialog\b.*?</dialog>", "", html, flags=re.S)  # a closed dialog: seen once opened only

    class Visible(HTMLParser):
        def __init__(self):
            super().__init__()
            self.folds, self.skip, self.text = [], 0, []

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "svg"):
                self.skip += 1
            if tag == "details":
                self.folds.append({"open": "open" in dict(attrs), "summary": False})
            elif tag == "summary" and self.folds:
                self.folds[-1]["summary"] = True

        def handle_endtag(self, tag):
            if tag in ("script", "svg"):
                self.skip -= 1
            if tag == "details":
                self.folds.pop()
            elif tag == "summary" and self.folds:
                self.folds[-1]["summary"] = False

        def handle_data(self, data):
            if not self.skip and all(f["open"] or f["summary"] for f in self.folds):
                self.text.append(data)

    parser = Visible()
    parser.feed(_main(html))
    return " ".join(parser.text)


@pytest.fixture
def on_owner_day(monkeypatch):
    """The page's « today » is 8 Oct 2026 (the athlete's date in Korea)."""
    async def today(*a, **k):
        return D8
    monkeypatch.setattr(sante, "athlete_today", today)


# ── routes ──────────────────────────────────────────────────────────────────

async def test_sante_requires_login(client: AsyncClient):
    r = await client.get("/sante")
    assert r.status_code == 303 and r.headers["location"] == "/auth/login"
    r = await client.get("/sante/sommeil?r=90")
    assert r.status_code == 303


async def test_not_connected(as_user: AsyncClient, test_user: User):
    test_user.strava_access_token = None  # a new account: nothing linked
    page = (await as_user.get("/sante")).text
    # an example of the page, said so, over one way to link a source: every service is a row of Réglages
    assert "Bienvenue" in page and ">Exemple<" in page and page.count("pf-ring-value") == 3
    assert "Relier ma montre" in page and 'href="/settings#connections"' in page and "COROS" not in page
    assert 'href="/mobile/devices"' in page  # the app opens the phone's health permission at once (mobile/App.tsx)
    assert "Commencer par mon plan" in page and "sante-sync" not in page
    assert "/coros/connect" not in page and "Synchroniser maintenant" not in page  # connecting happens in Réglages
    assert 'role="tablist"' not in page and "séance" not in page.lower()


async def test_connected_without_data_yet(as_user: AsyncClient, db_session: AsyncSession, test_user: User):
    await _link(db_session, test_user)
    page = (await as_user.get("/sante")).text
    assert "tes données arrivent" in page and "Relier ma montre" not in page and "first=1" in page
    assert "Synchroniser maintenant" not in page and "/sante/sync\"" not in page  # Réglages' (owner, 2026-10-08)


async def test_any_linked_source_is_awaited_and_its_first_data_reload_the_page(as_user: AsyncClient,
                                                                               db_session: AsyncSession, test_user: User):
    """A phone (or Strava, or an official link) linked and nothing received yet: never asked to link again; the page
    asks quietly until something arrives, then reloads; it stops after FIRST_POLLS."""
    from app.models.mobile import MobileDevice
    from app.routers.sante import FIRST_POLLS

    assert "tes données arrivent" in (await as_user.get("/sante")).text  # Strava, its first import still to run
    test_user.initial_sync_done = True
    page = (await as_user.get("/sante")).text  # it brought nothing: said, and the way to link another source
    assert "rien reçu pour l’instant" in page and "Relier ma montre" in page and "sante-sync" not in page
    test_user.strava_access_token = None
    phone = MobileDevice(user_id=test_user.id, platform="ios", expires_at=datetime.now(timezone.utc))
    db_session.add(phone)
    await db_session.commit()
    assert "Relier ma montre" in (await as_user.get("/sante")).text  # its pairing never finished: not linked
    phone.token_hash = "f" * 64
    await db_session.commit()
    page = (await as_user.get("/sante")).text
    assert "tes données arrivent" in page and "Relier ma montre" not in page and page.count('id="sante-sync"') == 1
    poll = re.search(r'hx-get="(/sante/sync-status[^"]+)"', page).group(1).replace("&amp;", "&")
    r = await as_user.get(poll)
    assert "hx-refresh" not in r.headers and "n=1" in r.text and "first=1" in r.text
    r = await as_user.get(re.sub(r"n=\d+", f"n={FIRST_POLLS}", poll))
    assert "hx-get" not in r.text
    await _seed_rows(db_session, test_user, night_rows([0], today=date(2026, 10, 8), source="COROS",
                                                       hr_method="coros_sleep_summary"))
    await db_session.commit()
    assert (await as_user.get(poll)).headers["hx-refresh"] == "true"


async def test_a_phone_linked_for_a_day_that_sent_nothing_is_not_awaited(as_user: AsyncClient, db_session: AsyncSession,
                                                                         test_user: User):
    from app.models.mobile import MobileDevice

    test_user.strava_access_token = None
    now = datetime.now(timezone.utc)
    db_session.add(MobileDevice(user_id=test_user.id, platform="ios", expires_at=now, token_hash="f" * 64,
                                created_at=now - timedelta(days=2)))
    await db_session.commit()
    page = (await as_user.get("/sante")).text
    assert "rien reçu pour l’instant" in page and "tes données arrivent" not in page and "sante-sync" not in page


async def test_a_failure_is_not_shown_as_not_connected(as_user: AsyncClient, db_session: AsyncSession,
                                                       test_user: User, monkeypatch):
    await _link(db_session, test_user)

    async def boom(*a, **k):
        raise ValueError("bad row")
    monkeypatch.setattr("app.routers.sante.health_page", boom)
    page = (await as_user.get("/sante")).text
    assert "Impossible d'afficher tes données" in page and "Relier ma montre" not in page


async def test_the_old_views_land_on_the_one_page(as_user: AsyncClient, db_session: AsyncSession, test_user: User):
    """?vue=… (Aujourd'hui, Sommeil, Entraînement, Course, Tendances) and the old range swap land on /sante, at
    the section that holds what is left of them; the sleep range (14 or 90) is kept. No race is read for it."""
    db_session.add(Route(user_id=test_user.id, name="Trail des Glaciers", total_distance_km=42,
                         race_date=(date.today() + timedelta(days=5)).isoformat(), start_hour=5, start_minute=0))
    await db_session.flush()
    for url, where in (("/sante?vue=sommeil", "/sante#sommeil"), ("/sante?vue=sommeil&r=90", "/sante?r=90#sommeil"),
                       ("/sante?vue=entrainement", "/sante"), ("/sante?vue=course", "/sante"),
                       ("/sante?vue=tendances", "/sante"), ("/sante?vue=aujourdhui", "/sante"),
                       ("/sante?vue=sommeil&r=365", "/sante#sommeil")):
        r = await as_user.get(url)
        assert r.status_code == 302 and r.headers["location"] == where, url
    r = await as_user.get("/sante/sommeil?r=90")
    assert r.status_code == 303 and r.headers["location"] == "/sante?r=90#sommeil"
    # an htmx call (a v3 page left open): a full navigation, never the whole page pasted inside the old one (REG-1)
    r = await as_user.get("/sante/sommeil?r=90", headers={"HX-Request": "true"})
    assert r.status_code == 204 and r.headers["HX-Redirect"] == "/sante?r=90#sommeil" and not r.text


# ── Daily dashboard first ─────────────────────────────────────────────────────────────

async def test_sante_remains_in_both_navs(as_user: AsyncClient):
    """Santé · Coaching · Courses, in both navs (owner, 2026-11-25; the activities in Coaching, 2026-12-23)."""
    page = (await as_user.get("/activities")).text
    top = page.split('class="pf-nav"')[1].split("</nav>")[0]
    tabbar = page.split('class="pf-tabbar"')[1].split("</nav>")[0]
    for nav in (top, tabbar):
        assert re.findall(r'href="(/[a-z]+)"', nav) == ["/sante", "/coaching", "/simulator"]
        assert [m for m in re.findall(r"<span>([^<]+)</span>", nav)] == ["Santé", "Coaching", "Courses"]
    assert '<a href="/sante" class="pf-logo"' in page  # the logo goes home
    page = (await as_user.get("/sante")).text
    assert page.count('href="/sante" aria-current="page"') == 2


async def test_the_signed_in_home_is_sante(client: AsyncClient, db_session: AsyncSession, no_commit):
    from app.services.auth import hash_password, hash_token, verification_token

    token = verification_token()  # the email's; the table keeps its hash
    user = User(email="me@x.fr", password_hash=hash_password("pw-12345678"), email_verified=True,
                email_verify_token=hash_token(token))
    db_session.add(user)
    await db_session.flush()
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        assert (await c.get("/")).status_code == 200  # signed out: the public home, unchanged
        r = await c.post("/auth/login", data={"email": "me@x.fr", "password": "pw-12345678"})
        assert r.status_code == 302 and r.headers["location"] == "/sante"
        r = await c.get("/")
        assert r.status_code == 302 and r.headers["location"] == "/sante"
        r = await c.get("/auth/verify-email", params={"token": token})
        assert r.status_code == 302 and r.headers["location"] == "/sante"
        user.password_reset_token = hash_token("reset-1")
        user.password_reset_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
        await db_session.flush()
        r = await c.post("/auth/reset-password", data={"token": "reset-1", "password": "pw-87654321"})
        assert r.status_code == 302 and r.headers["location"] == "/sante"


async def test_a_strava_link_lands_on_sante_unless_it_said_where(client: AsyncClient, db_session: AsyncSession,
                                                                 no_commit, monkeypatch):
    from unittest.mock import AsyncMock

    from app.crypto import encrypt_secret
    from app.services.auth import hash_password
    from app.services.strava import StravaService
    from tests.test_settings_links import _callback

    monkeypatch.setattr(StravaService, "exchange_token", AsyncMock(return_value={
        "access_token": "at", "refresh_token": "rt", "expires_at": 2147483000,  # int32: PostgreSQL's column
        "athlete": {"id": 778, "firstname": "A", "lastname": "B", "profile": None}}))
    monkeypatch.setattr(StravaService, "create_webhook_subscription", AsyncMock(return_value=None))
    monkeypatch.setattr("app.tasks.initial_sync.initial_sync.delay", lambda uid: None)
    user = User(email="me@x.fr", password_hash=hash_password("pw-12345678"), email_verified=True,
                strava_client_id="4242", strava_client_secret_encrypted=encrypt_secret("s3cret"))
    db_session.add(user)
    await db_session.flush()
    async with AsyncClient(transport=client._transport, base_url="https://test") as c:
        await c.post("/auth/login", data={"email": "me@x.fr", "password": "pw-12345678"})
        await c.get("/auth/strava")
        r = await _callback(c, code="abc")
        assert r.status_code == 302 and r.headers["location"] == "/sante"
        await c.get("/auth/strava?next=settings")
        r = await _callback(c, code="abc")
        assert r.headers["location"] == "/settings#strava"  # an explicit « next » is kept


async def test_the_installed_app_opens_on_sante(as_user: AsyncClient, client: AsyncClient):
    """The phone app (the PWA manifest) starts on /sante; an app installed with the old start_url (/dashboard)
    lands there too; the error pages' button goes home, not to the races."""
    manifest = json.loads((ROOT / "app/static/manifest.json").read_text(encoding="utf-8"))
    assert manifest["start_url"] == "/sante"
    r = await as_user.get("/dashboard")
    assert r.status_code == 302 and r.headers["location"] == "/sante"
    for f in ("404.html", "500.html"):
        html = (ROOT / "app/templates" / f).read_text(encoding="utf-8")
        assert "Retour à mes courses" not in html and '<a href="/sante" class="pf-btn' in html, f
    r = await as_user.get("/nulle-part")
    assert r.status_code == 404 and "Retour à l'accueil" in r.text  # fixture overrides dependencies, not error-handler cookies


# ── the owner, 8 Oct 2026 ───────────────────────────────────────────────────

async def test_owner_8_october_state_and_score(db_session: AsyncSession, test_user: User):
    """The recorded Transjeju remains dated context. Five HRV nights and six night-HR nights are below the
    seven-night provisional threshold: no index, with progress counting only nights before the assessed week."""
    await seed_owner_v4(db_session, test_user)
    page = await sante.health_page(db_session, test_user.id, today=D8)
    st, s = page["state"], page["score"]
    assert st is None and s["value"] is None and s["parts"] == [] and s["absent"] == ["hrv", "hr"]
    assert s["missing"] == {"key": "building", "label": "repères en construction (2/7)", "n": 2, "required": 7,
                            "metric": "hrv"}
    assert page["line"] == "Pas de score ce matin : repères en construction (2/7)."
    from app.services import sante_training as st_
    sessions = await st_.load_sessions(db_session, test_user.id, D8)
    w = st_.effort_window(st_.efforts(sessions), D8)
    assert (w["tone"], w["days"], w["until"]) == ("warn", 5, date(2026, 10, 8))
    assert w["text"] == "fenêtre indicative jusqu'à J+5"


async def test_owner_nights_tags_and_no_band_yet(db_session: AsyncSession, test_user: User):
    """06/10 and 07/10 are D+3 and D+4 after the ultra: « après ultra » (D+1 → D+4, v4.2), they never fire the
    illness alert. 29/09 → 01/10 are his first nights in Korea, 7 zones east of Les Houches (his activities of
    18-19/09 at UTC+2, his nights at UTC+9): « décalage horaire », 7 nights from the first one (Janse van Rensburg
    2021). Every measured night counts in the bands (owner, 2026-10-08), but a band needs 7 nights: none yet (5 of
    VFC, 6 of FC de nuit, 6 of sleep)."""
    await seed_owner_v4(db_session, test_user)
    from app.services import sante_training as st

    sessions = await st.load_sessions(db_session, test_user.id, D8)
    nights = await nt.load_nights(db_session, test_user.id, D8, sessions=sessions, efforts=st.efforts(sessions))
    owned = {d: sorted(n.tags) for d, n in nights.items() if n.asleep is not None}
    assert owned == {date(2026, 9, 29): ["jetlag"], date(2026, 9, 30): ["jetlag"], date(2026, 10, 1): ["jetlag"],
                     date(2026, 10, 6): ["ultra"], date(2026, 10, 7): ["ultra"], D8: []}
    assert (nights[D8].asleep, nt.day_tst24(nights, D8), nights[D8].hrv, nights[D8].hr) == (516, 516, 99.7, 35.0)
    # his real nights before the race: PaceForge's own VFC from COROS's raw series (COROS says 90, 83, 80)
    assert [(nights[date(2026, 9, d)].hrv, nights[date(2026, 9, d)].hr) for d in (29, 30)] == [(86.8, 35.0),
                                                                                               (80.8, 35.0)]
    assert (nights[date(2026, 10, 1)].hrv, nights[date(2026, 10, 1)].hr) == (76.8, 36.0)
    for metric in ("hr", "hrv", "tst24"):
        assert nt.band(nights, metric, D8) is None and nt.normal(nights, metric, D8) is None
    assert [sum(1 for d in nights if nt.night_value(nights, d, m) is not None)
            for m in ("hrv", "hr", "tst24")] == [5, 6, 6]
    assert nt.illness_alert(nights, D8) is None


async def test_owner_dials_rows_and_sommeil(db_session: AsyncSession, test_user: User):
    """The approved mockup (2026-10-08, owner: « Fais comme WHOOP, ça doit rester simple »), on his fixture: three
    dials — Sommeil 100 % « suffisant » (8h36 of the 8-h need, in the sleep hue: owner, 2026-10-14: scientific basis
    — it was 96 % of a 9-h need, 8 h + 1 h owed since the race), Récupération empty « pas de score » (his baselines
    are building: it was 65 %), Entraînement 15h35 (moving time, as Activités) « 7 derniers jours » (his
    activities since 18/09 are 3 complete weeks: under the 4 of a usual week, so the 7 days' time itself, no arc,
    and no « Intensité » row: no usual week to weigh them against) — each a link to its card; the line says why
    there is no state; the cards say when the usual values come (a night counts a week after it)."""
    await seed_owner_v4(db_session, test_user)
    page = await sante.health_page(db_session, test_user.id, today=D8)
    assert [(d["key"], d["value"], d["unit"], d["label"], d["sub"], d["tone"], d["href"]) for d in page["dials"]] == [
        ("sommeil", "100", "%", "Sommeil", "suffisant", "sleep", "#sommeil"),
        ("recup", "—", None, "Récupération", "pas de score", "none", "#vfc"),  # no index day: its stacked curve
        ("entrainement", "15h35", None, "Entraînement", "7 derniers jours", "accent", "#entrainement")]
    assert [d["aria"] for d in page["dials"]] == [
        "Sommeil 100\u00a0% du repère de 8 heures, suffisant.", "Récupération : pas d’indice nocturne pour cette nuit.",
        "Entraînement : 15 heures 35 d'activité ces 7 derniers jours, pas encore d'habitude."]
    assert [d["dash"] for d in page["dials"]][2] == 0 and "ring" not in page and "facts" not in page
    assert "rows" not in page and page["line"] == "Pas de score ce matin : repères en construction (2/7)."
    assert [(page[k]["status"]["word"], page[k]["status"]["detail"]) for k in ("vfc", "fc")] == [
        ("en construction", "prête dans 10\u00a0nuits"), ("en construction", "prête dans 9\u00a0nuits")]
    train = page["training"]
    assert {key: value for key, value in train.items() if key != "chart"} == {
        "dial": page["dials"][2], "week": "15h35", "usual": None,
        "word": "pas encore de semaine habituelle", "intensity": None, "since": date(2026, 10, 2), "ratio": None}
    assert train["dial"]["note"] is None and not train["dial"]["over"]  # a measured duration does not invent a usual week
    chart = train["chart"]
    chart_data = json.loads(chart["data"])
    assert chart["duration"] == train["week"] and chart["minutes"] == 935 and chart["count"] == 1
    assert chart["days"] == 7 and chart["since"] == train["since"] and chart["until"] == D8
    assert chart_data["r"][1][:2] == ["15h35", "1 séance"]
    assert all(row[:2] == ["0 min", "Aucune séance enregistrée"]
               for i, row in enumerate(chart_data["r"]) if i != 1)
    # Sommeil: « Cette nuit », the times (22:42 is approximate: 22:40) and this morning's 24 h over the 8-h need,
    # its hours printed once (the dial says 100 %); the sleep owed apart: 4 of the 7 nights measured (03/10, raced
    # through, its naps only; 06, 07 and 08/10): 7/4 × 9h41 → 17h00, never added to the need (never asked)
    s = page["sleep"]
    h = s["hero"]
    assert (h["label"], h["times"], h["nap"], h["total"], h["need"]) == ("Cette nuit", "22:40 → 07:30", None, "8h36",
                                                                         "repère 8h00")
    # 3 measured nights and the night the Transjeju ran through: not estimable (4 measured nights needed; owner,
    # 2026-10-14: scientific basis — the raced night was scaled up with the others, 17h00)
    assert "need" not in s and (s["deficit"]["minutes"], s["deficit"]["n"], s["deficit"]["raced"],
                                s["deficit"]["text"]) == (None, 3, 1, "écart non estimable (3/7 nuits)")
    # its stages from COROS's « Sleep Summary » (the main night's: shown, never judged), WHOOP's order; COROS has
    # no intervals: no hypnogram, and no plain night bar either (the stages bar replaces it)
    assert h["timeline"] is None and not h["stages"]
    # each phase rounded to 10 min (H, v4.2): 12, 326, 71 and 119 min; the bar keeps the raw shape
    assert [(p["name"], p["min"], p["hm"]) for p in h["phases"]["parts"]] == [
        ("Éveil", 12, "10 min"), ("Léger", 326, "5h30"), ("Profond", 71, "1h10"), ("Paradoxal", 119, "2h00")]
    assert h["phases"]["aria"] == ("Phases estimées par ta montre : éveil 10 minutes, léger 5 heures 30, profond "
                                   "1 heure 10, paradoxal 2 heures.")
    assert [k for k, _ in s["ranges"]] == ["14"] and s["r"] == "14"  # nothing 30 to 90 days old: no « 3 mois »
    bars = s["bars"]["14"]
    d = json.loads(bars["data"])
    # it rests on the mean (the latest night is the Sommeil row's); a tap: the 24 h, its parts, the night and its
    # times
    assert bars["read"] == ["8h20", "en moyenne", "Sur 6 nuits mesurées · 30 nuits"]
    assert d["r"][-1] == ["8h36", "", "nuit du mer. 7 au jeu. 8 · 22:40 → 07:30"]
    assert d["r"][-2] == ["8h10", "nuit 5h50 + sieste 2h20", "nuit du mar. 6 au mer. 7 · 23:35 → 05:40"]
    assert d["r"][-14] == ["1h22", "sieste seule", "nuit du jeu. 24 au ven. 25 · nuit non enregistrée"]  # no « ? »
    assert "?" not in json.dumps(d["r"], ensure_ascii=False)
    # every night counts in the medians (owner, 2026-10-08), the jet-lagged and the post-ultra ones too: 6 nights in
    # 28 days (5 at least, H); the « rendormi » 05:40 of 07/10 left out of the wake; no regularity yet (8, H)
    assert s["habits"] == {"stats": [("Coucher", "23:55"), ("Lever", "09:15")], "n": 6, "regular": None}
    marks = {r["iso"]: r["marks"] for r in s["rows"]}
    assert marks["2026-10-06"] == marks["2026-10-07"] == "◇ après un gros effort" and marks["2026-10-08"] == "—"


async def test_owner_cards(db_session: AsyncSession, test_user: User):
    await seed_owner_v4(db_session, test_user)
    page = await sante.health_page(db_session, test_user.id, today=D8)
    # a watch worn some nights only: the axis spans the measured nights (14 days at least), not 30 with dots at
    # the right edge; the latest night selected (its value is the card's): PaceForge's own 99,7 ms, no band yet
    vfc, fc = page["vfc"], page["fc"]
    # a no-break space: the display font has no narrow one (« 100ms » glued, UX11)
    assert (vfc["title"], vfc["n"]) == ("VFC", 14)
    assert (fc["title"], fc["n"]) == ("FC de nuit", 14)
    for card in (vfc, fc):
        # at rest the card reads its 7 nights' mean, the one its band judges; a week too thin for it, its last night
        m = card["measurement"]
        when = "7 jours" if card["trend"]["value"] else "cette nuit" if m["is_current"] else m["date_label"]
        assert card["read"][1:3] == [when, ""]
        assert json.loads(card["data"])["selectionDates"][-1] == "7 → 8 oct."
    assert json.loads(vfc["data"])["r"][-1][0] == "100\u00a0ms"
    assert json.loads(fc["data"])["r"][-1][0] == "35\u00a0bpm"
    assert fc['trend']['value'] == '36\u202fbpm' and fc['trend']['n'] == 3
    assert [t["label"] for t in vfc["xt"]] == ["25", "26", "27", "28", "29", "30", "1", "2", "3", "4", "5", "6", "7",
                                               "8"]
    assert len(vfc["dots"]) == 5 and len(fc["dots"]) == 6
    # never a cliff from a few ms: the VFC axis spans ≥ 30 % of its median, the FC axis ≥ 14 bpm
    assert len(vfc["ticks"]) >= 2 and len(fc["ticks"]) >= 2
    assert "charge" not in page  # no « Charge · 14 jours »: the activities are Activités' (v4.1)
    # each card opens on its status line (v4.3): no usual values yet. Every measured night counts, a week after it
    # (owner, 2026-10-14: scientific basis — the baseline stops at day −8): VFC has 5 nights (29/09, 30/09, 01/10,
    # 07/10, 08/10), 2 of them already in the baseline window, the 7th comes in 10 nights; FC de nuit 6 (06/10 too):
    # 9 nights; the card says it in words
    when = {"vfc": "dans 10\u00a0nuits", "fc": "dans 9\u00a0nuits"}
    for key, c in (("vfc", vfc), ("fc", fc)):
        assert c["status"] == {"key": "none", "value": None, "word": "en construction", "detail": f"prête {when[key]}",
                               "tone": None, "meaning": None,
                               "text": sante.BUILDS.format(n=7)}
        assert not c["band"] and not c["band_prov"] and all(set(d) == {"i", "x", "y"} for d in c["dots"])  # filled
        assert c["reference"]["label"] == "Référence · 2/7 nuits"
    # the 7-night line where 3 nights of the last 7 hold: FC de nuit from 06/10 (01/10 alone draws no segment)
    assert vfc["legend"] == fc["legend"] == [sante.LEGEND_DOT, sante.LEGEND_MEAN]
    # Récupération · 14 jours: each day as computed that day, with the same rule — none of his days has a full
    # baseline, so none has a state and the card is not drawn (it showed Sommeil-alone scores capped at 80, 65 or
    # 20: owner, 2026-10-14: scientific basis — never a state from sleep alone)
    assert page["recup"] is None and page["score"]["value"] is None


async def test_owner_page_html(as_user: AsyncClient, db_session: AsyncSession, test_user: User, on_owner_day):
    await _link(db_session, test_user)
    await seed_owner_v4(db_session, test_user)
    html = (await as_user.get("/sante")).text
    main = _main(html)
    # The page as approved on 18 Dec 2026 (owner: « Améliore globalement la page santé »): the rings and one
    # sentence, « Cette nuit » (the night, then each nightly signal on its last 7 nights), Entraînement (the load),
    # Tendances (one compact line per measure, its full card folded under it)
    assert re.findall(r'class="pf-ring pf-ring-(\w+)', main) == ["sommeil", "recup", "entrainement"]
    assert '<section id="sommeil" class="pf-health-panel pf-tonight" aria-labelledby="h-sommeil">' in main
    assert '<section id="entrainement" class="pf-health-panel" aria-labelledby="h-entrainement">' in main
    for ident in ("sommeil", "entrainement"):
        assert f'<details id="{ident}"' not in main and f'href="#{ident}"' in main
    # no index day yet: its ring leads to the FC de nuit card; the night's rows still read each signal
    assert 'id="recuperation"' in main and 'href="#vfc"' in main
    # one page, the cards one under the other (owner, 2026-12-18): 30 jours, Sommeil (its 30 nights inside, never a
    # « Sommeil » card in a « Tendances » one), Récupération, Entraînement
    assert main.index('class="pf-dials"') < main.index('id="orbite"') < main.index('id="sommeil"') \
        < main.index('id="sommeil-detail"') < main.index('id="recuperation"') < main.index('id="fc"') \
        < main.index('id="entrainement"')
    # no « Comprendre mes indicateurs » (2026-12-18) nor « Méthode et références » link (2026-12-19)
    assert 'id="comprendre-indicateurs"' not in main and 'href="/sante/aide"' not in main
    # VFC and FC de nuit once each, in Récupération (owner, 2026-12-18: « supprime les doublons »)
    assert main.count('<article id="vfc"') == main.count('<article id="fc"') == 1 and main.count('id="vfc"') == 1
    assert "pf-trend-row" not in main and "pf-night-row" not in main
    assert main.count('data-viz-group="jours"') == 3  # Sommeil sur 24 h, VFC and FC de nuit, folded under their lines
    assert 'id="charge-detail"' in main
    assert 'id="forme"' not in main  # no empty panel before qualifying runs exist
    assert 'class="pf-fitness-progress"' not in main and "0/6 sorties comparables" not in main
    # no lactate test yet: no Seuils lactate card; the tests live in Coaching › Mes tests (owner, 2026-12-19)
    assert 'id="seuils"' not in main and "/sante/lactate" not in main and "/sante/muscles" not in main
    assert main.index('id="entrainement"') < main.index('id="zones-fc"')
    assert 'id="tendance-hr_night"' not in main and 'id="tendance-steps"' not in main
    # the 14 days of the index and the 7 days' list left the page (owner, 2026-12-18): the ring says today's,
    # Activités lists the sessions
    assert 'data-viz-key="recuperation"' not in main and "Récupération sur 14 jours" not in main
    assert 'data-viz-key="entrainement"' not in main and "Activités des 7 derniers jours" not in main
    assert '<section id="charge-detail" class="pf-load-detail">' in main
    assert "repère 8h00" not in main
    assert 'id="synthese-sante"' not in main and "Mesures insuffisantes" not in main
    assert "Pas de score ce matin : repères en construction (2/7)." in main
    assert 'href="/sante/aide"' not in main  # the owner, 2026-12-19: « Méthode et réf, retire-le »
    assert "Comprendre la récupération" not in main
    assert "pf-viz-gap" not in main and "is-out" not in main
    assert main.count('class="pf-ec pf-ec-donut pf-donut" data-ec="donut"') == 1
    assert main.count('class="pf-phases-legend"') == 1 and "<span>Profond</span><b>1h10</b>" in main
    assert "/sante/ressenti" not in main
    assert main.count("<summary>Comment je calcule</summary>") == 0
    assert "Les chiffres de chaque nuit" not in main
    # what a reader sees before opening anything: each number once
    seen = re.sub(r"\s+", " ", _visible(html).replace("\u00a0", " ").replace("\u202f", " "))
    for number in ("100 %", "8h36"):
        assert len(re.findall(rf"(?<![\d,h:]){re.escape(number)}(?![\d,h:A-Za-z])", seen)) == 1, number
    assert "Effort récent" not in seen and "Synchronisation réussie" not in seen


async def test_the_latest_lactate_thresholds_on_sante(as_user: AsyncClient, db_session: AsyncSession,
                                                      test_user: User, on_owner_day):
    from tests.test_lactate import RUN, stages
    await _link(db_session, test_user)
    await seed_owner_v4(db_session, test_user)
    db_session.add(LactateTest(user_id=test_user.id, tested_on=date(2026, 10, 1), mode="pace", device="Lactate Pro 2",
                               protocol="Tapis 1 %, paliers de 4 min", notes="", stages=stages(RUN)))
    await db_session.flush()
    main = _main((await as_user.get("/sante")).text)
    # the two thresholds as figures beside their small curve (owner, 2026-12-18: more charts, fewer words)
    card = main.split('<section id="seuils"')[1].split("</section>")[0]
    assert "<dt>S1</dt><dd>4:58<small>147 bpm</small>" in card and "<dt>S2</dt><dd>4:13<small>164 bpm</small>" in card
    assert 'class="pf-lactate-spark"' in card and card.count('class="pf-lactate-mark"') == 2
    assert "min/km · test du 1 oct. 2026" in card and 'href="/coaching/tests">Seuils lactate</a>' in card
    assert "/sante/muscles" not in card and "Mes tests de seuil" not in card
    row = await db_session.scalar(select(LactateTest))
    detail = (await as_user.get(f"/sante/lactate/{row.id}")).text
    assert "Premier seuil" in detail and "Log-Poly-ModDmax" in detail and 'class="pf-lactate-mark"' in detail


async def test_nothing_that_was_removed_comes_back(as_user: AsyncClient, db_session: AsyncSession, test_user: User,
                                                   on_owner_day):
    """No training prescription, brand recovery score, planned-race countdown or feel (owner, 2026-10-31: a stored
    one is never shown). Recorded effort context stays separate from the measured signal index."""
    await _link(db_session, test_user)
    await seed_owner_v4(db_session, test_user)
    db_session.add(Route(user_id=test_user.id, name="Transjeju 100M", total_distance_km=162,
                         total_elevation_gain=6100, race_date="2026-10-02", start_hour=21, start_minute=0,
                         sport_type="trail", result_json={"total_actual_s": 60807, "actual": []}))
    for k in range(10):
        _add(db_session, test_user, "recovery", D8 - timedelta(days=k), 84, {"level": "x", "full_h": 45})
        _add(db_session, test_user, "sleep_score", D8 - timedelta(days=k), 89)
    _add(db_session, test_user, "feel", D8, 3, {"why": ["sick", "legs"], "alcohol": True}, "PaceForge")
    await db_session.flush()
    html = (await as_user.get("/sante")).text
    main = _main(html)
    assert 'role="tablist"' not in html and 'role="tab"' not in html and "pf-stab" not in html
    # no feel (its stored answer included), and never a fabricated personal sleep need
    assert "/sante/ressenti" not in main and "pf-feel" not in main and "Ressenti" not in main
    assert "pf-chip" not in main and "Combien d" not in main
    lower = main.lower()
    for word in NEVER + BRAND:
        assert word.lower() not in lower, word
    # the v3 check-in's « Ce matin » title (the empty dial's « pas de score ce matin » is no title); « pas assez
    # de nuits » is the state's reason only (owner, 2026-10-14), never the old « pas jugée » line
    assert "Ce matin" not in main and "pas assez de nuits pour" not in lower
    assert "Activités des 7 derniers jours" not in main  # Activités lists them (owner, 2026-12-18)
    # no training prescription (« Pas d'intensité aujourd'hui », « Reprends l'intensité »): « Intensité » is only the
    # Entraînement card's row, a word on the 7 days (2026-10-09, the approved mockup)
    assert not re.search(r"[dl]'intensité", unescape(main).lower())
    # The completed activity can be named as dated context, without a healing deadline or prescription.
    assert "J+5" not in main and "Grosse sortie" not in main
    assert "pf-viz-win" not in main and "pf-hyp" not in main


def test_no_seance_in_santes_templates_and_copy():
    """« Ne parle pas de séance » (owner, 2026-10-08): not a word of it in what Santé prints."""
    files = ["app/templates/sante.html", "app/templates/partials/sante_page.html",
             "app/templates/partials/sante_sync.html", "app/services/sante.py", "app/services/sante_today.py",
             "app/services/sante_score.py", "app/services/sante_sleep.py"]
    for f in files:
        assert "séance" not in (ROOT / f).read_text(encoding="utf-8").lower(), f
    assert all("séance" not in w for w in nt.TAG_WORDS.values())  # the nights' table prints these


# ── a rich Garmin wearer ────────────────────────────────────────────────────

def _garmin_rows(today: date, hrv_last=None, hr_last=None, days=60) -> dict:
    """Every night on a Garmin: HRV ≈ 70 ms (ln spread ≈ 0.11), nightly HR 44–46, 7h20 asleep, real stages."""
    return night_rows(range(0, days), today=today,
                      hr=lambda k: hr_last if hr_last is not None and k < 7 else 44.0 + k % 3,
                      hrv=lambda k: hrv_last if hrv_last is not None and k < 7 else 70 * math.exp(0.08 * (k % 5 - 2)))


async def test_a_young_watch_never_compares_its_recent_week_to_itself(db_session: AsyncSession,
                                                                     test_user: User):
    """Twelve consecutive nights hold only four nights before the assessed week: no fallback band or index.
    The fifteenth recorded morning can use seven earlier nights, so the same reference becomes provisional
    everywhere without switching from a recent inclusive reference."""
    from tests.test_nights import night_rows

    today = date(2026, 10, 14)
    await _seed_rows(db_session, test_user, night_rows(range(0, 12), source="Garmin", today=today,
                                                       hr=lambda k: 44 + k % 3, hrv=lambda k: 60 + k % 7))
    page = await sante.health_page(db_session, test_user.id, today=today)
    assert page["state"] is None and page["score"]["value"] is None
    assert page["score"]["missing"]["n"] == 4 and page["score"]["building"] == ["hrv", "hr"]
    for key in ("vfc", "fc"):
        c = page[key]
        assert not c["band_prov"] and not c["band"]
        assert c["reference"]["n"] == 4 and not c["reference"]["ready"]
        assert c["reference"]["remaining"] == 3 and c["status"]["key"] == "none"
    # Supply the three older observations the reference actually lacks, on the same method and source.
    await _seed_rows(db_session, test_user, night_rows(range(12, 15), source="Garmin", today=today,
                                                       hr=lambda k: 44 + k % 3, hrv=lambda k: 60 + k % 7))
    page = await sante.health_page(db_session, test_user.id, today=today)
    assert page["score"]["value"] is not None and page["quality"]["provisional"]
    for key in ("vfc", "fc"):
        assert page[key]["band_prov"] and page[key]["reference"]["n"] == 7
        assert page[key]["reference"]["provisional"] and page[key]["reference"]["ready"]


async def _seed_rows(db: AsyncSession, user: User, rows: dict):
    for metric, per_day in rows.items():
        for d, (v, det, src) in per_day.items():
            _add(db, user, metric, d, v, det, src)
    await db.flush()


@pytest.fixture
def rested():
    """Kept for the tests that name it: the need is 8 h for everyone since 2026-10-14 (owner: scientific basis), no
    personal base left to set."""


async def _runs(db: AsyncSession, user: User, today: date, n: int = 10):
    for i in range(n):
        d = today - timedelta(days=1 + 3 * i)
        db.add(Activity(user_id=user.id, strava_activity_id=7700 + i, sport_type="Run", name=f"Footing {i}",
                        start_date=datetime(d.year, d.month, d.day, 6, tzinfo=timezone.utc), distance=10000,
                        moving_time=3000, elapsed_time=3100, total_elevation_gain=40, average_heartrate=140,
                        raw_data={"utc_offset": 7200}))
    await db.flush()


async def test_rich_wearer_a_lowish_hrv_is_orange(db_session: AsyncSession, test_user: User):
    """A full baseline, HR in it, the 7-night HRV under it: z −1,4 against days −67 → −8 (the week out of its own
    baseline: owner, 2026-10-14: scientific basis — it was the 60 days up to last night, and a weighted score kept
    the day « Bonne récupération »): the VFC, the primary marker, is outside its smallest worthwhile change, an
    orange reason, « Récupération en cours », the indice 42 (gradual since 2026-11-26: it was held to 69); its card
    says so in words and in orange; no
    sub-score shown (v4.4)."""
    today = date(2026, 10, 8)
    await _seed_rows(db_session, test_user, _garmin_rows(today, hrv_last=60.0))
    await _runs(db_session, test_user, today)
    page = await sante.health_page(db_session, test_user.id, today=today)
    assert page["state"]["key"] == "hrv" and page["state"]["text"] is None
    s = page["score"]
    nights = nt.build_nights(_garmin_rows(today, hrv_last=60.0), today)
    b = nt.normal(nights, "hrv", today)
    assert b["n"] == 52 and b["until"] == today - timedelta(days=7)  # the week itself left out
    z = (math.log(60.0) - math.log(b["center"])) / b["sd"]
    assert not b["provisional"] and -2.5 < z < -0.5 and s["caps"] == []
    assert next(p for p in s["parts"] if p["key"] == "hrv")["z"] == pytest.approx(z)
    assert s["value"] == 42  # z −1,4, T 0,67: 70 × (2,5 − 1,4)/(2,5 − 0,67), the lower signal (was held to 69)
    # the dials, in percent: Sommeil 7h20 of the 8-h need, 92 % « suffisant » (the sleep colour); Récupération the
    # indice, « en cours »; VFC's 7-night mean (60 ms, every night) against its usual value (the baseline's centre),
    # orange; FC de nuit's 44,86 against 45: −0,3 %, to the percent 0 %: « comme d'habitude »
    assert [(d["value"], d["sub"], d["tone"]) for d in page["dials"][:2]] == [("92", "suffisant", "sleep"),
                                                                             ("42", "à surveiller", "warn")]
    vfc = f"{sante.viz.signed(sante.sc.rounded(100 * (60.0 - b['center']) / b['center']))}\u00a0%"
    assert vfc.startswith("\u2212") and "rows" not in page
    # « bien ou pas bien ? »: each card opens on its status line, its row's percentage, word and colour
    assert page["vfc"]["status"] == {"key": "below", "value": vfc, "word": "plus basse que d'habitude",
                                     "text": f"{vfc} plus basse que d'habitude", "tone": "warn",
                                     "meaning": "Une VFC plus basse que tes habitudes sur plusieurs nuits peut accompagner une fatigue ou un stress accru. À lire avec ton sommeil, ta FC nocturne et ton ressenti."}
    assert page["fc"]["status"] == {"key": "in", "value": None, "word": "comme d'habitude", "text": "comme d'habitude",
                                    "tone": "ok", "meaning": None}
    assert page["vfc"]["read"][3].startswith(
        "nuit du mer. 7 au jeu. 8 · Garmin · éveils possibles : ancien calcul · moyenne 7 jours : 60 ms (7 nuits) · d'habitude ")
    assert "provisoire" not in page["vfc"]["read"][2] and page["vfc"]["title"] == "VFC"


async def test_rich_wearer_a_far_lower_hrv_makes_the_dial_50_to_watch(db_session: AsyncSession, test_user: User):
    """The judges' rich user: the 7-night VFC far under its usual values (z −6,2) with FC de nuit in them: orange
    (an orange reason, never red: only the illness alert and the first days after an ultra are), the indice the
    lower of s_VFC 0 and s_FC 1: 0 (owner, 2026-11-26; it was their mean, 50, and before 2026-10-14 69, a weighted
    mean with Sommeil's 30); the reason is data (no sentence printed); its card says −50 % in orange."""
    today = date(2026, 10, 8)
    await _seed_rows(db_session, test_user, _garmin_rows(today, hrv_last=35.0))
    await _runs(db_session, test_user, today)
    page = await sante.health_page(db_session, test_user.id, today=today)
    st, s = page["state"], page["score"]
    assert (st["key"], st["tone"], st["text"]) == ("hrv", "warn", None)
    assert s["value"] == 0 and s["caps"] == []
    assert next(p for p in s["parts"] if p["key"] == "hrv")["s"] == 0
    assert (page["vfc"]["status"]["value"], page["vfc"]["status"]["word"], page["vfc"]["status"]["tone"]) == (
        "\u221250\u00a0%", "plus basse que d'habitude", "warn")
    d = page["dials"][1]
    assert (d["key"], d["value"], d["unit"], d["sub"], d["tone"]) == ("recup", "0", "%", "à surveiller", "warn")


async def test_rich_wearer_hypnogram_in_the_hero(db_session: AsyncSession, test_user: User):
    from app.models.health import HealthSample

    today = date(2026, 10, 8)
    await _seed_rows(db_session, test_user, _garmin_rows(today))
    start = datetime(2026, 10, 7, 23, 0)
    for i, kind in enumerate(("core", "deep", "core", "rem", "awake", "core", "rem")):
        a = start + timedelta(minutes=60 * i)
        db_session.add(HealthSample(user_id=test_user.id, metric="sleep", kind=kind, start_at=a,
                                    end_at=a + timedelta(minutes=60), value=60, source="Garmin"))
    await db_session.flush()
    h = (await sante.health_page(db_session, test_user.id, today=today))["sleep"]["hero"]
    assert h["stages"] and len(h["timeline"]["segs"]) == 7 and h["timeline"]["main"] is None
    assert [nm for nm, _, _ in h["timeline"]["lanes"]] == ["Éveil", "Paradoxal", "Léger", "Profond"]
    assert [s["k"] for s in h["timeline"]["segs"]] == ["light", "deep", "light", "rem", "awake", "light", "rem"]
    # the hypnogram above, the stages bar under it: its minutes summed from the real intervals (no stored minutes)
    assert [(p["name"], p["min"]) for p in h["phases"]["parts"]] == [("Éveil", 60), ("Léger", 180), ("Profond", 60),
                                                                      ("Paradoxal", 120)]


# ── an empty user ───────────────────────────────────────────────────────────

async def test_strava_only_has_no_score_and_one_line(as_user: AsyncClient, db_session: AsyncSession,
                                                     test_user: User):
    today = await sante.athlete_today(db_session, test_user.id)
    await _runs(db_session, test_user, today, n=6)
    page = await sante.health_page(db_session, test_user.id, today=today)
    assert page["state"] is None and page["score"]["value"] is None
    assert page["line"] == "Connecte ta montre pour voir tes signaux nocturnes." and page["connect"]
    assert "rows" not in page and "ring" not in page and "facts" not in page
    assert page["recup"] is None and page["sleep"]["state"] == "never"
    assert page["vfc"] is None and page["fc"] is None and "charge" not in page
    # no card for them: the empty Sommeil and Récupération dials are plain (never a link to nothing), each with its
    # word; Entraînement links to its card and shows its measured seven-day duration.
    sleep, recup, train = page["dials"]
    assert (sleep["value"], sleep["sub"], sleep["href"]) == ("—", "pas de données", None)
    assert (recup["value"], recup["sub"], recup["href"]) == ("—", "pas de score", None)
    assert (train["sub"], train["href"], train["unit"]) == ("7 derniers jours", "#entrainement", None)
    assert train["note"] is None and not train["over"]
    html = (await as_user.get("/sante")).text
    # no card of signals (owner, 2026-10-17): the one line says why, once
    assert "Mesures insuffisantes" not in html and html.count("Connecte ta montre pour voir tes signaux nocturnes.") == 1
    assert 'href="/settings#connections"' in html and "Connecter Garmin" not in html  # Garmin: its official link only
    assert 'id="sommeil"' not in html and "Comment je lis tes nuits" not in html
    assert 'id="recuperation"' not in html  # no empty card, and its dial is not a dead link
    assert 'data-viz-key="recuperation"' not in html  # no invented recovery chart without nights
    assert 'id="charge-detail"' in html
    assert 'id="qualite-bilan"' not in html and "Indice partiel" not in _visible(html)
    rings = re.findall(r'<(a|div) class="pf-ring pf-ring-(\w+)[^"]*"(?: href="([^"]+)")?', _main(html))
    assert rings == [("div", "sommeil", ""), ("div", "recup", ""), ("a", "entrainement", "#entrainement")]


async def test_a_watch_without_a_night_this_morning_is_not_asked_to_connect(db_session: AsyncSession,
                                                                           test_user: User):
    today = date(2026, 10, 8)
    await _seed_rows(db_session, test_user, night_rows([2, 3], today=today, source="COROS",
                                                       hr_method="coros_sleep_summary"))
    page = await sante.health_page(db_session, test_user.id, today=today)
    assert page["state"] is None and page["line"] == sante.td.NO_NIGHT and not page["connect"]
    assert sante.td.NO_NIGHT == "Pas de score ce matin : il manque des données de nuit."
    h = page["sleep"]["hero"]  # an older night: its card, its hours; the dial is this morning's: empty
    assert (h["label"], h["total"]) == ("nuit du lun. 5 au mar. 6", "7h20")
    assert (page["dials"][0]["value"], page["dials"][0]["sub"]) == ("—", "pas de données")


async def test_nothing_at_all_is_the_connect_panel(as_user: AsyncClient, test_user: User):
    test_user.strava_access_token = None
    page = (await as_user.get("/sante")).text
    assert "Bienvenue" in page and "Relier ma montre" in page and "pf-rings" not in page
    # the former Garmin login is closed (4 Dec. 2026): Garmin only once its official connection is open
    assert "Connecter Garmin" not in page and "settings#garmin" not in page


def _sleep_only(rows: dict) -> dict:
    """night_rows without the heart: the nights' sleep alone (no VFC, no FC de nuit card)."""
    return {**rows, "hrv": {}, "hr_night": {}}


async def test_the_dials_link_to_a_section_the_page_has(db_session: AsyncSession, test_user: User):
    """A watch that sent one night (its sleep alone) but none this morning, no score: Sommeil links to its card,
    Récupération is a plain dial (no state, nothing to link to), Entraînement always links to its card; no state:
    the line says why. Sleep alone never makes a state, past or present (owner, 2026-10-14: scientific basis — 2
    past days scored on Sommeil alone gave the dial a 14-day card), so a second sleep-only night changes nothing; a
    night with its heart values gives the card its night cards (VFC, FC de nuit), and the dial links to it."""
    today = date(2026, 10, 8)
    kw = {"today": today, "source": "COROS", "hr_method": "coros_sleep_summary"}
    await _seed_rows(db_session, test_user, _sleep_only(night_rows([3], **kw)))
    page = await sante.health_page(db_session, test_user.id, today=today)
    assert page["score"]["value"] is None and page["recup"] is None and page["vfc"] is None
    assert [d["href"] for d in page["dials"]] == ["#sommeil", None, "#entrainement"]
    assert page["line"] == sante.td.NO_NIGHT and page["sleep"]["state"] == "ok"
    await _seed_rows(db_session, test_user, _sleep_only(night_rows([2], **kw)))
    page = await sante.health_page(db_session, test_user.id, today=today)
    assert page["score"]["value"] is None and page["recup"] is None and page["dials"][1]["href"] is None
    await _seed_rows(db_session, test_user, night_rows([5], **kw))
    page = await sante.health_page(db_session, test_user.id, today=today)
    assert [page[k]["status"]["word"] for k in ("vfc", "fc")] == ["en construction", "en construction"]
    assert page["dials"][1]["href"] == "#vfc"  # no index day yet: the stacked VFC curve (2026-10-17)


# ── opening Santé syncs a stale link ────────────────────────────────────────

async def test_opening_sante_syncs_a_stale_link_and_reloads_only_with_news(as_user: AsyncClient,
                                                                          db_session: AsyncSession,
                                                                          test_user: User, monkeypatch):
    from app.services import coros as coros_service

    conn = await _link(db_session, test_user)
    _add(db_session, test_user, "sleep", date.today() - timedelta(days=9), 450, {"bedtime": "23:00", "wake": "07:00"})
    await db_session.flush()  # not the first opening (that one: test_any_linked_source…)
    started = []
    monkeypatch.setattr(coros_service, "schedule_sync", lambda uid: started.append(uid) or True)
    # never synced: the page starts a sync and waits for it, silently (no spinner, no word: owner, 2026-10-08)
    page = (await as_user.get("/sante")).text
    assert started == [test_user.id] and "Mise à jour" not in page and "Synchro" not in page
    poller = re.search(r'<div id="sante-sync" hx-get="(/sante/sync-status\?v=[^"]+)"[^>]*></div>', page)
    url = poller.group(1).replace("&amp;", "&")
    conn.sync_claimed_at = datetime.now(timezone.utc)
    await db_session.flush()
    r = await as_user.get(url)
    assert 'hx-get="/sante/sync-status' in r.text and "n=1" in r.text and "HX-Refresh" not in r.headers
    conn.sync_claimed_at = None
    conn.last_sync_at = datetime.now(timezone.utc)
    await db_session.flush()
    r = await as_user.get(url)
    assert "HX-Refresh" not in r.headers and r.text.strip() == '<div id="sante-sync"></div>'  # done: nothing shown
    conn.sync_claimed_at = datetime.now(timezone.utc)
    await db_session.flush()
    r = await as_user.get(url.replace("n=0", "n=40"))
    assert r.text.strip() == '<div id="sante-sync"></div>'  # it stops waiting after 2 min
    conn.sync_claimed_at = None
    _add(db_session, test_user, "sleep", date.today(), 450, {"bedtime": "23:00", "wake": "07:00"})
    await db_session.flush()
    r = await as_user.get(url)
    assert r.headers.get("HX-Refresh") == "true"
    started.clear()
    page = (await as_user.get("/sante")).text
    assert started == [] and "sante-sync" not in page and "Synchroniser maintenant" not in page
    conn.last_sync_at = datetime.now(timezone.utc) - timedelta(hours=3)
    conn.last_error = "COROS ne répond pas pour l'instant."
    await db_session.flush()
    page = (await as_user.get("/sante")).text  # a failed watch: not retried on its own (Réglages say why)
    assert started == [] and 'data-sync-issue="COROS n’a pas pu être actualisé."' in page


async def test_a_sync_that_only_failed_reloads_the_page_once(as_user: AsyncClient, db_session: AsyncSession,
                                                            test_user: User, monkeypatch):
    """The link's state is in the page's version (owner, 2026-10-14 — it was, for the old home's pollers only, so
    a sync that only failed never reloaded Santé and its issue line stayed hidden): an error, or a link to
    reconnect, reloads it once; a sync that brought nothing (only its time moved) does not."""
    from app.routers import sante as routes
    from app.services import coros as coros_service

    conn = await _link(db_session, test_user)
    test_user.strava_access_token = None
    monkeypatch.setattr(coros_service, "schedule_sync", lambda uid: True)
    version = await routes.data_version(db_session, test_user.id)
    conn.last_sync_at = datetime.now(timezone.utc)
    await db_session.flush()
    assert await routes.data_version(db_session, test_user.id) == version
    r = await as_user.get("/sante/sync-status", params={"v": version})
    assert "HX-Refresh" not in r.headers
    conn.last_error = "COROS ne répond pas pour l'instant."
    await db_session.flush()
    r = await as_user.get("/sante/sync-status", params={"v": version})
    assert r.headers.get("HX-Refresh") == "true"
    page = (await as_user.get("/sante")).text  # reloaded: the issue line, and no retry of its own
    assert 'data-sync-issue="COROS n’a pas pu être actualisé."' in page and "sante-sync\" hx-get" not in page
    errored = await routes.data_version(db_session, test_user.id)
    conn.needs_reauth = True
    await db_session.flush()
    assert await routes.data_version(db_session, test_user.id) != errored


@pytest.mark.parametrize(("field", "value"), (("max_heart_rate", 180), ("sex", "F")))
async def test_changed_health_reference_reloads_the_page_without_new_measurements(
        as_user: AsyncClient, db_session: AsyncSession, test_user: User, field: str, value):
    """An open page must not keep the old HR reference while a sync finishes."""
    from app.routers import sante as routes

    original = getattr(test_user, field)
    version = await routes.data_version(db_session, test_user.id)
    setattr(test_user, field, value)
    await db_session.flush()
    changed = await routes.data_version(db_session, test_user.id)
    assert changed != version
    response = await as_user.get("/sante/sync-status", params={"v": version})
    assert response.headers.get("HX-Refresh") == "true"
    # Reading the new version is stable; restoring the setting restores its interpretation.
    assert await routes.data_version(db_session, test_user.id) == changed
    setattr(test_user, field, original)
    await db_session.flush()
    assert await routes.data_version(db_session, test_user.id) == version


async def test_a_coros_link_no_key_decrypts_is_one_to_reconnect_and_never_synced(
        as_user: AsyncClient, db_session: AsyncSession, test_user: User, monkeypatch):
    """A COROS link whose tokens no configured key decrypts is one to reconnect on Santé too, as on Réglages
    (coros.coros_status: tokens_readable, computed when read, never stored): its issue line, no opening sync, the
    phone's refresh says it, and the page's version moves with it (review, 2026-10-14 — Santé read the raw columns:
    no line, and a background sync scheduled on every open)."""
    from app.routers import sante as routes
    from app.services import coros as coros_service

    conn = await _link(db_session, test_user, last_sync_at=datetime.now(timezone.utc) - timedelta(hours=5))
    started = []
    monkeypatch.setattr(coros_service, "schedule_sync", lambda uid: started.append(uid) or True)
    readable = await routes.data_version(db_session, test_user.id)
    conn.access_token_encrypted = conn.refresh_token_encrypted = b"not-a-fernet-token"
    await db_session.flush()
    assert not coros_service.tokens_readable(conn) and not conn.needs_reauth and conn.last_error is None
    assert await routes.data_version(db_session, test_user.id) != readable
    page = (await as_user.get("/sante")).text
    assert started == [] and 'data-sync-issue="Reconnecte COROS dans Réglages."' in page
    link = await routes.link_state(db_session, test_user.id)
    assert link["needs_reauth"] and link["last_error"] == coros_service.EXPIRED
    assert coros_service.link_flags(conn) == (True, coros_service.EXPIRED)  # Réglages' rule (coros_status) too
    r = await as_user.post("/sante/sync", headers={"accept": "application/json", "x-paceforge-refresh": "1"})
    assert r.json()["watches"] == [] and r.json()["errors"] == ["Reconnecte COROS dans Réglages."]
    r = await as_user.get("/sante/sync-status", params={"watches": "COROS"}, headers={"accept": "application/json"})
    assert r.json() == {"pending": [], "errors": ["Reconnecte COROS dans Réglages."]}


async def test_a_non_finite_activity_value_breaks_neither_the_version_nor_the_sessions(db_session: AsyncSession,
                                                                                      test_user: User):
    """An activity's NaN or ±∞ (a broken file's average) counts as 0 in the integer sums of Santé's version and of
    the sessions' cache key: PostgreSQL cannot cast them to an integer, and the page failed whole (review,
    2026-10-14). The other activities still count."""
    from app.routers import sante as routes
    from app.services import sante_training as st

    now = datetime.now(timezone.utc)
    nan, inf = float("nan"), float("inf")  # SQLite keeps a NaN as NULL, PostgreSQL as NaN
    for i, (hr, dplus) in enumerate(((nan, 10.0), (140.0, inf), (inf, -inf))):
        db_session.add(Activity(user_id=test_user.id, strava_activity_id=880_000 + i, sport_type="Run", name="r",
                                start_date=now - timedelta(days=i + 1), distance=10000, moving_time=3600,
                                elapsed_time=3600, total_elevation_gain=dplus, average_speed=2.8,
                                average_heartrate=hr, max_heartrate=170, raw_data={}))
    await db_session.flush()
    version = await routes.data_version(db_session, test_user.id)
    assert len(await st.load_sessions(db_session, test_user.id, now.date())) == 3
    db_session.add(Activity(user_id=test_user.id, strava_activity_id=880_009, sport_type="Run", name="r",
                            start_date=now - timedelta(days=5), distance=8000, moving_time=2400, elapsed_time=2400,
                            total_elevation_gain=12, average_speed=3.3, average_heartrate=141, max_heartrate=166,
                            raw_data={}))
    await db_session.flush()
    assert await routes.data_version(db_session, test_user.id) != version
    assert len(await st.load_sessions(db_session, test_user.id, now.date())) == 4


async def test_a_crashing_sync_never_stays_en_cours(db_session: AsyncSession, test_user: User, monkeypatch):
    from app.services import coros as coros_service

    conn = await _link(db_session, test_user)
    monkeypatch.setattr(db_session, "commit", db_session.flush)

    async def boom(*a, **k):
        raise ValueError("an unexpected bug")
    monkeypatch.setattr(coros_service, "sync_connection", boom)
    out = await coros_service.run_sync(db_session, conn)
    assert out == {"ok": False, "error": "La synchro a échoué : réessaie plus tard."}
    assert conn.sync_claimed_at is None and conn.last_error


async def test_a_missing_night_syncs_again_sooner(as_user: AsyncClient, db_session: AsyncSession,
                                                 test_user: User, monkeypatch, same_today):
    from app.services import coros as coros_service

    conn = await _link(db_session, test_user)
    conn.last_sync_at = datetime.now(timezone.utc) - timedelta(minutes=40)
    started = []
    monkeypatch.setattr(coros_service, "schedule_sync", lambda uid: started.append(uid) or True)
    today = same_today  # the page's day too (Paris is on tomorrow from 22:00 UTC)
    db_session.add(HealthMetric(user_id=test_user.id, date=today - timedelta(days=1), metric="sleep", value=450,
                                source="COROS", n_samples=1, details={"bedtime": "23:00", "wake": "07:00"}))
    await db_session.flush()
    page = (await as_user.get("/sante")).text
    assert started == [test_user.id] and "pas encore reçue" not in page  # synced sooner, silently
    started.clear()
    db_session.add(HealthMetric(user_id=test_user.id, date=today, metric="sleep", value=440,
                                source="COROS", n_samples=1, details={"bedtime": "23:10", "wake": "06:50"}))
    await db_session.flush()
    await as_user.get("/sante")
    assert started == [test_user.id]  # sleep arrived, but its VFC is still missing
    started.clear()
    db_session.add(HealthMetric(user_id=test_user.id, date=today, metric="hrv", value=80,
                                source="COROS", n_samples=1, details={"method": "ln_mean_main"}))
    await db_session.flush()
    await as_user.get("/sante")
    assert started == []
    conn.last_sync_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db_session.execute(delete(HealthMetric).where(HealthMetric.date == today))
    await db_session.flush()
    await as_user.get("/sante")
    assert started == []


async def test_dedupe_matches_activites_when_strava_writes_json_null(db_session: AsyncSession, test_user: User):
    from app.services import sante_training as st

    t = datetime(2026, 10, 1, 7, tzinfo=timezone.utc)
    for i, (dt, km, sec, splits) in enumerate([(0, 10.0, 3000, [{"split": 1}]), (60, 10.2, 3300, None)]):
        db_session.add(Activity(user_id=test_user.id, strava_activity_id=7000 + i, sport_type="Run", name=f"r{i}",
                                start_date=t + timedelta(seconds=dt), distance=km * 1000, moving_time=sec,
                                elapsed_time=sec, raw_data={}, splits_metric=splits))
    await db_session.flush()
    ss = await st.load_sessions(db_session, test_user.id, date(2026, 10, 6))
    assert [s.minutes for s in ss] == [50]  # the copy with splits, as Activités keeps it


def test_the_verdict_never_calls_breathing_usual_on_a_flagged_day():
    """The sentence under the rings (owner, 2026-12-18): the state's word, then the signals read in their usual values;
    breathing is said usual only on a day without any reason (its fast-breathing flag is one)."""
    ok = {"key": "in"}
    page = {"vfc": {"title": "VFC", "status": ok}, "fc": {"title": "FC de nuit", "status": ok},
            "respiration": {"chart": {"n": 7}, "stale": False}}
    calm = sante.verdict({**page, "state": {"tone": "ok", "word": "Signaux habituels", "text": None, "reasons": []}})
    assert calm["text"] == "VFC, FC de nuit et respiration dans tes valeurs habituelles."
    flagged = sante.verdict({**page, "state": {"tone": "warn", "word": "Signaux à surveiller", "text": None,
                                               "reasons": [{"key": "resp", "tone": "warn"}]}})
    assert "respiration" not in flagged["text"] and flagged["text"] == "VFC et FC de nuit dans tes valeurs habituelles."
    # what is out of its usual values is what the sentence says, never the signals that are fine (owner, 23 Dec 2026)
    low = sante.verdict({**page, "state": {"tone": "warn", "word": "Signaux à surveiller", "text": None, "reasons": [
        {"key": "hrv", "tone": "warn", "label": "VFC plus basse que d'habitude"},
        {"key": "short", "tone": "warn", "label": "Sommeil court"}]}})
    assert low["text"] == "VFC plus basse que d'habitude. Sommeil court."
    assert sante.verdict({"state": None}) is None


async def test_the_computed_page_is_reused_until_the_data_change(as_user: AsyncClient, db_session: AsyncSession,
                                                                 test_user: User, monkeypatch):
    """Owner, 2026-12-19 (« améliorer les performances »): every opening of Santé read 400 nights and two years of
    sessions again and computed every card, although the data change only at a sync. The page is reused while its
    data, its profile fields and its range are the same (10 minutes at most); a new measure computes it again."""
    from datetime import date as _date

    from app.models.health import HealthMetric
    from app.routers import sante as sante_router

    computed = []
    real = sante_router.health_page

    async def counted(*a, **k):
        computed.append(k.get("r"))
        return await real(*a, **k)
    monkeypatch.setattr(sante_router, "health_page", counted)
    db_session.add(HealthMetric(user_id=test_user.id, date=_date.today(), metric="hr_night", value=52, source="COROS",
                                details={}))
    await db_session.commit()
    first = (await as_user.get("/sante")).text
    assert (await as_user.get("/sante")).text == first and computed == [None]
    await as_user.get("/sante?r=90")  # another range: its own page
    assert computed == [None, "90"]
    db_session.add(HealthMetric(user_id=test_user.id, date=_date.today(), metric="hrv", value=61, source="COROS",
                                details={}))
    await db_session.commit()
    await as_user.get("/sante")  # a new measure: computed again
    assert computed == [None, "90", None]
    test_user.max_heart_rate = 188  # a profile field the page reads
    await db_session.commit()
    await as_user.get("/sante")
    assert len(computed) == 4
    # the clock: past the 10-minute slot, computed again
    later = sante_router.datetime.now(sante_router.timezone.utc) + sante_router.timedelta(seconds=sante_router.PAGE_TTL_S)

    class _Later(sante_router.datetime):
        @classmethod
        def now(cls, tz=None):
            return later
    monkeypatch.setattr(sante_router, "datetime", _Later)
    await as_user.get("/sante")
    assert len(computed) == 5


async def test_a_caller_never_changes_the_kept_page(db_session: AsyncSession, test_user: User):
    """The follower's view drops the trends from its page: on its copy, never on the page kept for the athlete."""
    from app.routers.sante import cached_health_page

    page = await cached_health_page(db_session, test_user)
    page["trends"] = ["changed"]
    assert (await cached_health_page(db_session, test_user)).get("trends") != ["changed"]
