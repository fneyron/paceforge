from datetime import datetime
from typing import Any

from pydantic import BaseModel, computed_field


class ActivitySummary(BaseModel):
    id: int
    strava_activity_id: int | None = None
    sport_type: str
    name: str
    start_date: datetime
    distance: float
    moving_time: int
    average_speed: float | None = None
    average_heartrate: float | None = None
    total_elevation_gain: float = 0.0
    # Hygiene flags (see services/activity_dedupe): set by the list handler.
    is_duplicate: bool = False
    is_false_start: bool = False
    # the Garmin contract (services/garmin_data): « Garmin [modèle] » on a session its official connector brought
    source: dict | None = None

    model_config = {"from_attributes": True}

    @computed_field
    @property
    def distance_km(self) -> float:
        return round(self.distance / 1000, 2)

    @computed_field
    @property
    def elevation_m(self) -> int:
        return int(round(self.total_elevation_gain or 0))

    @computed_field
    @property
    def sport_group(self) -> str:
        from app.services.activity_dedupe import sport_group

        return sport_group(self.sport_type)

    @computed_field
    @property
    def duration_formatted(self) -> str:
        from app.services.session_result import clock

        return clock(self.moving_time)

    @computed_field
    @property
    def pace_formatted(self) -> str | None:
        from app.services.session_result import pace

        p = pace(self.average_speed, self.sport_type)
        return None if p is None else p[0] + ("" if p[1].startswith("/") else " ") + p[1]


class ActivityDetail(ActivitySummary):
    elapsed_time: int
    max_speed: float | None = None
    max_heartrate: float | None = None
    average_cadence: float | None = None
    average_watts: float | None = None
    max_watts: float | None = None
    weighted_average_watts: float | None = None
    suffer_score: int | None = None
    calories: float | None = None
    laps: list[dict[str, Any]] | None = None
    best_efforts: list[dict[str, Any]] | None = None
