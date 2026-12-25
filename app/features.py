"""Feature switches, always read at request time so tests can flip them."""

from fastapi import HTTPException

from app.config import settings

# Route sports that only exist while cycling is on (a triathlon needs a bike leg).
CYCLING_SPORTS = ("bike", "triathlon")


def cycling_enabled() -> bool:
    return bool(settings.CYCLING_ENABLED)


def hidden_sports() -> tuple[str, ...]:
    """Route sport types to keep out of sight right now."""
    return () if cycling_enabled() else CYCLING_SPORTS


def sport_hidden(sport_type: str | None) -> bool:
    return sport_type in hidden_sports()


def require_cycling() -> None:
    """Route dependency: bike and triathlon endpoints 404 while cycling is off."""
    if not cycling_enabled():
        raise HTTPException(status_code=404)


# ── Coaching (beta, docs/coaching.md) ───────────────────────────────────────
# Open to every account since 21 November 2026 (owner: « Non rajoute à tout le monde »). One switch remains,
# COACHING_BETA_USERS: emails, only those accounts; an « off » word (COACHING_OFF) and no email, nobody; anything
# else every account — « * » (the default), and an empty value too: a deployment tool that keeps the variable empty
# (Coolify stored the empty default of the closed beta) must not switch the feature off in silence.

COACHING_EVERYONE = "*"
COACHING_OFF = frozenset({"off", "0", "false", "non", "no", "none"})


def _coaching_words() -> list[str]:
    words = (x.strip().strip("'\"").lower() for x in (settings.COACHING_BETA_USERS or "").split(","))
    return [w for w in words if w]


def coaching_beta_emails() -> frozenset[str]:
    """The accounts Coaching is restricted to when the switch lists emails (comma-separated, case-insensitive). A
    word that is not an email (« off ») names nobody."""
    return frozenset(w for w in _coaching_words() if "@" in w)


def coaching_for_everyone() -> bool:
    """Whether every account has Coaching: « * » anywhere in the switch, or no email and no « off » word in it (the
    default, an empty value, anything unreadable)."""
    words = _coaching_words()
    return COACHING_EVERYONE in words or not (coaching_beta_emails() or COACHING_OFF.intersection(words))


def coaching_enabled() -> bool:
    """Whether the feature exists at all: switched off, no route, menu entry, card, privacy line nor task."""
    return coaching_for_everyone() or bool(coaching_beta_emails())


def personal_api_visible() -> bool:
    """Whether the personal API's option shows (the footer's « API » link, Réglages › « Accès API »). The API and the
    keys already made keep working either way (config.PERSONAL_API_VISIBLE)."""
    return bool(settings.PERSONAL_API_VISIBLE)


def mcp_enabled() -> bool:
    """Whether an assistant can be linked to an account (config.MCP_ENABLED, docs/mcp.md)."""
    return bool(settings.MCP_ENABLED)


def owner(user) -> bool:
    """Whether this account sees what went wrong for everyone (Réglages › « Problèmes », config.OWNER_EMAILS). A
    verified e-mail only: an account made on someone's address proves nothing."""
    email = (getattr(user, "email", None) or "").strip().lower()
    listed = {x.strip().strip("'\"").lower() for x in (settings.OWNER_EMAILS or "").split(",")}
    return bool(email) and bool(getattr(user, "email_verified", False)) and email in listed


def coaching_for(user) -> bool:
    """Whether this account has Coaching: any signed-in account by default, the listed emails when restricted."""
    if user is None:
        return False
    if coaching_for_everyone():
        return True
    email = (getattr(user, "email", None) or "").strip().lower()
    return bool(email) and email in coaching_beta_emails()


# ── Coaching › the plan adjusted by an AI (docs/coaching.md › « L’ajustement par une IA ») ─────────────────
# Dark until PLAN_AI_ENABLED with a model id and an API key (config.Settings.plan_ai_ready), and only where Coaching
# is; PLAN_AI_PILOT_USERS limits it to listed account ids or e-mails (a pilot). Each athlete then turns it on in Réglages.

def plan_ai_enabled() -> bool:
    """Whether the feature exists at all: off, no route, no switch, no task, no line in the privacy policy."""
    return settings.plan_ai_ready and coaching_enabled()


def plan_ai_pilot_ids() -> set[int]:
    return {int(x) for x in settings.PLAN_AI_PILOT_USERS.replace(" ", "").split(",") if x.isdigit()}


def plan_ai_pilot_emails() -> set[str]:
    """The pilot's accounts named by their e-mail (as COACHING_BETA_USERS does), lower-cased."""
    words = (x.strip().strip("'\"").lower() for x in (settings.PLAN_AI_PILOT_USERS or "").split(","))
    return {w for w in words if "@" in w}


def plan_ai_for(user) -> bool:
    """Whether this account is offered the switch: the feature on, Coaching for it, and in the pilot when there is
    one. (Its consent, and an official Garmin link that rules it out, are services/plan_ai's.)"""
    if user is None or not plan_ai_enabled() or not coaching_for(user):
        return False
    ids, emails = plan_ai_pilot_ids(), plan_ai_pilot_emails()
    if not ids and not emails:
        return True
    return getattr(user, "id", None) in ids or (getattr(user, "email", None) or "").strip().lower() in emails


def coaching_beat_schedule() -> dict:
    """What celery beat runs for Coaching: nothing while it is switched off (read once, when the worker starts, as
    any setting). Daily at 03:27 UTC, off the other rounds' minutes: yesterday's sessions matched or marked missed,
    the adaptation re-read, the plan extended (app.tasks.coaching). It walks the plans that exist: an account that
    never made one costs nothing."""
    if not coaching_enabled():
        return {}
    from celery.schedules import crontab

    # and, every hour at :12, the form's round: the plans whose athlete turned « Adapter mes séances à ma forme » on,
    # in their own morning, until this morning's index is read (none has the option: one small query, nothing more)
    # and, every 3 hours at :47, the calendars of the athletes who gave an address in « Mon agenda » are read again
    # and, every ten minutes, today's session on the COROS watches (services/coros_watch), 5:00 to 22:00 on each clock
    # and, every ten minutes, « Séance du jour » by push from 7:30 on each athlete's clock (services/push_matin)
    return {"coaching-daily": {"task": "paceforge.coaching_daily", "schedule": crontab(hour=3, minute=27)},
            "push-morning": {"task": "paceforge.push_morning", "schedule": crontab(minute="4-59/10")},
            "coros-workouts": {"task": "paceforge.coros_workouts", "schedule": crontab(minute="9-59/10")},
            "coaching-morning": {"task": "paceforge.coaching_morning", "schedule": crontab(minute=12)},
            "coaching-agenda": {"task": "paceforge.coaching_agenda_round",
                                "schedule": crontab(minute=47, hour="*/3")}}
