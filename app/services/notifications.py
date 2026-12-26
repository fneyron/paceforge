"""Everything PaceForge tells an athlete outside its pages, and what they want of it (owner, 2026-12-24: « Fait un tour
complet des notifs de l'application androïd ou Apple pur que ce soit complet ainsi que les notifs mails et il faut
pouvoir gérer les notifs non ? »). docs/notifications.md lists them all.

- The choices (Réglages › Notifications): users.notification_prefs, only what differs from the defaults. Three rows
  (owner, 2026-12-24, of the first seven: « tu trouve ça optimal? »): the hour of « Séance du jour », « Ressenti », and
  « Événements et partage ». A link to reconnect is always told: without it nothing comes in any more.
- One thing said once: by mail (`mail`) only to who has no phone to tell. No choice for it, but the way out in each
  mail, and a row to have them back. The mails an account cannot do without (address to confirm, password, sign-in
  attempts) are not a choice either: services/email.
- « Séance du jour » and « C'était comment ? » keep their own senders (push_matin, push_ressenti), which read the
  choices here. Everything else is a row of `notifications`, added (`add`) in the transaction of what it is about, so
  nothing is told of a change that was not kept, and sent by the worker every minute (`send_due`).
- A row is sent once, or let go: its kind turned off since, or older than STALE. The same thing said again before it
  went (`key`) replaces its words. Nothing leaves between QUIET_FROM and QUIET_TO on the athlete's clock, unless it is
  about something that starts within a day (`urgent`).
- Nothing about health in any of them.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING

from itsdangerous import BadSignature, URLSafeSerializer
from sqlalchemy import delete, select

from app.config import settings
from app.models.event import Event, EventMember
from app.models.notification import Notification
from app.models.push import PushToken
from app.models.user import User
from app.services import events as ev
from app.services.timezones import athlete_zone

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

MORNING, FEEL, EVENTS, PLAN, LINKS, MAIL = "matin", "ressenti", "evenements", "plan", "connexions", "mail"
ANNOUNCE = "annonce"  # the owner's own words, to everyone who has the app (app/announce.py)
SESSION, RACE = "seance", "course"  # the session asked for again, a race coming (services/rappels)
WITH_MORNING = (SESSION, RACE)  # no row of their own: they go with « Séance du jour », and stop with it
SWITCHES = (FEEL, EVENTS, MAIL)  # on until turned off
UNDER = {PLAN: EVENTS}  # « Événements et partage »: one switch for what others do
KINDS = (EVENTS, PLAN, LINKS, ANNOUNCE, SESSION, RACE)  # those told by a row of `notifications`
MORNING_DEFAULT = "07:30"
MORNING_HOURS = ("05:30", "06:00", "06:30", "07:00", "07:30", "08:00", "08:30", "09:00")
OFF = "off"

QUIET_FROM, QUIET_TO = time(22, 0), time(8, 0)  # choix pratique
STALE = timedelta(hours=24)  # choix pratique: a worker down for a day tells no old news
KEPT = timedelta(days=120)  # a sent row is kept that long (never told twice), then erased
ASK_AGAIN_DAYS = 3  # choix pratique: an invitation not answered is said once more, that many days before
EVE_FROM, EVE_TO = time(18, 0), time(21, 0)  # choix pratique: « demain », the evening before an event
PLAN_EVERY = timedelta(hours=12)  # someone working on an athlete's plan is told once, not at each session
LINK_EVERY = timedelta(days=3)
BATCH = 100
EVENTS_PATH = "/coaching/evenements"


# ── the choices ─────────────────────────────────────────────────────────────

def _prefs(user: User) -> dict:
    return user.notification_prefs if isinstance(user.notification_prefs, dict) else {}


def wants(user: User, kind: str) -> bool:
    if kind == ANNOUNCE:  # no row of its own: told unless the athlete turned every notification off
        return morning_at(user) is not None or wants(user, FEEL) or wants(user, EVENTS)
    if kind in WITH_MORNING:
        return morning_at(user) is not None
    return kind == LINKS or _prefs(user).get(UNDER.get(kind, kind)) is not False


def morning_at(user: User) -> time | None:
    """When « Séance du jour » leaves, on the athlete's clock; None: never."""
    value = _prefs(user).get(MORNING, MORNING_DEFAULT)
    if value == OFF:
        return None
    return time.fromisoformat(value if value in MORNING_HOURS else MORNING_DEFAULT)


