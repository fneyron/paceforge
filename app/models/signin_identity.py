"""A Google or Apple account that opens a PaceForge account (services/identities)."""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SigninIdentity(Base):
    __tablename__ = "signin_identities"
    __table_args__ = (UniqueConstraint("provider", "subject", name="uq_signin_identities_provider_subject"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(10))  # services/identities.PROVIDERS
    subject: Mapped[str] = mapped_column(String(255))  # the provider's own id of the person: never the address, it changes
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
