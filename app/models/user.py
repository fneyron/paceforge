from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.crypto import EncryptedString, SealedBytes
from app.database import Base
from app.models.activity import JSONType


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # PaceForge identity: authentication never depends on a provider link.
    email: Mapped[str | None] = mapped_column(
        String(255), unique=True, index=True, nullable=True
    )
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_verified: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    email_verify_token: Mapped[str | None] = mapped_column(String(100), nullable=True)
    password_reset_token: Mapped[str | None] = mapped_column(String(100), nullable=True)
    password_reset_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Optional Strava account link (activities only)
    strava_athlete_id: Mapped[int | None] = mapped_column(
        BigInteger, unique=True, index=True, nullable=True
    )
    # Fernet-encrypted (a token stored in clear before is read as is, encrypted at its next refresh)
    strava_access_token: Mapped[str | None] = mapped_column(EncryptedString(512), nullable=True)
    strava_refresh_token: Mapped[str | None] = mapped_column(EncryptedString(512), nullable=True)
    strava_token_expires_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # epoch seconds, past 2038 too

    # Per-user Strava API app credentials
    strava_client_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    strava_client_secret_encrypted: Mapped[bytes | None] = mapped_column(
        SealedBytes, nullable=True
    )
    strava_webhook_subscription_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    strava_credentials_valid: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    last_activity_poll_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    firstname: Mapped[str | None] = mapped_column(String(100), nullable=True)
    lastname: Mapped[str | None] = mapped_column(String(100), nullable=True)
    profile_picture_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Sync
    initial_sync_done: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )

    # Settings
    # unused: posting to Strava would need its activity:write scope again (services/strava.READ_SCOPE)
    auto_post_comments: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    preferred_sports: Mapped[list | None] = mapped_column(JSONType, nullable=True)
    weekly_volume_target_km: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Physical
    weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Réglages › Profil, both optional: « F » / « M » (Banister 1991's load constants differ by sex:
    # sante_training.LOAD_WOMEN) and the birth date, asked at sign-up too (the maximum heart rate predicted from the
    # age, Tanaka 2001, when neither a typed nor an observed one exists: heart_rate_reference). None: not said.
    # birth_year: the year alone, typed on 21-22 Dec. 2026, read until the whole date replaces it.
    sex: Mapped[str | None] = mapped_column(String(1), nullable=True)
    birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    birth_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Confirmed by the athlete, for displayed running HR zones; never inferred from activity peaks.
    max_heart_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # when the athlete typed weight_kg (a recent weigh-in wins, else the latest dated: services/athlete_weight)
    weight_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # no longer read since 24 Dec 2026: every device\'s nights are merged (services/night_fusion)
    health_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # IANA zone of the athlete (« Europe/Paris »): every local day is read in it (services/timezones)
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # bumped on password change / reset: sessions carrying an older value are refused
    session_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # FTP typed by the athlete (W); overrides the Strava-based estimate when set
    ftp_watts: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Apple Health push from the iPhone Shortcut: personal key, only its sha256
    # is stored (the key itself is shown once), plus what the last push brought
    health_key_hash: Mapped[str | None] = mapped_column(
        String(64), unique=True, index=True, nullable=True
    )
    health_key_prefix: Mapped[str | None] = mapped_column(String(16), nullable=True)
    health_key_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    health_last_push_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    health_last_push_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # explicit consent to health data (GDPR art. 9.2.a): when, and to which text (services/health_consent)
    health_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    health_consent_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # « Ajustement par une IA » (Réglages): when the athlete turned it on — their explicit consent
    # to send the plan, the sessions done and the recovery state to the provider (services/plan_ai); None: off
    plan_ai_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # « Discuter de mon plan » (services/plan_chat): when they turned it on, a consent of its own; None: off
    plan_chat_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Réglages › Notifications: what differs from the defaults only (services/notifications.choose); None: all of them
    notification_prefs: Mapped[dict | None] = mapped_column(JSONType, nullable=True)

    # Race goal
    race_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    race_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    race_distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), onupdate=func.now(), nullable=True
    )

    activities = relationship("Activity", back_populates="user", lazy="noload")

    @property
    def photo_url(self) -> str | None:
        """The photo to show. Strava gives a path of its own site (« avatar/athlete/large.png ») to an athlete without one."""
        url = self.profile_picture_url or ""
        return url if url.startswith("https://") else None

    @property
    def initial(self) -> str:
        """The letter shown without a photo: the first name's, else the email's."""
        return ((self.firstname or "").strip() or self.email or "?")[0].upper()

    @property
    def strava_client_secret(self) -> str | None:
        if not self.strava_client_secret_encrypted:
            return None
        from app.crypto import decrypt_secret
        return decrypt_secret(self.strava_client_secret_encrypted)

    @property
    def has_own_strava_app(self) -> bool:
        return bool(self.strava_client_id and self.strava_client_secret_encrypted)

    @property
    def has_strava_app(self) -> bool:
        from app.config import settings
        # Old unbound tokens must be reauthorized; never refresh with another app.
        return self.has_own_strava_app or bool(
            settings.strava_shared_ready and self.strava_client_id == settings.STRAVA_CLIENT_ID
        )

    @property
    def has_strava_linked(self) -> bool:
        return bool(self.strava_athlete_id and self.strava_access_token)

    def __repr__(self) -> str:
        return f"<User {self.id} email={self.email}>"
