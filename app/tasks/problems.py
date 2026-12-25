"""Every ten minutes: the connections begun and never finished become problems (services/problems.sweep)."""
import asyncio

from app.celery_app import celery_app


@celery_app.task(name="paceforge.problems_sweep", ignore_result=True)
def problems_sweep() -> int:
    return asyncio.run(_run())


async def _run() -> int:
    from app.database import get_task_session
    from app.services.problems import sweep

    async with get_task_session() as db:
        return await sweep(db)
