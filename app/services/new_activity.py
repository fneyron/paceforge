"""« A new activity is stored »: one entry point for every feature that reacts to it (docs/coaching.md › « L’ajustement
par une IA » › « Ce qui déclenche un appel »).

Whatever brings an activity — Strava's webhook or its poll, the COROS sync, the official connectors — adds an
`Activity` row through the ORM. The session's events see it: after a flush, each new row is offered to every
subscriber (`wants(activity, now)`: cheap, no database); after the commit, each subscriber's athletes are handed to its
`enqueue(user_id)` (which queues a task: never work in the commit, which may be a web request's); a rollback forgets
them. A subscriber that fails never stops the import nor the others.

Subscribers register on import (`subscribe`): services/plan_ai (the plan read again, then the AI's trigger). The
notifications after a run (branch push-notify, services/push) hook the same three events with the same names
(`_seen`, `_committed`, `_rolled_back`) and can subscribe here instead: `subscribe("push", wants, enqueue)`.
"""
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.models.activity import Activity

logger = logging.getLogger(__name__)

RECENT = timedelta(hours=12)  # choix pratique: a run that ended longer ago (an import of history) is no news
DELAY_S = 120  # the subscribers' tasks run this long after the commit: a second source's copy has been merged by then
_PENDING = "paceforge_new_activity"

Wants = Callable[[Activity, datetime], bool]
Enqueue = Callable[[int], None]
SUBSCRIBERS: dict[str, tuple[Wants, Enqueue]] = {}


def subscribe(name: str, wants: Wants, enqueue: Enqueue) -> None:
    """`wants(activity, now)` decides at the flush (no database); `enqueue(user_id)` runs after the commit."""
    SUBSCRIBERS[name] = (wants, enqueue)


def _utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def recent(act: Activity, now: datetime, window: timedelta = RECENT) -> bool:
    """The run ended within `window` (and not more than an hour ahead: a clock off): news, not history."""
    if act.start_date is None or not act.user_id:
        return False
    end = _utc(act.start_date) + timedelta(seconds=float(act.elapsed_time or act.moving_time or 0))
    return now - window <= end <= now + timedelta(hours=1)


@event.listens_for(Session, "after_flush")
def _seen(session: Session, _context) -> None:
    if not SUBSCRIBERS:
        return
    now = datetime.now(UTC)
    for obj in session.new:
        if not isinstance(obj, Activity):
            continue
        for name, (wants, _enqueue) in SUBSCRIBERS.items():
            try:
                if wants(obj, now):
                    session.info.setdefault(_PENDING, {}).setdefault(name, set()).add(obj.user_id)
            except Exception:
                logger.exception("New activity: subscriber %s failed to read an activity", name)


@event.listens_for(Session, "after_commit")
def _committed(session: Session) -> None:
    for name, users in sorted((session.info.pop(_PENDING, None) or {}).items()):
        subscriber = SUBSCRIBERS.get(name)
        for user_id in sorted(users):
            try:
                if subscriber is not None:
                    subscriber[1](user_id)
            except Exception:
                logger.warning("New activity: %s could not queue user %d", name, user_id, exc_info=True)


@event.listens_for(Session, "after_rollback")
def _rolled_back(session: Session) -> None:
    session.info.pop(_PENDING, None)
