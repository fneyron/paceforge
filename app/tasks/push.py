"""« C'était comment ? » by push after a run (services/push_ressenti): one athlete's task, queued by the commit that
stored a new activity (services/new_activity), two minutes later; never by beat."""
import asyncio
import logging

from app.celery_app import celery_app
from app.services import push_ressenti as _push  # noqa: F401  (subscribes to new activities, on import)

logger = logging.getLogger(__name__)


@celery_app.task(name="paceforge.push_ressenti", ignore_result=True)
def push_ressenti(user_id: int) -> int:
    return asyncio.run(_run(user_id))


async def _run(user_id: int) -> int:
    from app import features
    from app.database import get_task_session

    if not features.coaching_enabled():
        return 0
    async with get_task_session() as db:
        try:
            return await _push.ask_after_run(db, user_id)
        except Exception:
            await db.rollback()
            logger.exception("Push: « C'était comment ? » failed for user %d", user_id)
            return 0


@celery_app.task(name="paceforge.push_morning", ignore_result=True)
def push_morning() -> int:
    """« Séance du jour » by push (services/push_matin), every ten minutes: each athlete from 7:30 on their clock."""
    return asyncio.run(_morning())


async def _morning() -> int:
    from app import features
    from app.database import get_task_session
    from app.services import push_matin

    if not features.coaching_enabled():
        return 0
    async with get_task_session() as db:
        return await push_matin.run(db)
