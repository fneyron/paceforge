"""The phones that take PaceForge's push notifications (owner, 2026-12-20: « Met les notification des appli quand une
séance est détecté non ? Pour le ressenti ? »): an Expo push token per phone, tied to the account signed in on it."""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, false, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class PushToken(Base):
    __tablename__ = "push_tokens"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token: Mapped[str] = mapped_column(String(200), unique=True)  # ExponentPushToken[…]
    platform: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # the app on this phone takes « Séance du jour » by push (services/push_matin) and no longer schedules it itself;
    # False: an older build, which keeps its own morning reminder
    morning: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # the app on this phone holds the coach's ringtone and its Android channel (services/coach_call): « Ton coach
    # t'appelle » names them; False: an older build, told with the phone's own sound (an Android phone shows nothing
    # of a notification sent to a channel it does not have)
    ring: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
