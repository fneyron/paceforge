"""Coaching › the AI adjustment's task (services/plan_ai): one athlete's queued call, after the debounce.

Queued by services/plan_ai.note (a Celery countdown of PLAN_AI_DEBOUNCE_MIN minutes), never by beat: nothing is
scheduled, and nothing runs while the feature is off (features.plan_ai_enabled), whatever is in the queue. The call
itself (the provider's answer can take minutes) runs here, never in a page's request.
"""
import asyncio
import logging

from app.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="paceforge.plan_ai_adjust", ignore_result=True)
def plan_ai_adjust(user_id: int) -> int:
    return asyncio.run(_run(user_id))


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
        return call.kept if call is not None else 0
    except Exception:
        await db.rollback()
        logger.exception("Plan AI: the adjustment failed for user %d", user_id)
        return 0