def choose(user: User, kind: str, value: str) -> bool:
    """One choice of Réglages; False when it is not one."""
    prefs = dict(_prefs(user))
    if kind == MORNING and (value == OFF or value in MORNING_HOURS):
        prefs[MORNING] = value
        if value == MORNING_DEFAULT:
            del prefs[MORNING]
    elif kind in SWITCHES and value in ("on", "off"):
        prefs[kind] = False
        if value == "on":
            del prefs[kind]
    else:
        return False
    user.notification_prefs = prefs or None
    return True


async def settings_block(db: AsyncSession, user: User) -> dict:
    """Réglages › Notifications."""
    at = morning_at(user)
    return {"morning": at.strftime("%H:%M") if at else OFF,
            "hours": [(h, f"{int(h[:2])}{ev.NNBSP}h{ev.NNBSP}{h[3:]}") for h in MORNING_HOURS],
            "on": {kind: wants(user, kind) for kind in SWITCHES},
            "phone": await db.scalar(select(PushToken.id).where(PushToken.user_id == user.id).limit(1)) is not None}


# ── « ne plus recevoir ces mails », without signing in ──────────────────────

def _signer() -> URLSafeSerializer:
    return URLSafeSerializer(settings.SECRET_KEY, salt="mail-off")


def mail_off_url(user_id: int) -> str:
    return f"{settings.BASE_URL.rstrip('/')}/notifications/mail?token={_signer().dumps(user_id)}"


def mail_off_user(token: str) -> int | None:
    try:
        value = _signer().loads(token)
    except BadSignature:
        return None
    return value if isinstance(value, int) else None


# ── what is to be told ──────────────────────────────────────────────────────

def _awake(user: User, moment: datetime) -> datetime:
    """`moment`, or the end of the athlete's night when it falls in it."""
    zone = athlete_zone(user)
    local = moment.astimezone(zone)
    if QUIET_TO <= local.time() < QUIET_FROM:
        return moment
    day = local.date() + timedelta(days=1 if local.time() >= QUIET_FROM else 0)
    return datetime.combine(day, QUIET_TO, zone).astimezone(UTC)


async def add(db: AsyncSession, user: User, kind: str, key: str, title: str, body: str, path: str, *,
              mail: bool = False, delay: timedelta = timedelta(0), every: timedelta | None = None,
              urgent: bool = False, now: datetime | None = None) -> bool:
    """To be told to `user`; the caller commits. The same `key` not sent yet: its words replaced. Sent already: nothing,
    unless longer ago than `every`. Whether a new row was made."""
    assert kind in KINDS, kind
    if not wants(user, kind):
        return False
    now = now or datetime.now(UTC)
    last = await db.scalar(select(Notification).where(Notification.user_id == user.id, Notification.key == key)
                           .order_by(Notification.id.desc()).limit(1))
    title, body = title[:120], body[:400]
    if last is not None and last.sent_at is None:
        last.title, last.body, last.path = title, body, path
        return False
    if last is not None and last.sent_at is not None and (every is None or now - _utc(last.sent_at) < every):
        return False
    due = now + delay
    db.add(Notification(user_id=user.id, kind=kind, key=key, title=title, body=body, path=path, mail=mail,
                        not_before=due if urgent else _awake(user, due), created_at=now))
    await db.flush()
    return True


def _utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


# ── Événements ──────────────────────────────────────────────────────────────

def _event_path(event: Event) -> str:
    return f"{EVENTS_PATH}/{event.id}"


def _soon(event: Event, now: datetime) -> bool:
    return event.starts_on <= now.date() + timedelta(days=1)


def _over(event: Event, now: datetime) -> bool:
    return event.last_day < now.date() - timedelta(days=1)  # whatever the zone


def _said(event: Event) -> str:
    return ev.when_label(event) + (f", {event.place}" if event.place else "")


