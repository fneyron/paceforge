"""Événements (docs/evenements.md): a group run, a training camp or a race done together, organised by one or more
people, and who comes.

- events: what, when and where. `starts_on` / `start_min` are the wall clock of the place (« 9 h 00 » means 9 h 00 for
  everyone who meets there: no zone is stored or converted); `ends_on` only for a stay of several days (« stage »).
  `route_id`: one of the organiser's race plans (Courses), shown to the members by its name, distance and climb
  only — never its GPX, its passage times or its owner's plan. The invitation link's token is stored encrypted (an
  organiser reads the link again) and by its SHA-256 (what a request is looked up by). `cancelled_at`: the event
  stays visible to its members, marked « Annulé ».
- event_members: one row per person and event. `role` « organisateur » (may edit, invite, cancel, name another
  organiser) or « participant »; `answer` « oui » / « peutetre » / « non », None while an invitation is not
  answered. No health data, no activity, no position anywhere: the members see each other's first name and the
  initial of the last name.
"""
from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.crypto import EncryptedString
from app.database import Base


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (Index("ix_events_starts_on", "starts_on"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)  # sortie | stage | course
    title: Mapped[str] = mapped_column(String(80), nullable=False)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    start_min: Mapped[int | None] = mapped_column(Integer, nullable=True)  # minutes after midnight, the place's clock
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)  # a stay of several days
    place: Mapped[str] = mapped_column(String(160), nullable=False, default="", server_default="")
    details: Mapped[str] = mapped_column(String(1000), nullable=False, default="", server_default="")
    distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    climb_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # « 5:30/km, tous niveaux »
    pace: Mapped[str] = mapped_column(String(60), nullable=False, default="", server_default="")
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the most « Je viens » taken; None: no limit
    route_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("routes.id", ondelete="SET NULL"), nullable=True)
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    invite_token: Mapped[str | None] = mapped_column(EncryptedString(255), nullable=True)
    invite_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    @property
    def last_day(self) -> date:
        return self.ends_on or self.starts_on


class EventMember(Base):
    __tablename__ = "event_members"
    __table_args__ = (UniqueConstraint("event_id", "user_id", name="uq_event_members_event_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(Integer, ForeignKey("events.id", ondelete="CASCADE"), nullable=False,
                                          index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                                         index=True)
    role: Mapped[str] = mapped_column(String(12), nullable=False, default="participant", server_default="participant")
    answer: Mapped[str | None] = mapped_column(String(10), nullable=True)
    invited_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
