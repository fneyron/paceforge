"""Événements (docs/evenements.md): a group run, a training camp or a race done together.

Anyone signed in makes one and is its first organiser. People come in two ways: the invitation link (shared by the
organisers anywhere: a message, a club's group) or a tap on « Inviter » next to a person they already know in
PaceForge (someone who follows their plan or whose plan they follow, or who shared an event with them). Each member
answers « Je viens », « Peut-être » or « Je ne viens pas »; an organiser edits, invites, names other organisers,
takes someone off the list, cancels or deletes. The events a person comes to show on their Coaching calendar.

What members see of each other: a first name and the initial of a last name, and their answers. Nothing from Santé,
no activity, no plan.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.coaching import CoachingLink
from app.models.event import Event, EventMember
from app.models.route import Route
from app.models.user import User
from app.services.viz import JOURS_L, MOIS_L, NNBSP

KINDS = {"sortie": "Sortie de groupe", "stage": "Stage", "course": "Course"}
ANSWERS = {"oui": "Je viens", "peutetre": "Peut-être", "non": "Je ne viens pas"}
ORGANISER, PARTICIPANT = "organisateur", "participant"
MAX_STAY_DAYS = 30  # a stage lasts at most this many days
MAX_AHEAD_DAYS = 2 * 366
MAX_MEMBERS = 500
PAST_SHOWN = 20


class Invalid(ValueError):
    """A value refused, with the sentence that says why (shown under the form)."""


# ── labels ──────────────────────────────────────────────────────────────────

def clock_time(minutes: int) -> str:
    return f"{minutes // 60}{NNBSP}h{NNBSP}{minutes % 60:02d}"


def day_long(day: date) -> str:
    return f"{JOURS_L[day.weekday()]} {day.day} {MOIS_L[day.month - 1]}"


def when_label(event: Event, today: date | None = None) -> str:
    """« samedi 27 décembre · 9 h 00 », « du lundi 6 au samedi 11 avril », the year when it is not this one."""
    year = "" if today is None or event.starts_on.year == today.year else f" {event.starts_on.year}"
    if event.ends_on and event.ends_on > event.starts_on:
        a, b = event.starts_on, event.ends_on
        first = f"{JOURS_L[a.weekday()]} {a.day}" + ("" if a.month == b.month else f" {MOIS_L[a.month - 1]}")
        out = f"du {first} au {day_long(b)}{year}"
    else:
        out = day_long(event.starts_on) + year
    if event.start_min is not None:
        out += f" · {clock_time(event.start_min)}"
    return out


def person(user: User | None) -> str:
    """« Florent N. »: the first name and the initial of the last name, never more."""
    if user is None:
        return "Un ancien membre"
    first = (user.firstname or "").strip()
    last = (user.lastname or "").strip()
    if not first:
        return "Sans prénom"
    return f"{first} {last[0].upper()}." if last else first


def initials(user: User) -> str:
    """The two letters of a person's round picture."""
    return ((user.firstname or "").strip()[:1] + (user.lastname or "").strip()[:1]).upper() or "?"


def share_text(event: Event) -> str:
    """The message that goes with the link when it is shared: what, when, where."""
    return f"{event.title}, {when_label(event)}" + (f", {event.place}" if event.place else "") + ". Tu viens ?"


def facts(event: Event, route: Route | None = None) -> list[dict]:
    """The lines under the title: distance, climb, pace, the race plan's name."""
    out = []
    km = event.distance_km if event.distance_km is not None else (route.total_distance_km if route else None)
    climb = event.climb_m if event.climb_m is not None else (round(route.total_elevation_gain) if route else None)
    if km:
        out.append({"label": "Distance", "value": f"{km:.1f}".rstrip("0").rstrip(".").replace(".", ",") + f"{NNBSP}km"})
    if climb:
        out.append({"label": "Dénivelé", "value": f"{climb}{NNBSP}m D+"})
    if event.pace:
        out.append({"label": "Allure", "value": event.pace})
    if event.capacity:
        out.append({"label": "Places", "value": str(event.capacity)})
    return out


# ── the form ────────────────────────────────────────────────────────────────

FIELDS = ("kind", "title", "starts_on", "start_time", "ends_on", "place", "details", "distance_km", "climb_m", "pace",
          "capacity", "route_id")


