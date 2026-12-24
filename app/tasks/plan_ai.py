"""Coaching › the AI adjustment's task (services/plan_ai): one athlete's queued call, after the debounce.

Queued by services/plan_ai.note (a Celery countdown of PLAN_AI_DEBOUNCE_MIN minutes), and — a new activity stored —
by services/new_activity (the plan read again two minutes later, which may queue the call); never by beat: nothing is
scheduled, and nothing runs while the feature is off (features.plan_ai_enabled), whatever is in the queue. The call
itself (the provider's answer can take minutes) runs here, never in a page's request.
"""
import asyncio
import logging

from app.celery_app import celery_app
from app.services import plan_ai as _plan_ai  # noqa: F401  (subscribes to new activities, on import)

logger = logging.getLogger(__name__)


@celery_app.task(name="paceforge.plan_ai_adjust", ignore_result=True)
def plan_ai_adjust(user_id: int) -> int:
    return asyncio.run(_run(user_id))


@celery_app.task(name="paceforge.plan_ai_new_activity", ignore_result=True)
def plan_ai_new_activity(user_id: int) -> int:
    """Queued by the commit that stored a new activity (services/new_activity): the plan read again at once."""
    return asyncio.run(_new_activity(user_id))


@celery_app.task(name="paceforge.plan_chat_answer", ignore_result=True)
def plan_chat_answer(message_id: int) -> int:
    """« Discuter de mon plan » (services/plan_chat): one answer, queued by the message sent."""
    return asyncio.run(_chat(message_id))


async def _chat(message_id: int) -> int:
    from app import features
    from app.database import get_task_session
    from app.services import plan_chat

    if not features.plan_ai_enabled():
        return 0
    async with get_task_session() as db:
        return int(await plan_chat.answer(db, message_id))


async def _new_activity(user_id: int) -> int:
    from app import features
    from app.database import get_task_session

    if not features.plan_ai_enabled():
        return 0
    async with get_task_session() as db:
        return await new_activity(db, user_id)


async def new_activity(db, user_id: int, now=None) -> int:
    """The plan read again for a new activity, committed; how many triggers it queued. A failure is logged."""
    from app.services import plan_ai

    try:
        queued = await plan_ai.sync_after_activity(db, user_id, now)
        await db.commit()
        return len(queued)
    except Exception:
        await db.rollback()
        logger.exception("Plan AI: the plan could not be read after a new activity for user %d", user_id)
        return 0


async def _run(user_id: int) -> int:
    from app import features
    from app.database import get_task_session

    if not features.plan_ai_enabled():
        return 0
    async with get_task_session() as db:
        return await run(db, user_id)


async def run(db, user_id: int, now=None, ai=None) -> int:
    """The athlete's queue read and, when due, one adjustment, committed; how many changes were kept. A failure is
    logged and rolled back: the rule-based plan stands."""
    from app.services import plan_ai

    try:
        call = await plan_ai.run_queued(db, user_id, now, ai=ai)
        await db.commit()
        if call is not None and call.kept:  # the sessions it changed, on the athlete's watch too
            from app.services import watch_targets

            await watch_targets.check(db, user_id, now)
        return call.kept if call is not None else 0
    except Exception:
        await db.rollback()
        logger.exception("Plan AI: the adjustment failed for user %d", user_id)
        return 0
