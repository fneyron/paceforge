"""Coaching › the plan adjusted by an AI (docs/coaching.md › « L’ajustement par une IA »).

- plan_ai_calls: one row per call to the provider (or per call refused before it: the caps), for the cost — when,
  what triggered it, the model id used (from the setting), the tokens it was billed, what came back (the proposal,
  as returned) and how many of its changes the validator kept. Never the dossier sent: its SHA-256 only.
- plan_adjustments: one row per change applied to a session, with the session as it was (`before`) and as the change
  left it (`after`), the reason the athlete reads, the trigger, the day; `undone_at` once the athlete took it back
  (« Annuler cet ajustement »).
- plan_messages: « Discuter de mon plan » (services/plan_chat), one row per message; an answer carries the changes it
  proposes until the athlete applies them. Kept KEPT_DAYS days, erased when the athlete says so.
All go with the account (ON DELETE CASCADE), and with the plan.
"""
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.activity import JSONType


class PlanAiCall(Base):
    __tablename__ = "plan_ai_calls"
    __table_args__ = (Index("ix_plan_ai_calls_created", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                                         index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    trigger: Mapped[str] = mapped_column(String(40), nullable=False)
    # ok | refusal | truncated | invalid | error | capped (the daily caps: no call made)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    cache_read_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    cache_write_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    dossier_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    proposal: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    kept: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    dropped: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class PlanAdjustment(Base):
    __tablename__ = "plan_adjustments"
    __table_args__ = (Index("ix_plan_adjustments_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    plan_id: Mapped[int] = mapped_column(Integer, ForeignKey("coaching_plans.id", ondelete="CASCADE"), nullable=False,
                                         index=True)
    # the session changed (or added); it may go later (a plan made again): the adjustment then can no longer be undone
    session_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("coaching_sessions.id", ondelete="SET NULL"),
                                                   nullable=True, index=True)
    call_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("plan_ai_calls.id", ondelete="SET NULL"),
                                                nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    trigger: Mapped[str] = mapped_column(String(40), nullable=False)
    # move | duration | kind | targets | cancel | add
    action: Mapped[str] = mapped_column(String(12), nullable=False)
    # the session's day once changed (a day view lists the adjustments of its day), and before
    day: Mapped[date] = mapped_column(Date, nullable=False)
    day_before: Mapped[date | None] = mapped_column(Date, nullable=True)
    # {"day", "kind", "minutes", "structure", "status"} — None for « add »: the session did not exist
    before: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    after: Mapped[dict] = mapped_column(JSONType, nullable=False)
    reason: Mapped[str] = mapped_column(String(160), nullable=False)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PlanMessage(Base):
    __tablename__ = "plan_messages"
    __table_args__ = (Index("ix_plan_messages_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    role: Mapped[str] = mapped_column(String(12), nullable=False)  # user | assistant
    status: Mapped[str] = mapped_column(String(12), nullable=False)  # ok | pending | error (an answer not come)
    text: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    # {"pause": days} or {"changes": [{"session", "before", "after", "change"}]}; None: nothing proposed
    proposal: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    call_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("plan_ai_calls.id", ondelete="SET NULL"),
                                                nullable=True)