async def event_invited(db: AsyncSession, event: Event, inviter: User, invited: User, now: datetime) -> None:
    if event.cancelled_at is None and not _over(event, now):
        await add(db, invited, EVENTS, f"invitation:{event.id}", event.title,
                  f"{ev.person(inviter)} t’invite : {_said(event)}. Tu viens ?", _event_path(event), mail=True,
                  urgent=_soon(event, now), now=now)


async def event_answered(db: AsyncSession, event: Event, who: User, answer: str | None, now: datetime) -> None:
    """To the organisers; each answer of a person once."""
    if answer not in ev.ANSWERS or _over(event, now):
        return
    said = {"oui": "vient", "peutetre": "viendra peut-être", "non": "ne vient pas"}[answer]
    for member, user in await ev.members(db, event.id):
        if member.role == ev.ORGANISER and user.id != who.id:
            await add(db, user, EVENTS, f"reponse:{event.id}:{who.id}:{answer}", event.title,
                      f"{ev.person(who)} {said}.", _event_path(event), now=now)


async def event_left(db: AsyncSession, event_id: int, user_id: int) -> None:
    """Off the list: nothing more about it to this person (its page is no longer theirs), and an invitation made again
    is told again."""
    await db.execute(delete(Notification).where(
        Notification.user_id == user_id, Notification.path == f"{EVENTS_PATH}/{event_id}",
        Notification.sent_at.is_(None) | Notification.key.in_((f"invitation:{event_id}", f"relance:{event_id}"))))


async def event_erased(db: AsyncSession, event_id: int) -> None:
    """Deleted: what was still to be told would open a page that is gone."""
    await db.execute(delete(Notification).where(Notification.path == f"{EVENTS_PATH}/{event_id}",
                                                Notification.sent_at.is_(None)))


async def _tell_members(db: AsyncSession, event: Event, actor: User, key: str, title: str, body: str, path: str,
                        now: datetime, delay: timedelta) -> None:
    for member, user in await ev.members(db, event.id):
        if user.id != actor.id and member.answer != "non":
            await add(db, user, EVENTS, key, title, body, path, mail=True, delay=delay, every=timedelta(0),
                      urgent=_soon(event, now), now=now)


WHERE_WHEN = ("starts_on", "start_min", "ends_on", "place")  # what the people coming must know has changed


def where_when(event: Event) -> tuple:
    return tuple(getattr(event, name) for name in WHERE_WHEN)


async def event_changed(db: AsyncSession, event: Event, actor: User, before: tuple, now: datetime) -> None:
    if where_when(event) != before and event.cancelled_at is None and not _over(event, now):
        await _tell_members(db, event, actor, f"modif:{event.id}", f"{event.title} : ça change",
                            f"Nouveau rendez-vous : {_said(event)}.", _event_path(event), now, timedelta(minutes=5))


async def event_cancelled(db: AsyncSession, event: Event, actor: User, now: datetime, erased: bool = False) -> None:
    """Cancelled, or deleted (`erased`: called before its rows go; the tap opens the list)."""
    if erased:
        await event_erased(db, event.id)
    if not _over(event, now):
        await _tell_members(db, event, actor, f"annule:{event.id}", f"{event.title} : annulé",
                            f"{ev.when_label(event)} : l’événement est annulé.",
                            EVENTS_PATH if erased else _event_path(event), now, timedelta(minutes=2))


async def event_restored(db: AsyncSession, event: Event, actor: User, now: datetime) -> None:
    """A cancellation undone: those not told yet never are, the others are told it is on again."""
    waiting = set((await db.scalars(select(Notification.user_id).where(
        Notification.key == f"annule:{event.id}", Notification.sent_at.is_(None)))).all())
    await db.execute(delete(Notification).where(Notification.key == f"annule:{event.id}",
                                                Notification.sent_at.is_(None)))
    if _over(event, now):
        return
    for member, user in await ev.members(db, event.id):
        if user.id != actor.id and member.answer != "non" and user.id not in waiting:
            await add(db, user, EVENTS, f"retabli:{event.id}", f"{event.title} : rétabli",
                      f"Finalement, ça a lieu : {_said(event)}.", _event_path(event), mail=True, every=timedelta(0),
                      urgent=_soon(event, now), now=now)


