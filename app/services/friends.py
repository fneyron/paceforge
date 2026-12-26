"""Le classement entre amis (docs/classement.md; owner, 2026-12-26: « Est ce qu’on peut faire un leaderboard avec les
amis ? »): the week's ranking between people who agreed to compare.

What it ranks: regularity — the share of the week's planned sessions a person held —, never kilometres, hours or
pace: a beginner who holds 3 sessions of 3 ties with an ultra-trail runner who holds 6 of 6, and a session added on
top earns nothing (no push towards more volume). Competition between peers raised attendance where support alone
did not (Zhang 2016, 790 students, 11 weeks: +90 % of classes attended; Patel 2019, 602 adults, 24 weeks: the
competition arm kept the largest gain in steps).

What counts as held: a session the person themselves said was done — its ressenti given (« C’était comment ? ») or
« Fait » ticked by hand. Never the reading of a watch or of a connected service alone: several of them forbid
showing a person’s data, or anything computed from it, to someone else (docs/classement.md › « Ce qui compte »), so
the ranking shows only what the athlete typed in PaceForge. One rule for everyone, whatever they wear.

What friends see of each other: a first name and the initial of the last name, how many sessions the week holds, how
many are held, and the run of weeks held. Nothing from Santé, no activity, no distance, no duration, no session name.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import features
from app.models.coaching import CoachingLink, CoachingSession
from app.models.event import EventMember
from app.models.friend import Friend, FriendLink
from app.models.user import User
from app.services import events as ev

MAX_FRIENDS = 50  # choix pratique: a ranking read at a glance, and one query for its rows
HELD_SHARE = 0.75  # (H) a week counts in the run from three sessions held of four (no study gives a threshold)
RUN_WEEKS = 26  # how far back the run of weeks is read
DONE, CANCELLED = "done", "cancelled"  # services/coaching


class Invalid(ValueError):
    """An action refused, with the sentence that says why."""


# ── the link ────────────────────────────────────────────────────────────────

def token_hash(token: str) -> str:
    return hashlib.sha256(("friend|" + token).encode()).hexdigest()


async def link_of(db: AsyncSession, user: User, now: datetime, renew: bool = False) -> str:
    """The person's own invitation token, made the first time it is asked for; `renew`: a new one, the old link
    stops working."""
    row = await db.scalar(select(FriendLink).where(FriendLink.user_id == user.id))
    if row is not None and not renew:
        return row.token
    token = secrets.token_urlsafe(18)
    if row is None:
        db.add(FriendLink(user_id=user.id, token=token, token_hash=token_hash(token), created_at=now))
    else:
        row.token, row.token_hash, row.created_at = token, token_hash(token), now
    await db.flush()
    return token


async def by_token(db: AsyncSession, token: str) -> User | None:
    """Whose link this is; None for anything that is not one."""
    if not token or len(token) > 64 or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        return None
    return await db.scalar(select(User).join(FriendLink, FriendLink.user_id == User.id)
                           .where(FriendLink.token_hash == token_hash(token)))


# ── the pairs ───────────────────────────────────────────────────────────────

def _pair(a: int, b: int):
    return or_(and_(Friend.user_id == a, Friend.friend_id == b), and_(Friend.user_id == b, Friend.friend_id == a))


async def pair(db: AsyncSession, a: int, b: int) -> Friend | None:
    return await db.scalar(select(Friend).where(_pair(a, b)))


async def friends_of(db: AsyncSession, user_id: int) -> list[User]:
    """The people this person compares with (both agreed) who still have Coaching."""
    ids = select(Friend.friend_id).where(Friend.user_id == user_id, Friend.accepted_at.is_not(None)).union(
        select(Friend.user_id).where(Friend.friend_id == user_id, Friend.accepted_at.is_not(None)))
    rows = (await db.scalars(select(User).where(User.id.in_(ids)).order_by(User.firstname, User.id))).all()
    return [u for u in rows if features.coaching_for(u)]


async def count(db: AsyncSession, user_id: int) -> int:
    return int(await db.scalar(select(func.count()).select_from(Friend).where(
        or_(Friend.user_id == user_id, Friend.friend_id == user_id))) or 0)


async def asked(db: AsyncSession, user_id: int) -> list[tuple[Friend, User]]:
    """The invitations this person has not answered yet, the oldest first."""
    rows = (await db.execute(select(Friend, User).join(User, User.id == Friend.user_id)
                             .where(Friend.friend_id == user_id, Friend.accepted_at.is_(None))
                             .order_by(Friend.created_at, Friend.id))).all()
    return [(f, u) for f, u in rows]


async def waiting(db: AsyncSession, user_id: int) -> list[tuple[Friend, User]]:
    """The people this person invited who have not answered yet."""
    rows = (await db.execute(select(Friend, User).join(User, User.id == Friend.friend_id)
                             .where(Friend.user_id == user_id, Friend.accepted_at.is_(None))
                             .order_by(Friend.created_at, Friend.id))).all()
    return [(f, u) for f, u in rows]


async def pending(db: AsyncSession, user_id: int) -> int:
    return int(await db.scalar(select(func.count()).select_from(Friend).where(
        Friend.friend_id == user_id, Friend.accepted_at.is_(None))) or 0)


async def known_people(db: AsyncSession, user: User) -> list[User]:
    """Whom « Inviter » offers: the people linked to this person by Coaching (either way) and the people they shared
    an event with, with whom no pair exists yet (asked or made)."""
    linked = select(CoachingLink.coach_id).where(CoachingLink.athlete_id == user.id).union(
        select(CoachingLink.athlete_id).where(CoachingLink.coach_id == user.id))
    mine = select(EventMember.event_id).where(EventMember.user_id == user.id)
    met = select(EventMember.user_id).where(EventMember.event_id.in_(mine))
    already = select(Friend.friend_id).where(Friend.user_id == user.id).union(
        select(Friend.user_id).where(Friend.friend_id == user.id))
    rows = (await db.scalars(select(User).where(or_(User.id.in_(linked), User.id.in_(met)), User.id != user.id,
                                                User.id.not_in(already))
                             .order_by(User.firstname, User.id).limit(100))).all()
    return [u for u in rows if features.coaching_for(u)]


async def invite(db: AsyncSession, inviter: User, user_ids: list[int], now: datetime) -> list[User]:
    """The person asks people they know in PaceForge: each has to accept. All of them, or none when one is not known."""
    people = {u.id: u for u in await known_people(db, inviter)}
    chosen = list(dict.fromkeys(user_ids))
    if not chosen:
        raise Invalid("Choisis au moins une personne.")
    if any(i not in people for i in chosen):
        raise Invalid("Tu ne peux inviter ici que des personnes que tu connais dans PaceForge.")
    if await count(db, inviter.id) + len(chosen) > MAX_FRIENDS:
        raise Invalid(f"Le classement compte {MAX_FRIENDS} personnes au plus.")
    for user_id in chosen:
        db.add(Friend(user_id=inviter.id, friend_id=user_id, created_at=now))
    await db.flush()
    return [people[i] for i in chosen]


async def join(db: AsyncSession, owner: User, user: User, now: datetime) -> Friend:
    """Through `owner`'s link, accepted by `user`: the pair is made at once (the owner agreed by sending the link)."""
    if owner.id == user.id:
        raise Invalid("C’est ton propre lien : envoie-le à un ami.")
    row = await pair(db, owner.id, user.id)
    if row is not None:
        if row.accepted_at is None:
            row.accepted_at = now
            await db.flush()
        return row
    for who in (owner, user):
        if await count(db, who.id) >= MAX_FRIENDS:
            raise Invalid(f"Le classement compte {MAX_FRIENDS} personnes au plus.")
    row = Friend(user_id=owner.id, friend_id=user.id, created_at=now, accepted_at=now)
    db.add(row)
    await db.flush()
    return row


