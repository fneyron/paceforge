from datetime import datetime

from datetime import date

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class OfficialConnection(Base):
    """An athlete's link through a provider's official program (app.connectors): the COROS Partner API or the
    Garmin Connect Developer Program. OAuth tokens Fernet-encrypted (app.crypto), the athlete's id at the provider
    (COROS openId, Garmin API user id: what its pushes name), the permissions granted, and how the last push or pull
    went. One link per athlete and provider, one PaceForge account per provider account."""

    __tablename__ = "official_connections"
    __table_args__ = (
        UniqueConstraint("user_id", "provider", name="uq_official_connections_user_provider"),
        UniqueConstraint("provider", "provider_user_id", name="uq_official_connections_provider_user"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)  # "coros" | "garmin"
    provider_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    access_token_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    refresh_token_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    refresh_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scopes: Mapped[str | None] = mapped_column(Text, nullable=True)  # space-separated, as the provider says them
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", server_default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    last_push_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # a pull (COROS)
    # set by the worker that takes a pull, so parallel workers don't all run it
    sync_claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)  # plain French, shown as is
    # « Envoyer mes séances sur ma montre » (app/services/watch_targets): when the athlete turned it on (None: off,
    # the default; a re-authorisation updates this same row and keeps it), and the worker holding this link's sending
    workouts_on_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    workouts_claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return f"<OfficialConnection {self.provider} user={self.user_id} {self.status}>"


class WatchWorkout(Base):
    """A Coaching session as it was sent to a watch platform (app/services/watch_targets; Garmin's Training API
    first): the provider's workout and schedule ids, the day it was scheduled on, the hash of the payload sent (no
    call is made while it is unchanged) and of the session it was made from (a page's reading only queues the worker
    when that changes). `session_id` NULL: the session is gone (plan stopped, redone, removed); the row stays until
    the worker deletes what was sent. Goes with the account (cascade)."""

    __tablename__ = "watch_workouts"
    __table_args__ = (
        UniqueConstraint("provider", "session_id", name="uq_watch_workouts_provider_session"),
        Index("ix_watch_workouts_user_provider", "user_id", "provider"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    session_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("coaching_sessions.id", ondelete="SET NULL"), nullable=True)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    workout_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    schedule_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
