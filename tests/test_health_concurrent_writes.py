"""Two pushes of the same night in the same second (WHOOP, 24 Dec 2026: sleep.updated and recovery.updated)."""
import asyncio
from datetime import date

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.health import HealthMetric
from app.models.user import User
from app.services.health import Daily, store_daily
from app.services.health_consent import HEALTH_CONSENT_VERSION
from tests.conftest import SERVER_URL

D = date(2026, 12, 24)


@pytest.mark.skipif(not SERVER_URL, reason="needs PostgreSQL: SQLite has one writer at a time")
async def test_two_writers_of_the_same_night_wait_for_each_other(database_template):
    from datetime import datetime, timezone

    eng = create_async_engine(SERVER_URL, poolclass=NullPool)
    async with AsyncSession(eng, expire_on_commit=False) as db:  # committed for real: both writers must see it
        user = User(email="two-writers@x.fr", health_consent_at=datetime.now(timezone.utc),
                    health_consent_version=HEALTH_CONSENT_VERSION)
        db.add(user)
        await db.commit()
    try:
        async with AsyncSession(eng) as first, AsyncSession(eng) as second:
            await store_daily(first, user.id, [Daily("hrv", D, 66.4)], "WHOOP")
            other = asyncio.create_task(store_daily(second, user.id, [Daily("hrv", D, 67.0)], "WHOOP"))
            await asyncio.sleep(0.3)
            assert not other.done()
            async with AsyncSession(eng) as third:  # another source is not held up
                await asyncio.wait_for(store_daily(third, user.id, [Daily("hrv", D, 60.0)], "Oura"), 5)
            await first.commit()
            result = await asyncio.wait_for(other, 5)
            await second.commit()
        assert (result["inserted"], result["updated"]) == (0, 1)
        async with AsyncSession(eng) as db:
            assert (await db.execute(select(HealthMetric.value).where(
                HealthMetric.user_id == user.id))).scalars().all() == [67.0]
    finally:
        async with AsyncSession(eng) as db:
            await db.execute(delete(HealthMetric).where(HealthMetric.user_id == user.id))
            await db.execute(delete(User).where(User.id == user.id))
            await db.commit()
        await eng.dispose()