async def accept(db: AsyncSession, user: User, friend_row_id: int, now: datetime) -> User:
    """The person asked says yes; returns who asked."""
    row = await db.get(Friend, friend_row_id)
    if row is None or row.friend_id != user.id:
        raise Invalid("Cette invitation n’existe plus.")
    if row.accepted_at is None:
        row.accepted_at = now
        await db.flush()
    other = await db.get(User, row.user_id)
    if other is None:
        raise Invalid("Cette invitation n’existe plus.")
    return other


async def remove(db: AsyncSession, user: User, other_id: int) -> bool:
    """« Non merci », « Retirer » or an invitation taken back: the pair goes, for both. Whether there was one."""
    row = await pair(db, user.id, other_id)
    if row is None:
        return False
    await db.delete(row)
    await db.flush()
    return True


async def leave(db: AsyncSession, user_id: int) -> None:
    """« Quitter le classement »: every pair and the link go."""
    await db.execute(delete(Friend).where(or_(Friend.user_id == user_id, Friend.friend_id == user_id)))
    await db.execute(delete(FriendLink).where(FriendLink.user_id == user_id))
    await db.flush()


# ── the ranking ─────────────────────────────────────────────────────────────

def said_done(row: CoachingSession) -> bool:
    """A session its athlete said was done: « Fait » ticked by hand, or its ressenti given. A run matched to it by a
    watch or a connected service is not enough (see the module's note)."""
    return row.status == DONE and (bool(row.manual) or row.ressenti is not None)


@dataclass
class Line:
    user_id: int
    name: str
    initials: str
    me: bool
    planned: int = 0
    held: int = 0
    dots: list[str] = field(default_factory=list)  # one per session of the week, in day order: held | missed | ahead
    run: int = 0  # weeks held in a row, this one counted once it is
    rank: int | None = None  # None: no session this week (a pause, no plan): shown under the ranking, not ranked
    to_say: int = 0  # the person's own sessions done but not said yet (shown to themselves only)

    @property
    def share(self) -> float:
        return self.held / self.planned if self.planned else 0.0

    @property
    def complete(self) -> bool:
        return self.planned > 0 and self.held >= self.planned


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _held_week(planned: int, held: int) -> bool:
    return planned > 0 and held / planned >= HELD_SHARE


