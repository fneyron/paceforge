"""Le classement entre amis (docs/classement.md): who compares their training week with whom.

- friends: one row per pair, whoever asked first (`user_id`) and the person asked (`friend_id`). `accepted_at` None
  while the person asked has not answered; a refusal or « Retirer » deletes the row. Nothing else is stored: the
  ranking is read from each person's own plan (coaching_sessions) when the page is opened.
- friend_links: a person's own invitation link, one each; its token is stored encrypted (its owner reads the link
  again) and by its SHA-256 (what a request is looked up by). Opening it and accepting makes the pair at once: the
  owner agreed by sending it.
No health data, no activity, no measurement of any device anywhere here.
"""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.crypto import EncryptedString
from app.database import Base


class Friend(Base):
    __tablename__ = "friends"
    __table_args__ = (UniqueConstraint("user_id", "friend_id", name="uq_friends_user_friend"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                                         index=True)
    friend_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                                           index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FriendLink(Base):
    __tablename__ = "friend_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                                         unique=True, index=True)
    token: Mapped[str] = mapped_column(EncryptedString(255), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
