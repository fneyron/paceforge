"""What PaceForge has to tell an athlete (services/notifications): written in the transaction of what it is about (an
event cancelled, a link to reconnect…), sent by the worker every minute, by push and, for some, by e-mail."""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, false, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_sent_at_not_before", "sent_at", "not_before"),
                      Index("ix_notifications_user_key", "user_id", "key"))

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # services/notifications.KINDS
    key: Mapped[str] = mapped_column(String(80), nullable=False)  # what it is about: never told twice
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    body: Mapped[str] = mapped_column(String(400), nullable=False)
    path: Mapped[str] = mapped_column(String(200), nullable=False)  # the page a tap opens
    mail: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    not_before: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # sent, or let go
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
