"""A passkey (WebAuthn) of an account: sign in with Face ID, a fingerprint or the device's code, no password (owner,
25 Dec 2026: « connexion sans mot de passe […] vas y met en place »). Only a public key is kept: the face or the
fingerprint never leaves the device. docs/connexion-sans-mot-de-passe.md."""
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, LargeBinary, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Passkey(Base):
    __tablename__ = "passkeys"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    credential_id: Mapped[str] = mapped_column(String(1400), unique=True)  # base64url, 1023 bytes at most (WebAuthn)
    public_key: Mapped[bytes] = mapped_column(LargeBinary)
    # stays 0 for a passkey synced between devices; one that goes back is refused (a copied key)
    sign_count: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    name: Mapped[str] = mapped_column(String(60))  # where it is kept: « Trousseau iCloud », « iPhone »
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
