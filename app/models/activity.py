from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Float, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

# Use JSONB on PostgreSQL, JSON on other backends (SQLite for tests). A Python None is a SQL NULL, never a JSON
# null: `IS NOT NULL` then means « has a value » (a JSON null matched it and read as None).
JSONType = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")

from app.database import Base


class Activity(Base):
    __tablename__ = "activities"
    __table_args__ = (
        Index("ix_activities_user_start_date", "user_id", "start_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # None for a session that only came from a watch (Garmin, COROS, Wahoo, Polar)
    strava_activity_id: Mapped[int | None] = mapped_column(
        BigInteger, unique=True, index=True, nullable=True
    )
    # set when Garmin Connect also has (or alone has) this session
    garmin_activity_id: Mapped[int | None] = mapped_column(
        BigInteger, unique=True, index=True, nullable=True
    )
    # set when COROS also has (or alone has) this session (its labelId)
    coros_activity_id: Mapped[int | None] = mapped_column(
        BigInteger, unique=True, index=True, nullable=True
    )
    # set when Wahoo (its workout id) or Polar (its exercise id, a short string) also has, or alone has, this session
    # (the official connectors, app.connectors)
    wahoo_activity_id: Mapped[int | None] = mapped_column(
        BigInteger, unique=True, index=True, nullable=True
    )
    polar_activity_id: Mapped[str | None] = mapped_column(
        String(64), unique=True, index=True, nullable=True
    )
    # indexed by ix_activities_user_start_date (user_id first): every read is per athlete, most by date
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    sport_type: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    start_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    # Core metrics
    distance: Mapped[float] = mapped_column(Float, nullable=False, doc="Distance in meters")
    moving_time: Mapped[int] = mapped_column(Integer, nullable=False, doc="Moving time in seconds")
    elapsed_time: Mapped[int] = mapped_column(
        Integer, nullable=False, doc="Elapsed time in seconds"
    )
    total_elevation_gain: Mapped[float] = mapped_column(Float, default=0.0)

    # Speed
    average_speed: Mapped[float | None] = mapped_column(Float, nullable=True, doc="m/s")
    max_speed: Mapped[float | None] = mapped_column(Float, nullable=True, doc="m/s")

    # Heart rate
    average_heartrate: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_heartrate: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Cadence
    average_cadence: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Power (cycling)
    average_watts: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_watts: Mapped[float | None] = mapped_column(Float, nullable=True)
    weighted_average_watts: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Other
    suffer_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    calories: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Structured data
    laps: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    splits_metric: Mapped[list | None] = mapped_column(JSONType, nullable=True)
    best_efforts: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    raw_data: Mapped[dict] = mapped_column(JSONType, nullable=False)
    streams_data: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    computed_metrics: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    # the watch's own reading of an outing Strava also has (activity_sources.watch_copy): on such a row the columns
    # above are Strava's, which may not go to an AI (services/mcp_tools)
    watch_json: Mapped[dict | None] = mapped_column(JSONType, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # the last write (a sync filling raw_data, a D+ or heat cached in it): the per-worker caches key on it
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # Relationships
    user = relationship("User", back_populates="activities")

    def __repr__(self) -> str:
        return (f"<Activity {self.id} strava={self.strava_activity_id} garmin={self.garmin_activity_id} "
                f"coros={self.coros_activity_id} {self.sport_type}>")