def line_of(user: User, rows: list[CoachingSession], today: date, me: bool) -> Line:
    """One person's line from their plan's rows (any order, any span): this week's dots and the run of weeks."""
    monday = monday_of(today)
    weeks: dict[date, list[int]] = {}
    line = Line(user.id, ev.person(user), ev.initials(user), me)
    for row in sorted(rows, key=lambda r: (r.day, r.id or 0)):
        if row.status == CANCELLED:
            continue
        week = monday_of(row.day)
        tally = weeks.setdefault(week, [0, 0])
        tally[0] += 1
        held = said_done(row)
        tally[1] += held
        if week == monday:
            line.dots.append("held" if held else "missed" if row.day < today else "ahead")
            if me and not held and row.status == DONE:
                line.to_say += 1
    line.planned, line.held = weeks.get(monday, [0, 0])
    # the run: this week once held, then each week before it; a week without any session (a pause, holidays) neither
    # counts nor breaks it
    run = 1 if _held_week(line.planned, line.held) else 0
    week = monday - timedelta(days=7)
    for _ in range(RUN_WEEKS):
        past = weeks.get(week)
        if past is not None and past[0]:
            if not _held_week(past[0], past[1]):
                break
            run += 1
        week -= timedelta(days=7)
    line.run = run
    return line


def rank(lines: list[Line]) -> list[Line]:
    """The ranking: the share of the week held, then the run of weeks; equals share a place (1, 1, 3). People without
    a session this week come after, unranked, by name."""
    ranked = sorted((ln for ln in lines if ln.planned), key=lambda ln: (-ln.share, -ln.run, ln.name.lower(), ln.user_id))
    place, last = 0, None
    for i, ln in enumerate(ranked, start=1):
        key = (round(ln.share, 6), ln.run)
        if key != last:
            place, last = i, key
        ln.rank = place
    rest = sorted((ln for ln in lines if not ln.planned), key=lambda ln: (ln.name.lower(), ln.user_id))
    return ranked + rest


async def board(db: AsyncSession, user: User, today: date) -> list[Line]:
    """The week's ranking as `user` sees it: themselves and their friends."""
    people = [user, *await friends_of(db, user.id)]
    first = monday_of(today) - timedelta(days=7 * RUN_WEEKS)
    last = monday_of(today) + timedelta(days=6)
    rows = (await db.scalars(select(CoachingSession).where(
        CoachingSession.user_id.in_([p.id for p in people]), CoachingSession.day >= first,
        CoachingSession.day <= last))).all()
    by_user: dict[int, list[CoachingSession]] = {}
    for row in rows:
        by_user.setdefault(row.user_id, []).append(row)
    return rank([line_of(p, by_user.get(p.id, []), today, p.id == user.id) for p in people])


def place_label(place: int) -> str:
    return "1er" if place == 1 else f"{place}e"


async def summary(db: AsyncSession, user: User, today: date) -> dict | None:
    """Coaching's one line: the person's place this week among their friends, and the invitations waiting. None
    when there is neither a friend nor an invitation (nothing is shown)."""
    if not await count(db, user.id):
        return None
    waiting_n = await pending(db, user.id)
    lines = await board(db, user, today)
    if len(lines) < 2:
        return {"pending": waiting_n, "place": None, "of": 0} if waiting_n else None
    mine = next(ln for ln in lines if ln.me)
    ranked = sum(1 for ln in lines if ln.rank is not None)
    return {"pending": waiting_n, "place": mine.rank, "of": ranked, "label": place_label(mine.rank) if mine.rank else None,
            "held": mine.held, "planned": mine.planned, "friends": len(lines) - 1}


def week_label(today: date) -> str:
    """« Semaine du 21 au 27 décembre »."""
    from app.services.viz import MOIS_L

    a = monday_of(today)
    b = a + timedelta(days=6)
    first = f"{a.day}" if a.month == b.month else f"{a.day} {MOIS_L[a.month - 1]}"
    return f"Semaine du {first} au {b.day} {MOIS_L[b.month - 1]}"


def share_text(user: User) -> str:
    return "Rejoins-moi sur PaceForge : on compare nos semaines d’entraînement. Qui tient le mieux son plan ?"


async def export(db: AsyncSession, user_id: int) -> list[dict]:
    """The person's pairs for « Mes données »: the other's first name and initial, who asked, since when."""
    rows = (await db.execute(select(Friend).where(or_(Friend.user_id == user_id, Friend.friend_id == user_id))
                             .order_by(Friend.created_at, Friend.id))).scalars().all()
    out = []
    for row in rows:
        other = await db.get(User, row.friend_id if row.user_id == user_id else row.user_id)
        out.append({"avec": ev.person(other), "invite_par_moi": row.user_id == user_id,
                    "depuis": row.accepted_at.isoformat() if row.accepted_at else None,
                    "en_attente": row.accepted_at is None})
    return out
