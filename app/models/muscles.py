from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.activity import JSONType


class MuscleTest(Base):
    """A session of field strength-endurance tests (docs/tests-musculaires.md): one leg at a time, entered by the
    athlete."""
    __tablename__ = 'muscle_tests'
    __table_args__ = (Index('ix_muscle_tests_user_day', 'user_id', 'tested_on'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    tested_on: Mapped[date] = mapped_column(Date, nullable=False)
    # {test key: {'left': n, 'right': n}} for the one-leg/one-side tests, {test key: {'value': n}} for the trunk
    results: Mapped[dict] = mapped_column(JSONType, nullable=False)
    notes: Mapped[str] = mapped_column(String(1000), nullable=False, default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
