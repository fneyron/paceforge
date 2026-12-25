"""Coaching › « Discuter de mon plan » (services/plan_chat, docs/coaching.md). The provider is never called: its client
is a fake. Here: nothing exists while the AI is off; the consent of its own, given and withdrawn; what is sent (never
health, Garmin, a name); the answer, the failures, the caps; a proposal shown, applied once and only as the plan's
rules allow; what a follower gets; the erasing."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from sqlalchemy import select

from app.config import settings
from app.models.coaching import CoachingPlan, CoachingSession
from app.models.plan_ai import PlanAdjustment, PlanAiCall, PlanMessage
from app.models.route import Route
from app.models.user import User
from app.services import coaching as co
from app.services import chat_files, plan_ai, plan_ai_client, plan_chat
from tests.test_plan_ai import HTMX, NOW, FakeAI, _as, _free, _plan, _ref, _rows, _run, ai_on, athlete  # noqa: F401

URL = "/coaching/discussion"


@pytest.fixture
def queued(monkeypatch):
    sent: list[int] = []
    monkeypatch.setattr(plan_chat, "queue", sent.append)
    return sent


@pytest.fixture
async def talking(client, db_session, athlete, ai_on, queued):  # noqa: F811
    """An athlete with a plan who turned the discussion on."""
    plan = await _plan(client, db_session, athlete)
    assert (await client.post(f"{URL}/accord", data={"value": "on"})).status_code == 303
    return plan


def _says(text="Ta semaine est dans tes habitudes.", changes=(), pause=None) -> plan_chat.Answer:
    return plan_chat.Answer(answer=text, changes=list(changes), pause_days=pause)


def _shorter(ref: str, minutes: int) -> plan_ai_client.Change:
    return plan_ai_client.Change(ref=ref, action="duration", minutes=minutes, reason="Tu dis être fatigué : plus court.")


async def _messages(db, user) -> list[PlanMessage]:
    return list((await db.execute(select(PlanMessage).where(PlanMessage.user_id == user.id).order_by(PlanMessage.id)
                                  .execution_options(populate_existing=True))).scalars())


async def _ask(client, db, user, queued, text="Ma semaine est-elle trop chargée ?", ai=None) -> PlanMessage:
    r = await client.post(URL, data={"text": text}, headers=HTMX)
    assert r.status_code == 200, r.text
    assert "Je regarde ton plan…" in r.text
    await plan_chat.answer(db, queued[-1], ai=ai)
    return (await _messages(db, user))[-1]


# ── who has it, and the consent ─────────────────────────────────────────────

async def test_nothing_exists_while_the_ai_is_off(client, db_session, athlete):  # noqa: F811
    await _plan(client, db_session, athlete)
    athlete.plan_chat_consent_at = NOW
    assert (await client.get(URL)).status_code == 404
    assert (await client.post(URL, data={"text": "Bonjour"})).status_code == 404
    page = (await client.get("/coaching")).text
    assert "discussion" not in page and "Discuter de mon plan" not in page
    assert "Discuter de mon plan" not in (await client.get("/privacy")).text


async def test_the_way_in_the_consent_and_its_withdrawal(client, db_session, athlete, ai_on, queued):  # noqa: F811
    assert (await _as(client, athlete).get(URL)).headers["location"] == "/coaching", "no plan: nothing to discuss"
    await db_session.refresh(athlete)
    assert 'id="chat-button"' not in (await client.get("/settings")).text
    await _plan(client, db_session, athlete)
    assert not plan_chat.floats(User(id=athlete.id, email=athlete.email)), "an account just made: no reading of the database"
    await db_session.refresh(athlete)
    for path, shown in (("/coaching", True), ("/simulator", True), ("/activities", True), ("/sante", False), ("/settings", False)):
        text = (await client.get(path)).text
        assert ('id="chat-button" href' in text, 'id="chat-button" hidden href' in text) == (shown, not shown), path
    page = (await client.get(URL)).text
    assert plan_chat.CONSENT_SENT in page and "hors de l’Union européenne" in page and "sur ta santé" in page
    assert 'id="chat-text"' not in page, "nothing to write before the consent"
    assert (await client.post(URL, data={"text": "Bonjour"})).status_code == 404 and not queued
    athlete.plan_ai_consent_at = NOW  # the adjustment's consent is not this one
    assert not plan_chat.active(athlete)

    await client.post(f"{URL}/accord", data={"value": "on"})
    page = (await client.get(URL)).text
    assert 'id="chat-text"' in page and all(s in page for _, s in plan_chat.STARTERS)
    assert "coach" not in page.split('id="chat"')[1].split("</form>")[0].replace("/coaching", "")
    await _ask(client, db_session, athlete, queued, ai=FakeAI(_says()))
    assert (await client.post(f"{URL}/accord", data={"value": "off"})).status_code == 303
    assert athlete.plan_chat_consent_at is None and await _messages(db_session, athlete) == []
    assert (await client.get("/privacy")).text.count("Discuter de ton plan.") == 1


async def test_a_session_opens_its_own_question_never_another_athletes(client, db_session, athlete, talking):  # noqa: F811
    row = next(r for r in await _rows(db_session, athlete) if r.status == co.PLANNED)
    assert "À propos de ma séance du" in (await client.get(f"{URL}?seance={row.id}")).text
    other = User(email="autre@x.fr", email_verified=True, timezone="UTC")
    db_session.add(other)
    await db_session.flush()
    assert await plan_chat.about(db_session, other, row.id) is None


# ── the exchange ────────────────────────────────────────────────────────────

async def test_a_question_and_its_answer(client, db_session, athlete, talking, queued):  # noqa: F811
    ai = FakeAI(_says("Non : 3 h cette semaine, comme d’habitude. <b>Garde</b> le rythme."))
    reply = await _ask(client, db_session, athlete, queued, ai=ai)
    assert reply.status == "ok" and reply.proposal is None
    page = (await client.get(f"{URL}/fil", headers=HTMX)).text
    assert "3\u00a0h cette semaine" in page and "&lt;b&gt;" in page and "<b>Garde" not in page
    assert "Appliquer" not in page and "Aujourd’hui" in page
    assert 'id="chat-text"' not in page, "the field is never swapped: the phone's keyboard stays open"
    call = (await db_session.execute(select(PlanAiCall))).scalar_one()
    assert (call.trigger, call.status, call.output_tokens, call.proposal) == ("discussion", "ok", 1400, None)

    # the next question carries the exchange before it, then the dossier of now
    await _ask(client, db_session, athlete, queued, "Et la suivante ?", ai=ai)
    sent = ai.calls[-1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert sent[0]["content"] == "Ma semaine est-elle trop chargée ?" and sent[1]["content"].startswith("Non : 3 h")
    assert sent[-1]["content"][0]["text"].startswith("<dossier>") and sent[-1]["content"][1]["text"] == "Et la suivante ?"
    assert ai.calls[-1]["system"][0]["text"] == plan_chat.SYSTEM and "tools" not in ai.calls[-1]


async def test_what_is_sent_holds_no_health_garmin_nor_name(client, db_session, athlete, talking, queued,  # noqa: F811
                                                            monkeypatch):
    monkeypatch.setattr(settings, "PLAN_AI_HEALTH_DATA", True)
    monkeypatch.setattr(settings, "PLAN_AI_GARMIN_DATA", True)
    athlete.plan_ai_consent_at = NOW  # the adjustment may send both; the discussion does not
    db_session.add(_run(athlete, date.today() - timedelta(days=3), 77, 1, name="Tour du lac secret", garmin=987654))
    await db_session.flush()
    ai = FakeAI(_says())
    await _ask(client, db_session, athlete, queued, ai=ai)
    dossier = ai.calls[0]["messages"][-1]["content"][0]["text"]
    for absent in ("recovery_mornings", "low_mornings", "Iris", "Confidentielle", "iris.secret", "secret", "987654",
                   '"minutes":77'):
        assert absent not in dossier, absent
    for present in ("strength_sessions", "plan_rules", "envelope", "next_14_days"):
        assert f'"{present}"' in dossier


@pytest.mark.parametrize("ai", [FakeAI(exc=anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.invalid"))), FakeAI(None), FakeAI(_says(" ")),
                                FakeAI(_says(), stop="refusal"), FakeAI(_says(), stop="max_tokens")])
async def test_an_answer_that_fails_says_so_and_can_be_asked_again(client, db_session, athlete, talking,  # noqa: F811
                                                                   queued, ai):
    reply = await _ask(client, db_session, athlete, queued, ai=ai)
    assert reply.status == "error" and reply.text == ""
    page = (await client.get(URL)).text
    assert plan_chat.FAILED in page and "chat-text" in page
    good = FakeAI(_says())
    assert (await _ask(client, db_session, athlete, queued, ai=good)).status == "ok"
    assert all(m["content"] for m in good.calls[0]["messages"]), "the answer that failed is not sent back"


async def test_one_at_a_time_a_lost_answer_and_the_caps(client, db_session, athlete, talking, queued,  # noqa: F811
                                                        monkeypatch):
    await client.post(URL, data={"text": "Un"}, headers=HTMX)
    assert (await client.get(f"{URL}/fil", headers=HTMX)).status_code == 204, "still on its way"
    r = await client.post(URL, data={"text": "Deux"}, headers=HTMX)
    assert plan_chat.WAIT in r.text and len(queued) == 1
    for m in await _messages(db_session, athlete):  # its task was lost
        m.created_at = m.created_at - plan_chat.STALE
    await db_session.flush()
    assert plan_chat.FAILED in (await client.get(f"{URL}/fil", headers=HTMX)).text

    assert plan_chat.EMPTY in (await client.post(URL, data={"text": "  "}, headers=HTMX)).text
    assert plan_chat.TOO_LONG in (await client.post(URL, data={"text": "a" * 1001}, headers=HTMX)).text
    monkeypatch.setattr(settings, "PLAN_CHAT_DAILY_PER_ATHLETE", 1)
    await client.post(f"{URL}/effacer")
    assert await _messages(db_session, athlete) == []
    r = await client.post(URL, data={"text": "Trois"}, headers=HTMX)
    assert plan_chat.CAPPED in r.text and "Trois" in r.text, "erasing gives no message back; what was typed stays"
    assert len(queued) == 1
    assert not await plan_ai.capped(db_session, athlete.id, datetime.now(timezone.utc)), "its caps are its own"


async def test_withdrawn_or_erased_meanwhile_nothing_is_written(client, db_session, athlete, talking, queued):  # noqa: F811
    await client.post(URL, data={"text": "Un"}, headers=HTMX)
    athlete.plan_chat_consent_at = None
    await db_session.flush()
    ai = FakeAI(_says())
    assert not await plan_chat.answer(db_session, queued[-1], ai=ai) and ai.calls == [], "nothing sent"
    await plan_chat.erase(db_session, athlete.id)
    assert not await plan_chat.answer(db_session, queued[-1], ai=ai) and ai.calls == []


# ── a proposal ──────────────────────────────────────────────────────────────

async def test_a_proposal_waits_for_the_tap_then_is_an_adjustment_like_any_other(client, db_session, athlete,  # noqa: F811
                                                                                 talking, queued):
    row = await _free(db_session, athlete, date.today())
    was = row.minutes
    ref = await _ref(db_session, talking, athlete, row)
    bad = plan_ai_client.Change(ref=ref, action="duration", minutes=900, reason="Trop long pour les règles.")
    reply = await _ask(client, db_session, athlete, queued, ai=FakeAI(_says(changes=[bad, _shorter(ref, 30)])))
    assert [x["session"] for x in reply.proposal["changes"]] == [row.id], "what breaks a bound is never offered"
    page = (await client.get(URL)).text
    assert page.count('id="chat-apply"') == 1 and "pf-vs-now" in page and "pf-adjust-after" not in page
    assert (await db_session.get(CoachingSession, row.id)).minutes == was, "nothing moves before the tap"

    r = await client.post(f"{URL}/{reply.id}/appliquer", headers=HTMX)
    assert "Appliqué" in r.text and "Voir dans mon plan" in r.text and 'id="chat-apply"' not in r.text
    await client.post(f"{URL}/{reply.id}/appliquer", headers=HTMX)  # a second tap
    adj = (await db_session.execute(select(PlanAdjustment))).scalar_one()
    assert (adj.trigger, adj.session_id, adj.after["minutes"]) == ("discussion", row.id, 30)
    assert (await db_session.get(CoachingSession, row.id)).minutes == 30
    await plan_ai.undo(db_session, athlete, adj.id)
    assert (await db_session.get(CoachingSession, row.id)).minutes == was


async def test_an_answer_on_the_load_draws_the_weeks_and_offers_nothing(client, db_session, athlete, talking, queued):  # noqa: F811
    said = _says()
    said.draw = "semaines"
    reply = await _ask(client, db_session, athlete, queued, ai=FakeAI(said))
    assert reply.proposal == {"draw": "semaines"}, "which drawing, never its figures"
    page = (await client.get(URL)).text
    assert page.count('class="pf-weeks"') == 1 and 'id="chat-apply"' not in page
    r = await client.post(f"{URL}/{reply.id}/appliquer", headers=HTMX)
    assert r.status_code == 200 and plan_chat.GONE in r.text


async def test_a_change_that_changes_nothing_is_not_offered(client, db_session, athlete, talking, queued):  # noqa: F811
    row = await _free(db_session, athlete, date.today())
    ref = await _ref(db_session, talking, athlete, row)
    reply = await _ask(client, db_session, athlete, queued, ai=FakeAI(_says(changes=[_shorter(ref, row.minutes)])))
    assert reply.status == "ok" and reply.proposal is None


async def test_a_plan_that_moved_refuses_an_old_proposal(client, db_session, athlete, talking, queued):  # noqa: F811
    row = await _free(db_session, athlete, date.today())
    ref = await _ref(db_session, talking, athlete, row)
    reply = await _ask(client, db_session, athlete, queued, ai=FakeAI(_says(changes=[_shorter(ref, 30)])))
    assert reply.proposal
    row.minutes, row.pinned = row.minutes + 5, True  # the athlete changed it since
    await db_session.flush()
    r = await client.post(f"{URL}/{reply.id}/appliquer", headers=HTMX)
    assert plan_chat.GONE in r.text
    assert (await db_session.execute(select(PlanAdjustment))).first() is None

    other = User(email="autre@x.fr", email_verified=True, timezone="UTC", plan_chat_consent_at=NOW)
    db_session.add(other)
    await db_session.flush()
    with pytest.raises(co.Invalid):
        await plan_chat.apply(db_session, other, reply.id)


async def test_ill_a_pause_is_offered(client, db_session, athlete, talking, queued):  # noqa: F811
    reply = await _ask(client, db_session, athlete, queued, "Je suis malade", ai=FakeAI(_says("Repose-toi.", pause=3)))
    assert reply.proposal == {"pause": 3}
    assert "Pause de 3 jours" in (await client.get(URL)).text
    r = await client.post(f"{URL}/{reply.id}/appliquer", headers=HTMX)
    assert "Appliqué" in r.text
    plan = (await db_session.execute(select(CoachingPlan).where(CoachingPlan.user_id == athlete.id))).scalar_one()
    today = (await co.clock(db_session, athlete)).today
    assert co.pause_at(plan, today)[1] == today + timedelta(days=2)


# ── kept, erased ────────────────────────────────────────────────────────────

async def test_thirty_days_and_gone_with_the_plan(client, db_session, athlete, talking, queued):  # noqa: F811
    await _ask(client, db_session, athlete, queued, ai=FakeAI(_says()))
    old = (await _messages(db_session, athlete))[0]
    old.created_at = NOW - timedelta(days=plan_chat.KEPT_DAYS, hours=1)
    await db_session.flush()
    await plan_chat.purge(db_session)
    assert len(await _messages(db_session, athlete)) == 1
    await client.post("/coaching/stop")
    await db_session.refresh(athlete)
    assert await _messages(db_session, athlete) == [] and athlete.plan_chat_consent_at is None


async def test_it_is_a_chat(client, db_session, athlete, talking, queued):  # noqa: F811
    """Owner, 24 Dec 2026: « il faut que ce soit un chat non ? » (the field under the messages, never swapped)."""
    assert 'id="chat-button"' not in (await client.get(URL)).text, "nothing floats over the chat itself"
    await _ask(client, db_session, athlete, queued, ai=FakeAI(_says()))
    for m in await _messages(db_session, athlete):
        m.created_at = m.created_at - timedelta(days=1)
    await db_session.flush()
    r = await client.post(URL, data={"text": "Et demain ?"}, headers=HTMX)
    assert 'id="chat-form"' not in r.text and "pf-chat-dots" in r.text
    assert r.text.count("pf-chat-date") == 2 and r.text.index("Hier") < r.text.index("Aujourd’hui")
    page = (await client.get(URL)).text
    assert page.index('id="chat"') < page.index('id="chat-form"') and "js/plan-chat.js" in page


# ── the races, and the club's planning as a file (owner, 24 Dec 2026) ───────

@pytest.fixture
def files(monkeypatch):
    kept: dict[int, dict] = {}

    async def keep(message_id, kind, data):
        kept[message_id] = {"type": "document" if kind == chat_files.PDF else "image", "source": {"data": data}}

    async def read(message_id):
        return kept.get(message_id)

    async def forget(ids):
        for i in ids:
            kept.pop(i, None)

    for name, f in (("keep", keep), ("read", read), ("forget", forget)):
        monkeypatch.setattr(chat_files, name, f)
    return kept


def _jpeg(exif=b"GPS 48.8566") -> bytes:
    def part(marker, body):
        return bytes([0xFF, marker]) + (len(body) + 2).to_bytes(2, "big") + body
    return b"\xff\xd8" + part(0xE0, b"JFIF\0") + part(0xE1, b"Exif\0\0" + exif) + part(0xDB, b"q" * 64) + part(0xDA, b"s") + b"pixels\xff\xd9"


def test_a_photo_loses_where_it_was_taken():
    kind, data = chat_files.clean(_jpeg())
    assert kind == "photo" and b"GPS" not in data and b"JFIF" in data and data.endswith(b"pixels\xff\xd9")
    for bad in (b"GIF89a", b"\xff\xd8\xff", b"%PDF-1.7" + b"x" * chat_files.MAX_BYTES):
        with pytest.raises(chat_files.Unreadable):
            chat_files.clean(bad)


async def test_a_file_goes_with_its_message_and_is_erased(client, db_session, athlete, talking, queued, files):  # noqa: F811
    r = await client.post(URL, files={"fichier": ("club.jpg", _jpeg(), "image/jpeg")}, headers=HTMX)
    assert r.status_code == 200 and "Photo" in r.text
    # nothing is said in the athlete's place, least of all what the picture is
    assert "planning" not in r.text and (await _messages(db_session, athlete))[-2].text == ""
    ai = FakeAI(_says("Quel est ton groupe ?"))
    assert await plan_chat.answer(db_session, queued[-1], now=NOW, ai=ai)
    said = ai.calls[-1]["messages"][-1]["content"]
    assert [b["type"] for b in said] == ["text", "image", "text"] and b"GPS" not in said[1]["source"]["data"]
    assert said[2]["text"] == plan_chat.FILE_ALONE
    # the next message still has it, where it was
    await _ask(client, db_session, athlete, queued, "Le groupe 2", ai=ai)
    first = ai.calls[-1]["messages"][0]["content"]
    assert [b["type"] for b in first] == ["image", "text"]
    files.clear()  # past its hour
    await _ask(client, db_session, athlete, queued, "Et ensuite ?", ai=ai)
    assert ai.calls[-1]["messages"][0]["content"].startswith(plan_chat.FILE_GONE)
    r = await client.post(URL, files={"fichier": ("club.gif", b"GIF89a", "image/gif")}, headers=HTMX)
    assert "Envoie une photo" in r.text
    await client.post(URL, files={"fichier": ("club.jpg", _jpeg(), "image/jpeg")}, headers=HTMX)
    assert files
    await client.post(f"{URL}/effacer")
    assert not files and await _messages(db_session, athlete) == []


async def test_a_picture_sent_before_is_no_longer_called_the_clubs(client, db_session, athlete, talking, queued, files):  # noqa: F811
    """Until 25 Dec 2026 the app wrote « Voici le planning de mon club » for whoever sent a file without a word."""
    await client.post(URL, files={"fichier": ("a.jpg", _jpeg(), "image/jpeg")}, headers=HTMX)
    ai = FakeAI(_says("Je vois un profil de course."))
    assert await plan_chat.answer(db_session, queued[-1], now=NOW, ai=ai)
    (await _messages(db_session, athlete))[0].text = plan_chat.OLD_FILE_TEXT
    await db_session.commit()
    assert plan_chat.OLD_FILE_TEXT not in (await client.get(URL)).text
    await _ask(client, db_session, athlete, queued, "Et ensuite ?", ai=ai)
    assert ai.calls[-1]["messages"][0]["content"][1]["text"] == plan_chat.FILE_ALONE
    # typed without a file, the same words are the athlete's
    await _ask(client, db_session, athlete, queued, plan_chat.OLD_FILE_TEXT, ai=ai)
    assert ai.calls[-1]["messages"][-1]["content"][-1]["text"] == plan_chat.OLD_FILE_TEXT


async def test_a_pdf_too_long_is_never_sent(client, db_session, athlete, talking, queued, files):  # noqa: F811
    class Counting(FakeAI):
        tokens = chat_files.MAX_TOKENS + 1

        async def count_tokens(self, **req):
            return SimpleNamespace(input_tokens=self.tokens)

    await client.post(URL, files={"fichier": ("club.pdf", b"%PDF-1.7 ...", "application/pdf")}, headers=HTMX)
    ai = Counting(_says())
    assert await plan_chat.answer(db_session, queued[-1], now=NOW, ai=ai) and ai.calls == []
    assert (await _messages(db_session, athlete))[-1].text == plan_chat.FILE_LONG
    ai.tokens = 9000
    await _ask(client, db_session, athlete, queued, "Et lui ?", ai=ai)
    assert ai.calls[-1]["messages"][0]["content"][0]["type"] == "document"


async def test_a_race_opens_the_chat_on_it(client, db_session, athlete, talking):  # noqa: F811
    race = Route(user_id=athlete.id, name="Trail des Crêtes", total_distance_km=42, total_elevation_gain=2100,
                 race_date="2099-02-16", sport_type="trail", target_time_s=18000)
    old = Route(user_id=athlete.id, name="Semi", total_distance_km=21.1, race_date="2020-02-16", sport_type="road",
                result_json={"total_elapsed_s": 6000})
    db_session.add_all([race, old])
    await db_session.flush()
    page = (await client.get(f"{URL}?course={race.id}")).text
    assert "À propos de ma course « Trail des Crêtes » du 16 févr. 2099 (trail, 42 km, 2100 m D+, objectif 5h00)" in page
    asks = (await plan_chat.about(db_session, athlete, None, None, old.id))
    assert asks["asks"][0][1] == "Fais le bilan" and "21,1 km, courue en 1h40" in asks["draft"]
    nearest = await plan_chat.about(db_session, athlete, None, None, 0)
    assert nearest["title"] and nearest["draft"] == ""
    other = User(email="autre@x.fr", email_verified=True, timezone="UTC")
    db_session.add(other)
    await db_session.flush()
    assert await plan_chat.about(db_session, other, None, None, race.id) is None


def test_the_button_stands_where_there_is_something_to_talk_about():
    where = plan_chat.about_page
    assert where("/coaching") and where("/activity/3") and where("/sante/muscles")
    assert where("/simulator") == f"{URL}?course=0"
    assert where("/sante") is None and where("/settings") is None


async def test_the_chat_closes_with_a_cross(client, athlete, talking):  # noqa: F811
    page = (await client.get(URL)).text
    assert page.count('class="pf-back pf-chat-close" href="/coaching" aria-label="Fermer la discussion"') == 1
    assert page.count('class="pf-back') == 1, "one way out, back.js's"


async def test_the_chat_opens_over_the_page(client, db_session, athlete, talking):  # noqa: F811
    """Closing it asks nothing of the server (owner, 25 Dec 2026): the button's pages carry the chat's own script."""
    await db_session.refresh(athlete)
    page = (await client.get("/coaching")).text
    assert page.index("js/plan-chat.js") < page.index("js/chat-button.js") and "htmx" in page
    assert (await client.get(URL)).text.count("js/plan-chat.js") == 1


@pytest.mark.parametrize("exc", [None, RuntimeError("boom")])
async def test_the_client_made_for_an_answer_is_closed_with_it(client, db_session, athlete, talking, queued,  # noqa: F811
                                                               monkeypatch, exc):
    made = FakeAI(_says(), exc=exc)
    monkeypatch.setattr(plan_chat, "make_client", lambda: made)
    await client.post(URL, data={"text": "Ma semaine est-elle trop chargée ?"}, headers=HTMX)
    assert await plan_chat.answer(db_session, queued[-1]) is (exc is None)
    assert len(made.calls) == 1 and made.closed
