"""A race made without its GPX (« Mes courses » › « Nouvelle course »): what the athlete types, and how it is stored.

It is a Route without a course (`course_json` null): a name, a day, a distance, a climb, and later a time aimed at.
Its sport is one of SPORTS:
- « trail », « road »: adding the GPX on its page turns it into a full plan (passage times, estimate);
- « velo », « tri »: names of their own, not « bike » / « triathlon », which are the planners' routes hidden while
  settings.CYCLING_ENABLED is off (features.hidden_sports). These have no planner: a cycling GPX only gives the
  distance, the climb and a profile to draw (`params_json["profile"]`), the trace itself is not kept.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.route import Route
from app.services.race_plan import TARGET_VERSION

TRAIL, ROAD, BIKE, TRI = "trail", "road", "velo", "tri"
SPORTS = {TRAIL: "Trail", ROAD: "Route", BIKE: "Vélo", TRI: "Triathlon"}
NAME_MAX = 80
KM_RANGE = {TRAIL: (1.0, 500.0), ROAD: (1.0, 500.0), BIKE: (1.0, 1500.0)}
CLIMB_MAX = 40000
TARGET_RANGE = (10 * 60, 7 * 86400)
AHEAD_DAYS = 3 * 366  # further than that is a typo in the year
ROAD_KM = (("5 km", "5"), ("10 km", "10"), ("Semi", "21,1"), ("Marathon", "42,2"))


class Legs(NamedTuple):
    label: str
    swim: float
    bike: float
    run: float

    @property
    def km(self) -> float:
        return round(self.swim + self.bike + self.run, 2)


# XS, S, M, L, XL, XXL: the French federation's official distances (Réglementation sportive 2026, annexe 2); « Half » and
# « T100 »: the two other distances raced most (World Triathlon's middle and long distances). « Autre »: typed.
TRI_FORMATS = {"XS": Legs("XS", 0.4, 10, 2.5), "S": Legs("S", 0.75, 20, 5), "M": Legs("M", 1.5, 40, 10),
               "Half": Legs("Half", 1.9, 90, 21.1), "T100": Legs("T100", 2, 80, 18), "L": Legs("L", 3, 80, 20),
               "XL": Legs("XL", 4, 120, 30), "XXL": Legs("XXL", 3.8, 180, 42.2)}
OTHER = "autre"
LEG_RANGE = {"swim": (0.05, 20), "bike": (1, 1000), "run": (0.2, 250)}
# (H) a triathlon's rough time without a time aimed at, never shown: the bike planner's default swim and
# transitions (services/triathlon), coaching's cycling speed and race_prep's road speed; no study
SWIM_S_KM, TRANSITIONS_S, BIKE_KMH, RUN_KMH = 1200, 300, 25, 11


class Invalid(ValueError):
    """What is missing, as the form shows it."""


def tri_format(km: float | None) -> str:
    """The format a triathlon's total distance is (the nearest)."""
    return min(TRI_FORMATS, key=lambda k: abs(TRI_FORMATS[k].km - (km or 0)))


def tri_legs(route) -> Legs:
    """A stored triathlon's three distances: its own (`params_json["legs"]`), or by its total for the first ones made."""
    kept = (route.params_json or {}).get("legs")
    if kept:
        known = next((f for f in TRI_FORMATS.values() if list(f[1:]) == [float(x) for x in kept]), None)
        return known or Legs("", *kept)
    return TRI_FORMATS[tri_format(route.total_distance_km)]


def tri_expected_s(km: float | None) -> int:
    legs = TRI_FORMATS[tri_format(km)]
    share = km / legs.km if km else 1
    return int(TRANSITIONS_S + share * (legs.swim * SWIM_S_KM + 3600 * (legs.bike / BIKE_KMH + legs.run / RUN_KMH)))


def is_plain(route) -> bool:
    """A route shown by the plain page: no course to plan on."""
    return not route.course_json and route.sport_type in SPORTS


def clean_sport(value) -> str:
    return value if value in SPORTS else TRAIL


def _number(value) -> float:
    return float(str(value or "").replace(",", ".").replace(" ", "").strip())


def clean_legs(form) -> Legs:
    chosen = form.get("tri_format")
    if chosen in TRI_FORMATS:
        return TRI_FORMATS[chosen]
    if chosen != OTHER:
        raise Invalid("Choisis le format de ton triathlon.")
    legs = []
    for key, (lo, hi) in LEG_RANGE.items():
        try:
            km = round(_number(form.get(f"leg_{key}")), 3)
        except ValueError as e:
            raise Invalid("Indique les trois distances de ton triathlon, en km.") from e
        if not lo <= km <= hi:
            raise Invalid("Vérifie les trois distances de ton triathlon : elles sont en km.")
        legs.append(km)
    return Legs("", *legs)