async def event_eves(db: AsyncSession, now: datetime | None = None) -> int:
    """The evening before: everyone who said « Je viens », once (tasks/push, every ten minutes)."""
    now = now or datetime.now(UTC)
    rows = (await db.execute(
        select(Event, User).join(EventMember, EventMember.event_id == Event.id)
        .join(User, User.id == EventMember.user_id)
        .where(Event.cancelled_at.is_(None), EventMember.answer == "oui",
               Event.starts_on >= now.date(), Event.starts_on <= now.date() + timedelta(days=2)))).all()
    count = 0
    for event, user in rows:
        local = now.astimezone(athlete_zone(user))
        if event.starts_on != local.date() + timedelta(days=1) or not EVE_FROM <= local.time() < EVE_TO:
            continue
        at = f" à {ev.clock_time(event.start_min)}" if event.start_min is not None else ""
        count += await add(db, user, EVENTS, f"veille:{event.id}:{event.starts_on.isoformat()}", event.title,
                           f"C’est demain{at}{', ' + event.place if event.place else ''}.", _event_path(event), now=now)
    count += await _ask_again(db, now)
    await db.commit()
    return count


async def _ask_again(db: AsyncSession, now: datetime) -> int:
    """ASK_AGAIN_DAYS before, in the evening: whoever was invited at least a day ago and did not answer, once. The
    organiser has nobody to run after."""
    rows = (await db.execute(
        select(Event, User).join(EventMember, EventMember.event_id == Event.id)
        .join(User, User.id == EventMember.user_id)
        .where(Event.cancelled_at.is_(None), EventMember.answer.is_(None), EventMember.role != ev.ORGANISER,
               EventMember.created_at <= now - timedelta(days=1),
               Event.starts_on >= now.date() + timedelta(days=ASK_AGAIN_DAYS - 1),
               Event.starts_on <= now.date() + timedelta(days=ASK_AGAIN_DAYS + 1)))).all()
    count = 0
    for event, user in rows:
        local = now.astimezone(athlete_zone(user))
        if event.starts_on != local.date() + timedelta(days=ASK_AGAIN_DAYS) or not EVE_FROM <= local.time() < EVE_TO:
            continue
        count += await add(db, user, EVENTS, f"relance:{event.id}", event.title,
                           f"C’est dans {ASK_AGAIN_DAYS} jours : {_said(event)}. Tu viens ?", _event_path(event),
                           mail=True, now=now)
    return count


# ── the plan shared ─────────────────────────────────────────────────────────

# ── Le classement entre amis (services/friends) ────────────────────────────

FRIENDS_PATH = "/coaching/amis"
CHEER_EVERY = timedelta(hours=20)  # choix pratique: one encouragement a day from the same person


async def friend_invited(db: AsyncSession, inviter: User, invited: User, now: datetime) -> None:
    await add(db, invited, EVENTS, f"ami:{inviter.id}", "Classement entre amis",
              f"{ev.person(inviter)} t’invite à comparer vos semaines d’entraînement.", FRIENDS_PATH, mail=True,
              now=now)


async def friend_accepted(db: AsyncSession, who: User, inviter: User, now: datetime) -> None:
    await add(db, inviter, EVENTS, f"ami-ok:{who.id}", "Classement entre amis",
              f"{ev.person(who)} rejoint ton classement. Que le plus régulier gagne !", FRIENDS_PATH, now=now)


async def friend_cheered(db: AsyncSession, who: User, friend: User, now: datetime) -> bool:
    """« Encourager »: told once a day per person; whether it will be."""
    return await add(db, friend, EVENTS, f"bravo:{who.id}", f"{ev.person(who)} t’encourage 👏",
                     "Tiens ta semaine : le classement se joue jusqu’à dimanche.", FRIENDS_PATH, every=CHEER_EVERY,
                     now=now)


async def plan_followed(db: AsyncSession, athlete: User, follower: User, can_edit: bool, now: datetime) -> None:
    await add(db, athlete, PLAN, f"suivi:{follower.id}", "Ton plan est partagé",
              f"{ev.person(follower)} suit ton plan{' et peut le modifier' if can_edit else ''}.",
              "/coaching?refaire=1&outil=partage#partage", mail=True, every=timedelta(0), now=now)


