"""What went wrong on an athlete's screen (owner, 25 Dec 2026: « Il faut remonter automatiquement les erreurs », « Car
je n'ai aucune idée des problèmes »): services/problems writes both tables, docs/problemes.md says what goes in."""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AppProblem(Base):
    """One problem of one account (or of a visitor): seen again, it is counted, never a second row."""

    __tablename__ = "app_problems"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # services/problems.KINDS
    source: Mapped[str] = mapped_column(String(12))  # services/problems.SOURCES
    version: Mapped[str] = mapped_column(String(40), default="", server_default="")  # the app's, its build
    device: Mapped[str] = mapped_column(String(60), default="", server_default="")  # the system and its version
    brand: Mapped[str] = mapped_column(String(16), default="", server_default="")
    screen: Mapped[str] = mapped_column(String(120), default="", server_default="")
    message: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str] = mapped_column(Text, default="", server_default="")
    step: Mapped[int | None] = mapped_column(Integer)  # a connection never finished: services/problems.STEPS
    count: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    first_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    solved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # the brand was connected since


class ConnectAttempt(Base):
    """A brand's connection an athlete began and has not finished yet: gone with its outcome, whatever it is. Left there,
    it is a problem nobody saw (a page that never opened, a return that never came)."""

    __tablename__ = "connect_attempts"
    __table_args__ = (UniqueConstraint("user_id", "brand", name="uq_connect_attempts_user_brand"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    brand: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(12))
    version: Mapped[str] = mapped_column(String(40), default="", server_default="")
    device: Mapped[str] = mapped_column(String(60), default="", server_default="")
    step: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