def clean(form, today: date, *, kept_day: str | None = None) -> dict:
    """The form's fields as the Route's columns. `kept_day`: the day already stored, which may be behind."""
    sport = clean_sport(form.get("sport"))
    name = " ".join(str(form.get("name") or "").split())[:NAME_MAX]
    if not name:
        raise Invalid("Donne un nom à ta course.")
    try:
        day = date.fromisoformat(str(form.get("race_date") or "").strip())
    except ValueError as e:
        raise Invalid("Indique la date de ta course.") from e
    if day.isoformat() != kept_day:
        if day < today:
            raise Invalid("Choisis une date à venir pour ta course.")
        if day > today + timedelta(days=AHEAD_DAYS):
            raise Invalid("Ta course est à plus de trois ans : vérifie l’année.")
    climb = 0.0
    if sport == TRI:
        legs = clean_legs(form)
        km = legs.km
    else:
        lo, hi = KM_RANGE[sport]
        try:
            km = round(_number(form.get("km")), 1)
        except ValueError as e:
            raise Invalid("Indique la distance de ta course, en km.") from e
        if not lo <= km <= hi:
            raise Invalid(f"Indique une distance entre {lo:.0f} et {hi:.0f} km.")
        if sport != ROAD and str(form.get("climb") or "").strip():
            try:
                climb = float(round(_number(form.get("climb"))))
            except (ValueError, OverflowError) as e:
                raise Invalid("Indique le dénivelé en mètres.") from e
            if not 0 <= climb <= CLIMB_MAX:
                raise Invalid("Indique le dénivelé en mètres.")
    values = {"sport_type": sport, "name": name, "race_date": day.isoformat(), "total_distance_km": km,
              "total_elevation_gain": climb}
    return values | {"params_json": {"legs": list(legs[1:])}} if sport == TRI else values


def clean_target(hours, minutes) -> int | None:
    """The time aimed at, in seconds; both blank: none."""
    h, m = str(hours or "").strip(), str(minutes or "").strip()
    if not h and not m:
        return None
    if not (h or "0").isdecimal() or not (m or "0").isdecimal() or len(h) > 3 or int(m or 0) > 59:
        raise Invalid("Indique le temps visé en heures et minutes.")
    target = (int(h or 0) * 60 + int(m or 0)) * 60
    if not TARGET_RANGE[0] <= target <= TARGET_RANGE[1]:
        raise Invalid("Indique un temps visé de 10 minutes au moins.")
    return target


def change(route, values: dict, target_s: int | None) -> None:
    """A race without a course as its form (`clean`, `clean_target`) now says it."""
    values = dict(values)
    params = {**(route.params_json or {}), "target_v": TARGET_VERSION}  # an objective of the athlete's own
    legs = values.pop("params_json", {}).get("legs")
    if route.sport_type == TRI:
        same_course = legs == list(tri_legs(route)[1:])
    else:
        same_course = (values["sport_type"], values["total_distance_km"]) == (
            route.sport_type, round(route.total_distance_km or 0, 1))
    params.pop("legs", None)
    if legs:
        params["legs"] = legs
    if same_course:
        del values["total_distance_km"]  # a GPX gave it to the metre, the form shows it to 100 m
    else:
        params.pop("profile", None)  # drawn from another course
    if not same_course or values["race_date"] != route.race_date:
        route.result_json = route.result_activity_id = None  # found again on the new day and distance
    for key, value in values.items():
        setattr(route, key, value)
    route.target_time_s, route.params_json = target_s, params


def light_profile(points: list[dict], most: int = 80) -> list[dict]:
    """The elevation profile kept for a cycling race: `most` points or so."""
    step = max(1, len(points) // most)
    kept = points[::step] + ([points[-1]] if points and (len(points) - 1) % step else [])
    return [{"distance_km": round(float(p["distance_km"]), 2), "elevation": round(float(p["elevation"]))} for p in kept]


async def usual_sport(db: AsyncSession, user_id: int) -> str:
    """The sport « Nouvelle course » opens on: the athlete's last race's, else the road (a first race is a 5 or 10 km
    far more often than a trail, and the road asks one field less)."""
    last = (await db.execute(select(Route.sport_type).where(Route.user_id == user_id, Route.sport_type.in_(SPORTS))
                             .order_by(Route.id.desc()).limit(1))).scalar_one_or_none()
    return last or ROAD


def form_values(route=None, sport: str = ROAD) -> dict:
    """The form filled in: empty (on `sport`), or a race's own values."""
    if route is None:
        return {"sport": sport, "name": "", "race_date": "", "km": "", "climb": "", "tri_format": "M",
                "legs": ("", "", ""), "h": "", "min": ""}
    target = route.target_time_s
    km = route.total_distance_km or 0
    legs = tri_legs(route) if route.sport_type == TRI else None
    return {"sport": route.sport_type, "name": route.name, "race_date": route.race_date or "",
            "km": "" if route.sport_type == TRI else f"{km:.1f}".removesuffix(".0").replace(".", ","),
            "climb": f"{route.total_elevation_gain:.0f}" if route.total_elevation_gain else "",
            "tri_format": (legs.label or OTHER) if legs else "M",
            "legs": tuple(f"{x:g}".replace(".", ",") for x in legs[1:]) if legs and not legs.label else ("", "", ""),
            "h": str(target // 3600) if target else "", "min": f"{target % 3600 // 60:02d}" if target else ""}