async def plan_changed(db: AsyncSession, athlete: User, follower: User, now: datetime, day: date | None = None) -> None:
    """A session changed, added or commented, or the plan written again, by someone who follows it: told once the
    changes are over (ten minutes), twice a day at most."""
    await add(db, athlete, PLAN, f"plan:{follower.id}", "Ton plan a changé",
              f"{ev.person(follower)} a mis à jour ton plan.",
              f"/coaching?d={day.isoformat()}" if day else "/coaching", delay=timedelta(minutes=10), every=PLAN_EVERY,
              now=now)


# ── a link to reconnect ─────────────────────────────────────────────────────

LINK_ANCHORS = {"strava": "strava", "coros": "coros"}  # the official links: « official-<provider> »


async def link_lost(db: AsyncSession, user_id: int, provider: str, name: str, official: bool = False) -> None:
    """The service refused PaceForge for good: nothing comes in until the athlete signs in again. Never raises: the
    sync that met the refusal has its own way out."""
    try:
        user = await db.get(User, user_id)
        if user is None:
            return
        anchor = f"official-{provider}" if official else LINK_ANCHORS[provider]
        await add(db, user, LINKS, f"connexion:{provider}", f"{name} est à reconnecter",
                  "Tes données n’arrivent plus. Reconnecte-toi dans Réglages, ça prend une minute.",
                  f"/settings#{anchor}", mail=True, delay=timedelta(minutes=2), every=LINK_EVERY)
    except Exception:
        logger.exception("Notifications: the lost %s link of user %d is not told", provider, user_id)


async def link_back(db: AsyncSession, user_id: int, provider: str) -> None:
    """Reconnected before it was told: nothing to say any more."""
    await db.execute(delete(Notification).where(Notification.user_id == user_id, Notification.sent_at.is_(None),
                                                Notification.key == f"connexion:{provider}"))


# ── sending ─────────────────────────────────────────────────────────────────

async def send_due(db: AsyncSession, now: datetime | None = None) -> int:
    """The rows whose time has come, marked first (never twice, whatever fails after); how many were told."""
    now = now or datetime.now(UTC)
    rows = (await db.scalars(select(Notification).where(Notification.sent_at.is_(None), Notification.not_before <= now)
                             .order_by(Notification.id).limit(BATCH).with_for_update(skip_locked=True))).all()
    if not rows:
        return 0
    todo = []
    for row in rows:
        row.sent_at = now
        if now - _utc(row.not_before) <= STALE:
            todo.append((row.user_id, Said(row.kind, row.title, row.body, row.path, row.mail)))
    await db.commit()
    told = 0
    for user_id, said in todo:
        try:
            user = await db.get(User, user_id)
            told += user is not None and await _tell(db, user, said)
        except Exception:
            await db.rollback()
            logger.exception("Notifications: one of user %d failed", user_id)
    return told


@dataclass(frozen=True)
class Said:
    kind: str
    title: str
    body: str
    path: str
    mail: bool


async def _tell(db: AsyncSession, user: User, said: Said) -> bool:
    from app.services import email, push_ressenti

    if not wants(user, said.kind):
        return False
    to = user.email if said.mail and user.email_verified and wants(user, MAIL) else None
    user_id = user.id
    tokens = (await db.scalars(select(PushToken.token).where(PushToken.user_id == user_id))).all()
    if tokens:
        try:
            if await push_ressenti.deliver(db, list(tokens), said.title, said.body, said.path):
                return True
        except Exception:
            await db.rollback()
            if not to:
                raise
            logger.exception("Notifications: the push of user %d failed, told by mail", user_id)
    return to is not None and await asyncio.to_thread(
        email.send_notification_email, to, said.title, said.body, settings.BASE_URL.rstrip("/") + said.path,
        mail_off_url(user_id))


async def forget_old(db: AsyncSession, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    await db.execute(delete(Notification).where(Notification.sent_at < now - KEPT))
    await db.commit()