def _text(form, key: str, limit: int, label: str, required: bool = False) -> str:
    value = re.sub(r"\s+", " ", str(form.get(key) or "")).strip() if key != "details" else \
        str(form.get(key) or "").replace("\r\n", "\n").strip()
    if required and len(value) < 2:
        raise Invalid(f"{label} : au moins deux caractères.")
    if len(value) > limit:
        raise Invalid(f"{label} : {limit} caractères au plus.")
    return value


def _number(form, key: str, low: float, high: float, label: str, integer: bool = False) -> float | int | None:
    raw = str(form.get(key) or "").strip().replace(",", ".").replace(" ", "")
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        raise Invalid(f"{label} : un nombre.") from None
    if value != value or not low <= value <= high:  # NaN, out of range
        raise Invalid(f"{label} : entre {low:g} et {high:g}.")
    return int(round(value)) if integer else round(value, 1)


def _day(raw, label: str) -> date | None:
    raw = str(raw or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise Invalid(f"{label} : une date.") from None


def _time(raw) -> int | None:
    raw = str(raw or "").strip().lower().replace("h", ":").replace(" ", "")
    if not raw:
        return None
    m = re.fullmatch(r"(\d{1,2}):?(\d{2})?", raw)
    if not m or int(m[1]) > 23 or int(m[2] or 0) > 59:
        raise Invalid("Heure : par exemple 9:00.")
    return int(m[1]) * 60 + int(m[2] or 0)


def parse(form, today: date, routes: dict[int, Route] | None = None, editing: Event | None = None) -> dict:
    """The event's values from its form, every one bounded; Invalid with the reason otherwise. A new event cannot
    start in the past; an event edited keeps its day whatever it is."""
    kind = str(form.get("kind") or "sortie")
    if kind not in KINDS:
        raise Invalid("Choisis le type d’événement.")
    title = _text(form, "title", 80, "Le nom", required=True)
    starts_on = _day(form.get("starts_on"), "Le jour")
    if starts_on is None:
        raise Invalid("Le jour : une date.")
    if starts_on > today + timedelta(days=MAX_AHEAD_DAYS):
        raise Invalid("Le jour : dans les deux ans qui viennent.")
    if starts_on < today and (editing is None or editing.starts_on != starts_on):
        raise Invalid("Le jour : aujourd’hui ou plus tard.")
    ends_on = _day(form.get("ends_on"), "La fin") if kind == "stage" else None
    if ends_on is not None:
        if ends_on < starts_on:
            raise Invalid("La fin : le jour du début ou après.")
        if (ends_on - starts_on).days >= MAX_STAY_DAYS:
            raise Invalid(f"Un stage dure {MAX_STAY_DAYS} jours au plus.")
        if ends_on == starts_on:
            ends_on = None
    route_id = None
    raw_route = str(form.get("route_id") or "").strip()
    if raw_route:
        if not raw_route.isdigit() or int(raw_route) not in (routes or {}):
            raise Invalid("Choisis une de tes courses.")
        route_id = int(raw_route)
    return {
        "kind": kind, "title": title, "starts_on": starts_on, "start_min": _time(form.get("start_time")),
        "ends_on": ends_on, "place": _text(form, "place", 160, "Le lieu"),
        "details": _text(form, "details", 1000, "Les infos"),
        "distance_km": _number(form, "distance_km", 0.1, 500, "La distance"),
        "climb_m": _number(form, "climb_m", 0, 20000, "Le dénivelé", integer=True),
        "pace": _text(form, "pace", 60, "L’allure"),
        "capacity": _number(form, "capacity", 2, MAX_MEMBERS, "Le nombre de places", integer=True),
        "route_id": route_id,
    }


def form_values(event: Event | None = None, form=None) -> dict:
    """What the form shows: the typed values back after an error, the event's when editing, else the defaults."""
    if form is not None:
        return {k: str(form.get(k) or "") for k in FIELDS}
    if event is None:
        return {k: "" for k in FIELDS} | {"kind": "sortie"}

    def num(v):
        return "" if v is None else (f"{v:g}".replace(".", ",") if isinstance(v, float) else str(v))
    return {"kind": event.kind, "title": event.title, "starts_on": event.starts_on.isoformat(),
            "start_time": "" if event.start_min is None else f"{event.start_min // 60:02d}:{event.start_min % 60:02d}",
            "ends_on": event.ends_on.isoformat() if event.ends_on else "", "place": event.place,
            "details": event.details, "distance_km": num(event.distance_km), "climb_m": num(event.climb_m),
            "pace": event.pace, "capacity": num(event.capacity), "route_id": num(event.route_id)}


async def routes_of(db: AsyncSession, user_id: int) -> dict[int, Route]:
    rows = (await db.scalars(select(Route).where(Route.user_id == user_id).order_by(Route.id.desc()).limit(100))).all()
    return {r.id: r for r in rows}


# ── the link ────────────────────────────────────────────────────────────────

def token_hash(token: str) -> str:
    return hashlib.sha256(("event|" + token).encode()).hexdigest()


def new_token(event: Event) -> str:
    """A new invitation link: the old one stops working."""
    token = secrets.token_urlsafe(18)
    event.invite_token, event.invite_token_hash = token, token_hash(token)
    return token


async def by_token(db: AsyncSession, token: str) -> Event | None:
    if not token or len(token) > 64 or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        return None
    digest = token_hash(token)
    event = await db.scalar(select(Event).where(Event.invite_token_hash == digest))
    if event is None or not secrets.compare_digest(event.invite_token_hash or "", digest):
        return None
    return event


# ── members ─────────────────────────────────────────────────────────────────

async def member_of(db: AsyncSession, event_id: int, user_id: int) -> EventMember | None:
    return await db.scalar(select(EventMember).where(EventMember.event_id == event_id,
                                                     EventMember.user_id == user_id))


async def members(db: AsyncSession, event_id: int) -> list[tuple[EventMember, User]]:
    rows = (await db.execute(select(EventMember, User).join(User, User.id == EventMember.user_id)
                             .where(EventMember.event_id == event_id)
                             .order_by(EventMember.created_at, EventMember.id))).all()
    return [(m, u) for m, u in rows]


async def coming(db: AsyncSession, event_id: int) -> int:
    return int(await db.scalar(select(func.count()).select_from(EventMember).where(
        EventMember.event_id == event_id, EventMember.answer == "oui")) or 0)


async def create(db: AsyncSession, user: User, values: dict, now: datetime) -> Event:
    event = Event(**values, created_by=user.id, created_at=now, updated_at=now)
    new_token(event)
    db.add(event)
    await db.flush()
    db.add(EventMember(event_id=event.id, user_id=user.id, role=ORGANISER, answer="oui", created_at=now,
                       answered_at=now))
    await db.flush()
    return event


def update(event: Event, values: dict, now: datetime) -> None:
    for key, value in values.items():
        setattr(event, key, value)
    event.updated_at = now


async def join(db: AsyncSession, event: Event, user: User, now: datetime) -> EventMember:
    """Through the link: the person joins the list, not answered yet (they answer on the page that follows)."""
    member = await member_of(db, event.id, user.id)
    if member is not None:
        return member
    count = int(await db.scalar(select(func.count()).select_from(EventMember)
                                .where(EventMember.event_id == event.id)) or 0)
    if count >= MAX_MEMBERS:
        raise Invalid("Cet événement a atteint le nombre de personnes possible.")
    member = EventMember(event_id=event.id, user_id=user.id, role=PARTICIPANT, created_at=now)
    db.add(member)
    await db.flush()
    return member


async def answer(db: AsyncSession, event: Event, member: EventMember, value: str, now: datetime) -> None:
    if value not in ANSWERS:
        raise Invalid("Réponse inconnue.")
    if event.cancelled_at is not None:
        raise Invalid("Cet événement est annulé.")
    if value == "oui" and member.answer != "oui" and event.capacity and await coming(db, event.id) >= event.capacity:
        raise Invalid("Complet : toutes les places sont prises.")
    member.answer, member.answered_at = value, now
    await db.flush()


async def known_people(db: AsyncSession, user: User, event: Event) -> list[User]:
    """Whom « Inviter » offers: the people linked to this person by Coaching (either way) and the people they shared
    an event with, who are not on this event's list yet."""
    linked = select(CoachingLink.coach_id).where(CoachingLink.athlete_id == user.id).union(
        select(CoachingLink.athlete_id).where(CoachingLink.coach_id == user.id))
    mine = select(EventMember.event_id).where(EventMember.user_id == user.id)
    met = select(EventMember.user_id).where(EventMember.event_id.in_(mine))
    already = select(EventMember.user_id).where(EventMember.event_id == event.id)
    rows = (await db.scalars(select(User).where(or_(User.id.in_(linked), User.id.in_(met)), User.id != user.id,
                                                User.id.not_in(already))
                             .order_by(User.firstname, User.id).limit(100))).all()
    return list(rows)


async def invite(db: AsyncSession, event: Event, inviter: User, user_ids: list[int], now: datetime) -> list[User]:
    """An organiser adds people they know: on the list, not answered yet (« Invitations » on their page). All of them,
    or none when one is not known."""
    people = {u.id: u for u in await known_people(db, inviter, event)}
    chosen = list(dict.fromkeys(user_ids))
    if not chosen:
        raise Invalid("Choisis au moins une personne.")
    if any(i not in people for i in chosen):
        raise Invalid("Tu ne peux inviter ici que des personnes que tu connais dans PaceForge.")
    if len(await members(db, event.id)) + len(chosen) > MAX_MEMBERS:
        raise Invalid("Cet événement a atteint le nombre de personnes possible.")
    for user_id in chosen:
        db.add(EventMember(event_id=event.id, user_id=user_id, role=PARTICIPANT, invited_by=inviter.id,
                           created_at=now))
    await db.flush()
    return [people[i] for i in chosen]


async def organisers(db: AsyncSession, event_id: int) -> int:
    return int(await db.scalar(select(func.count()).select_from(EventMember).where(
        EventMember.event_id == event_id, EventMember.role == ORGANISER)) or 0)


async def set_role(db: AsyncSession, event: Event, member: EventMember, role: str) -> None:
    if role not in (ORGANISER, PARTICIPANT):
        raise Invalid("Rôle inconnu.")
    if role == PARTICIPANT and member.role == ORGANISER and await organisers(db, event.id) <= 1:
        raise Invalid("Il faut au moins un organisateur.")
    member.role = role
    await db.flush()


async def remove(db: AsyncSession, event: Event, member: EventMember) -> bool:
    """Takes a person off the list (an organiser's « Retirer », or « Quitter » for oneself). The last organiser
    leaves only by deleting the event, or after naming another. Returns whether the event is gone (nobody left)."""
    if member.role == ORGANISER and await organisers(db, event.id) <= 1:
        others = int(await db.scalar(select(func.count()).select_from(EventMember).where(
            EventMember.event_id == event.id, EventMember.id != member.id)) or 0)
        if others:
            raise Invalid("Tu es le seul organisateur : nomme quelqu’un d’autre avant de partir, ou supprime "
                          "l’événement.")
        await db.delete(event)
        await db.flush()
        return True
    await db.delete(member)
    await db.flush()
    return False


async def leave_all(db: AsyncSession, user_id: int) -> None:
    """Before an account is deleted (Réglages): the events where nobody else is left go with it; where it was the
    only organiser, the earliest member left becomes one. Its own rows in event_members go by cascade."""
    rows = (await db.execute(select(EventMember).where(EventMember.user_id == user_id))).scalars().all()
    for mine in rows:
        others = (await db.execute(select(EventMember).where(EventMember.event_id == mine.event_id,
                                                             EventMember.user_id != user_id)
                                   .order_by(EventMember.created_at, EventMember.id))).scalars().all()
        if not others:
            await db.execute(delete(Event).where(Event.id == mine.event_id))
        elif not any(m.role == ORGANISER for m in others):
            others[0].role = ORGANISER
    await db.flush()


async def erase(db: AsyncSession, event: Event) -> None:
    await db.execute(delete(EventMember).where(EventMember.event_id == event.id))
    await db.delete(event)
    await db.flush()


# ── the lists ───────────────────────────────────────────────────────────────

@dataclass
class Line:
    event: Event
    member: EventMember
    when: str
    coming: int


async def lists(db: AsyncSession, user: User, today: date) -> dict:
    """The person's page: invitations not answered, the events ahead, the last ones behind."""
    rows = (await db.execute(select(Event, EventMember).join(EventMember, EventMember.event_id == Event.id)
                             .where(EventMember.user_id == user.id)
                             .order_by(Event.starts_on, Event.start_min, Event.id))).all()
    ids = [e.id for e, _ in rows]
    counts = dict((await db.execute(select(EventMember.event_id, func.count()).where(
        EventMember.event_id.in_(ids), EventMember.answer == "oui").group_by(EventMember.event_id))).all()) \
        if ids else {}
    out: dict[str, list[Line]] = {"invitations": [], "ahead": [], "past": []}
    for event, member in rows:
        line = Line(event, member, when_label(event, today), int(counts.get(event.id, 0)))
        if event.last_day < today:
            out["past"].append(line)
        elif member.answer is None and member.role != ORGANISER and event.cancelled_at is None:
            out["invitations"].append(line)
        else:
            out["ahead"].append(line)
    out["past"] = list(reversed(out["past"]))[:PAST_SHOWN]
    return out


async def pending(db: AsyncSession, user_id: int, today: date) -> int:
    """The invitations not answered yet, for the badge on Coaching."""
    return int(await db.scalar(select(func.count()).select_from(EventMember)
                               .join(Event, Event.id == EventMember.event_id)
                               .where(EventMember.user_id == user_id, EventMember.answer.is_(None),
                                      EventMember.role != ORGANISER, Event.cancelled_at.is_(None),
                                      func.coalesce(Event.ends_on, Event.starts_on) >= today)) or 0)


async def next_ones(db: AsyncSession, user_id: int, today: date, limit: int = 3) -> list[Line]:
    """The next events the person comes to (or may), for the Coaching page."""
    rows = (await db.execute(select(Event, EventMember).join(EventMember, EventMember.event_id == Event.id)
                             .where(EventMember.user_id == user_id, EventMember.answer.in_(("oui", "peutetre")),
                                    Event.cancelled_at.is_(None),
                                    func.coalesce(Event.ends_on, Event.starts_on) >= today)
                             .order_by(Event.starts_on, Event.start_min, Event.id).limit(limit))).all()
    return [Line(e, m, when_label(e, today), 0) for e, m in rows]


async def for_calendar(db: AsyncSession, user_id: int, first: date, last: date) -> dict[str, list[dict]]:
    """{day ISO: [{"id", "title", "kind", "time", "maybe"}]}: the events the person comes to (« Je viens », and
    « Peut-être » drawn lighter) between two days, a stage on each of its days. Cancelled ones are left out."""
    rows = (await db.execute(select(Event, EventMember.answer).join(EventMember, EventMember.event_id == Event.id)
                             .where(EventMember.user_id == user_id, EventMember.answer.in_(("oui", "peutetre")),
                                    Event.cancelled_at.is_(None), Event.starts_on <= last,
                                    func.coalesce(Event.ends_on, Event.starts_on) >= first)
                             .order_by(Event.starts_on, Event.start_min, Event.id))).all()
    out: dict[str, list[dict]] = {}
    for event, ans in rows:
        day = max(event.starts_on, first)
        while day <= min(event.last_day, last):
            out.setdefault(day.isoformat(), []).append({
                "id": event.id, "title": event.title, "kind": event.kind, "kind_label": KINDS[event.kind],
                "time": clock_time(event.start_min) if event.start_min is not None and day == event.starts_on else None,
                "place": event.place, "maybe": ans == "peutetre"})
            day += timedelta(days=1)
    return out


async def export(db: AsyncSession, user_id: int) -> list[dict]:
    """The person's events for « Mes données »: each one's own fields and their own answer and role (never the
    other members)."""
    rows = (await db.execute(select(Event, EventMember).join(EventMember, EventMember.event_id == Event.id)
                             .where(EventMember.user_id == user_id).order_by(Event.starts_on, Event.id))).all()
    return [{"type": KINDS.get(e.kind, e.kind), "nom": e.title, "debut": e.starts_on.isoformat(),
             "heure": clock_time(e.start_min) if e.start_min is not None else None,
             "fin": e.ends_on.isoformat() if e.ends_on else None, "lieu": e.place, "infos": e.details,
             "distance_km": e.distance_km, "denivele_m": e.climb_m, "allure": e.pace,
             "annule": e.cancelled_at is not None, "mon_role": m.role, "ma_reponse": m.answer,
             "rejoint_le": m.created_at.isoformat() if m.created_at else None}
            for e, m in rows]

