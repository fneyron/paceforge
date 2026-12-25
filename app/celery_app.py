import logging

from celery import Celery, signals
from celery.schedules import crontab
from kombu import Exchange, Queue

from app.config import settings
from app.connectors import beat_schedule as official_beat_schedule
from app.features import coaching_beat_schedule
from app.error_alerts import install as install_error_alerts
from app.sentry import init_sentry

logging.getLogger("httpx").setLevel(logging.WARNING)  # request URLs can carry tokens

init_sentry()  # once per process; nothing while SENTRY_DSN is empty
install_error_alerts()  # every new error mailed to ALERT_EMAIL, once an hour per kind; nothing while empty


@signals.after_setup_logger.connect
def _alerts_after_celery_logging(**_kwargs) -> None:
    install_error_alerts()  # a worker resets the root logger's handlers when it starts: the alerts go back on


celery_app = Celery(
    "paceforge",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.REDIS_URL,
    include=["app.tasks.initial_sync", "app.tasks.poll_activities", "app.tasks.webhook_sync",
             "app.tasks.coros_sync", "app.tasks.official_connectors"],
)

# ── Time limits ─────────────────────────────────────────────────────────────
# The longest single runs, measured from the code: a first Strava import stops at the app's share of its quota
# and returns (services.strava._note_quota), some 250 requests at most, minutes; one COROS link, 45 calls of 30 s
# at most, 23 min at worst (services.coros); the hourly rounds sync every link due, one after the other. The hard
# limit bounds a round to about three slow COROS links: what it did not reach leads the next round (oldest
# first), nothing runs twice. The soft limit raises SoftTimeLimitExceeded in the task first: the rounds log it
# as a failed round, a first import counts it as a failed attempt (retried after its countdown).
TASK_SOFT_TIME_LIMIT_S = 55 * 60
TASK_TIME_LIMIT_S = 60 * 60

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_reject_on_worker_lost=True,
    broker_connection_retry_on_startup=True,
    # nothing reads the results: none is written to Redis (the few a caller asks for expire after an hour)
    task_ignore_result=True,
    result_expires=3600,
    task_soft_time_limit=TASK_SOFT_TIME_LIMIT_S,
    task_time_limit=TASK_TIME_LIMIT_S,
    # a child past this (KiB) is replaced between two tasks: one the kernel kills instead loses its task to an
    # immediate retry (task_reject_on_worker_lost), a first import that cannot fit would loop
    worker_max_memory_per_child=700 * 1024,
    beat_schedule={
        "poll-new-activities": {
            "task": "paceforge.poll_new_activities",
            "schedule": crontab(minute="7-59/10"),  # every 10 min: the webhook's fallback (tasks/poll_activities)
        },
        # the hourly round, off the poll's minutes (:07, :17… :57); each link is synced every 2 h. The former
        # Garmin link's round (« sync-garmin », :42) is gone: that link is closed (4 Dec. 2026)
        "sync-coros": {
            "task": "paceforge.sync_coros",
            "schedule": crontab(minute=12),
        },
    },
)

# ── Strava rounds and long syncs ────────────────────────────────────────────
# Beat runs inside the worker (`worker --beat`, docker-compose.prod.yml): that worker must never run as two
# replicas, or every beat entry fires twice (each athlete's poll queued twice, two COROS rounds at once).
# More workers can be added without --beat; beat stays in exactly one process.
#
# A task taken but not yet acknowledged (acks_late) is handed out again after the broker's visibility timeout.
# Every task that ends — done, failed, or killed by the hard limit, acknowledged all the same
# (acks_on_failure_or_timeout) — is acknowledged within TASK_TIME_LIMIT_S of being taken, and a worker takes
# at most one task per process (prefetch 1), so none waits taken. Twice the limit is the smallest value no
# running task can reach — a slow one would otherwise run twice at once. Only a task lost with its worker (a
# crash, the kernel's OOM kill, a deploy's SIGKILL after the 12 min of grace) comes back: within 2 h, not 6.
# A countdown longer than it would be delivered twice too: the longest retry wait is the webhook's 15 min; the
# waits after a failed first import are the round's, not ETAs.
celery_app.conf.broker_transport_options = {"visibility_timeout": 2 * TASK_TIME_LIMIT_S}
# The long syncs have a queue of their own: the first imports, the rounds, and one link's own sync (a press of
# « Synchroniser maintenant », 10 to 23 min). A worker started without -Q consumes both; as deployed, a worker
# `-Q celery` beside the `-Q long` one keeps the polls and the webhook events moving during them.
celery_app.conf.task_queues = tuple(  # each its own binding (two on one key would both get every message)
    Queue(name, Exchange(name, type="direct"), routing_key=name) for name in ("celery", "long"))
celery_app.conf.task_default_queue = "celery"
celery_app.conf.task_routes = {name: {"queue": "long"} for name in (
    "paceforge.initial_sync", "paceforge.sync_coros",
    "paceforge.sync_coros_user", "paceforge.official_coros_sync",
    "paceforge.official_wahoo_sync", "paceforge.official_polar_sync", "paceforge.official_round")}

# Expired Strava link attempts are purged every hour (app.tasks.oauth_cleanup)
celery_app.conf.include = [*celery_app.conf.include, "app.tasks.oauth_cleanup"]
celery_app.conf.beat_schedule["purge-oauth-attempts"] = {
    "task": "paceforge.purge_oauth_attempts",
    "schedule": crontab(minute=37),
}

# The COROS contract's hourly sweep (services.coros_data): COROS data of athletes without a COROS link goes
celery_app.conf.beat_schedule["coros-retention"] = {
    "task": "paceforge.coros_retention",
    "schedule": crontab(minute=52),
}

# The official connectors' round (COROS, Garmin, Wahoo, Polar: app.connectors): scheduled only while one is active
celery_app.conf.beat_schedule.update(official_beat_schedule())

# Coaching (beta, docs/coaching.md): its daily round, scheduled unless COACHING_BETA_USERS switches Coaching off
celery_app.conf.include = [*celery_app.conf.include, "app.tasks.coaching"]
# « C'était comment ? » by push after a run (services/push_ressenti): subscribes to new activities on import
celery_app.conf.include = [*celery_app.conf.include, "app.tasks.push"]
celery_app.conf.beat_schedule.update(coaching_beat_schedule())
# what is to be told (services/notifications): sent within the minute; the events of the next day, in the evening
celery_app.conf.beat_schedule["notifications-send"] = {
    "task": "paceforge.notifications_send", "schedule": crontab(minute="*"), "options": {"expires": 55}}
celery_app.conf.beat_schedule["notifications-eve"] = {
    "task": "paceforge.notifications_eve", "schedule": crontab(minute="2-59/10")}

# The connections begun in an app or on the site and never finished (services/problems)
celery_app.conf.include = [*celery_app.conf.include, "app.tasks.problems"]
celery_app.conf.beat_schedule["problems-sweep"] = {
    "task": "paceforge.problems_sweep", "schedule": crontab(minute="6-59/10")}

# Coaching › the plan adjusted by an AI (services/plan_ai): one athlete's call, queued after a debounce by the plan's
# reading, never by beat; the worker loads it only while the feature is configured (read once, when it starts)
if settings.plan_ai_ready:
    celery_app.conf.include = [*celery_app.conf.include, "app.tasks.plan_ai"]
