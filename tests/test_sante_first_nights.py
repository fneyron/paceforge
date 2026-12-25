"""« Garde ta montre la nuit » (owner, 2026-12-25): on the welcome page, then on Santé while the first nights are missing."""
from datetime import datetime, timedelta, timezone

import pytest

from app.dependencies import get_current_user
from app.models.health import HealthMetric
from app.services import sante_first

TIP, TODAY = "data-nights-tip", datetime.now(timezone.utc).date()


@pytest.fixture
async def as_user(client, test_user, db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    client._transport.app.dependency_overrides[get_current_user] = lambda: test_user
    return client


async def _nights(db, user, days, metrics=(("sleep", 450), ("hr_night", 50))):
    for d in days:
        for metric, value in metrics:
            db.add(HealthMetric(user_id=user.id, date=TODAY - timedelta(days=d), metric=metric, value=value,
                                source="COROS", details={}))
    await db.commit()


async def _tip(db, user, n, last=0, **page):
    worn = {"n": n, "last": TODAY - timedelta(days=last) if n else None}
    return await sante_first.nights_tip(db, user, {"nights_worn": worn, "today": TODAY, "state": None,
                                                   "connect": False, **page})


async def test_the_welcome_page_says_it_without_a_count(as_user, test_user):
    page = (await as_user.get("/sante")).text
    assert "Bienvenue" in page and page.count(TIP) == 1 and "sur 14" not in page


async def test_the_first_nights_are_counted_in_place_of_the_no_score_line(as_user, db_session, test_user):
    await _nights(db_session, test_user, range(3))
    page = (await as_user.get("/sante")).text
    assert page.count(TIP) == 1 and "3 nuits sur 14" in page
    assert 'class="pf-state-line sr-only"' in page


async def test_it_leaves_once_the_nights_are_there(as_user, db_session, test_user):
    await _nights(db_session, test_user, range(40))
    page = (await as_user.get("/sante")).text
    assert "pf-dials" in page and TIP not in page


async def test_never_a_reminder(db_session, test_user):
    assert await _tip(db_session, test_user, 3) == {"n": 3, "of": 14}
    assert await _tip(db_session, test_user, 14) is None
    assert await _tip(db_session, test_user, 3, last=8) is None  # taken off at night for a week
    assert await _tip(db_session, test_user, 9, state={"tone": "ok"}) is None
    assert await _tip(db_session, test_user, 0, connect=True) is None  # nothing linked: the page offers to


async def test_without_a_night_only_a_new_account_or_link_hears_it(db_session, test_user):
    assert await _tip(db_session, test_user, 0) == {"n": 0, "of": 14}
    test_user.created_at = datetime.now(timezone.utc) - timedelta(days=60)
    await db_session.commit()
    assert await _tip(db_session, test_user, 0) is None
