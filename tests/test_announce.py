"""The owner's message to everyone who has the app (app/announce.py)."""
from datetime import UTC, datetime, timedelta

import pytest

from app import announce
from app.services import notifications as nt
from app.services import push_ressenti as pr
from tests.test_notifications import NOON, _rows_of, _user, out  # noqa: F401

WORDS = ("Nouvelle version", "Mets l’app à jour.")


async def _phones(db):
    ann, bob, cat, dan = [await _user(db, n) for n in ("Ann", "Bob", "Cat", "Dan")]
    for i, (user, platform) in enumerate(((ann, "ios"), (ann, "android"), (bob, "android"), (cat, "ios"))):
        await pr.register(db, user.id, f"ExponentPushToken[abcdefghij{i}]", platform)
    nt.choose(cat, nt.MORNING, nt.OFF)
    nt.choose(cat, nt.FEEL, "off")
    nt.choose(cat, nt.EVENTS, "off")
    await db.commit()
    return ann, bob, cat, dan


async def test_tried_by_one_then_told_to_all_once(db_session, out):  # noqa: F811
    ann, bob, _cat, _dan = await _phones(db_session)
    assert await announce.count(db_session) == "2 personnes, 3 téléphones (1 iPhone, 2 Android)", \
        "neither who has no phone, nor who turned everything off"
    with pytest.raises(announce.Refused, match="essayé"):
        await announce.everyone(db_session, *WORDS, now=NOON)
    await announce.trial(db_session, "BOB@x.fr", *WORDS, now=NOON)
    with pytest.raises(announce.Refused, match="essayé"):
        await announce.everyone(db_session, *WORDS, now=NOON)  # written, not sent yet
    assert await nt.send_due(db_session, NOON) == 1
    assert [p["to"] for p in out.pushes] == ["ExponentPushToken[abcdefghij2]"], "the trial: that one phone"
    with pytest.raises(announce.Refused, match="essayé"):
        await announce.everyone(db_session, "Autre titre", WORDS[1], now=NOON)
    for _ in range(2):
        await announce.everyone(db_session, *WORDS, now=NOON)
        await nt.send_due(db_session, NOON)
    assert len(out.pushes) == 3 and out.mails == [], "both phones of Ann once; Bob had it already"
    assert {(p["title"], p["body"]) for p in out.pushes} == {WORDS}
    assert {r.user_id for r in await _rows_of(db_session)} == {ann.id, bob.id}


async def test_the_trial_leaves_at_once_and_the_message_waits_for_the_morning(db_session, out):  # noqa: F811
    await _phones(db_session)
    late = datetime(2026, 12, 24, 22, 30, tzinfo=UTC)  # 23:30 in Paris
    for _ in range(2):
        await announce.trial(db_session, "bob@x.fr", *WORDS, now=late)
        assert await nt.send_due(db_session, late) == 1, "a trial may be sent again"
    await announce.everyone(db_session, *WORDS, now=late)
    assert await nt.send_due(db_session, late) == 0
    assert await nt.send_due(db_session, late + timedelta(hours=9)) == 1, "Ann: Bob had the trial"


async def test_what_cannot_leave(db_session, out):  # noqa: F811
    await _phones(db_session)
    for mail, title, body, page in (("bob@x.fr", " ", "b", "/coaching"), ("bob@x.fr", "t" * 51, "b", "/coaching"),
                                    ("bob@x.fr", "t", "b" * 179, "/coaching"), ("bob@x.fr", "t", "b", "//evil.test"),
                                    ("dan@x.fr", "t", "b", "/coaching"), ("cat@x.fr", "t", "b", "/coaching"),
                                    ("no@x.fr", "t", "b", "/coaching")):
        with pytest.raises(announce.Refused):
            await announce.trial(db_session, mail, title, body, page, now=NOON)
    assert await _rows_of(db_session) == []


def test_the_command():
    assert announce._args(["tous", "T", "B"]).page == "/coaching"
    args = announce._args(["essai", "a@b.fr", "T", "B", "/settings"])
    assert (args.what, args.mail, args.title, args.body, args.page) == ("essai", "a@b.fr", "T", "B", "/settings")


async def test_the_page_of_a_new_version_opens_the_phones_store(client):
    assert pr.opened("/mise-a-jour") == "/mise-a-jour"
    iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko)"
    android = "Mozilla/5.0 (Linux; Android 14; Pixel 7 Build/X; wv) AppleWebKit/537.36 Chrome/130 Mobile Safari/537.36"
    for agent, store, auto in ((iphone + " Mobile/15E148 PaceForge/1.1.0 (54)", "testflight.apple.com", True),
                               (iphone + " Version/26.1 Mobile/15E148 Safari/604.1", "testflight.apple.com", False),
                               (android, "play.google.com", True), ("Mozilla/5.0 (Macintosh)", None, False)):
        page = await client.get("/mise-a-jour", headers={"user-agent": agent})
        assert page.status_code == 200 and ('location.href = document' in page.text) is auto
        assert store in page.text if store else "sur ton téléphone" in page.text
