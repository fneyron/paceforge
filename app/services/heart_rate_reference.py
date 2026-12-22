"""One HR reference for health, load and race guidance.

An observed reference is a transparent data-quality heuristic, not a validated
physiological HRmax estimate. Nothing is persisted as a confirmed maximum.

Order: the maximum the athlete typed (« confirmed »), else the one corroborated by their runs (« observed »),
else, when they gave their birth date, the age-predicted maximum of Tanaka, Monahan & Seals 2001
(208 − 0.7 × age; meta-analysis of 351 studies, 18,712 subjects, confirmed in 514 tested in the laboratory; no
difference between men and women nor with the activity level, hence one formula). An individual's maximum lies
about ± 10 bpm around it: it is said as an estimate, and any measure wins over it.
"""
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any


def valid_max_hr(value: float | None) -> bool:
    """Input sanity bounds, not individual physiological limits."""
    return bool(value is not None and math.isfinite(value) and 100 <= value <= 230 and value == int(value))


# Tanaka, Monahan & Seals 2001, J Am Coll Cardiol 37:153 (https://pubmed.ncbi.nlm.nih.gov/11153730/)
TANAKA_A, TANAKA_B = 208.0, 0.7
AGE_MIN, AGE_MAX = 15, 100  # the ages accepted at sign-up and in Réglages (15: the terms' minimum age)


@dataclass(frozen=True)
class Profile:
    """What the athlete's profile says of their maximum: the value they typed, their birth date, and the birth
    year of an account that gave no more than it (Réglages)."""
    maximum: float | None = None
    birth_year: int | None = None
    birth_date: date | None = None


def profile(user) -> Profile:
    """The athlete's Profile, from their User (any object: a missing field reads None)."""
    return Profile(getattr(user, "max_heart_rate", None), getattr(user, "birth_year", None),
                   getattr(user, "birth_date", None))


def age_on(born: date, today: date) -> int:
    """The age in completed years on `today` (born on 29 February: a year older on 1 March of a common year)."""
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def read_birth_date(text: str) -> date | None:
    """The date a form sent (« 1988-05-17 », what a date field sends), or None when it is not one."""
    try:
        return datetime.strptime(text.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def valid_birth_date(born: date | None, today: date) -> bool:
    """A date giving an age of AGE_MIN to AGE_MAX today."""
    return born is not None and born <= today and AGE_MIN <= age_on(born, today) <= AGE_MAX


def birth_date_bounds(today: date) -> tuple[date, date]:
    """The earliest and the latest birth dates the forms offer (valid_birth_date decides)."""
    def back(years: int) -> date:
        try:
            return today.replace(year=today.year - years)
        except ValueError:  # 29 February
            return date(today.year - years, 2, 28)
    return back(AGE_MAX), back(AGE_MIN)


def age_predicted(known: Profile, today: date | None) -> int | None:
    """Tanaka 2001's 208 − 0.7 × age: the age on `today` from the birth date, else that of `today`'s year from the
    birth year alone (± 6 months, ± 0.4 bpm)."""
    if today is None:
        return None
    if known.birth_date is not None:
        age = age_on(known.birth_date, today)
    elif known.birth_year is not None:
        age = today.year - known.birth_year
    else:
        return None
    return math.floor(TANAKA_A - TANAKA_B * age + .5) if AGE_MIN <= age <= AGE_MAX else None


def observed_reference(sessions: Sequence[Any], today: date) -> dict | None:
    """Median of the highest cluster within 5 bpm, on ≥2 independent days.

    (H) Completed runs ≥10 min over a year; one corroborating day within 90 d.
    Each peak needs ≥2 laps/splits of 30 s–10 min totalling ≥3 min within 10 bpm
    below it, with ≥10 min (or half the run) of coherent HR coverage overall.
    Reject excessive lap coverage; summaries alone never qualify.
    """
    days: dict[date, tuple[float, int]] = {}
    for s in sessions:
        if (s.sport not in {"Run", "TrailRun"} or not today - timedelta(days=365) <= s.day <= s.end_day <= today
                or not math.isfinite(s.minutes) or s.minutes < 10
                or s.hr_peak is None or not math.isfinite(s.hr_peak) or not 100 <= s.hr_peak <= 230
                or s.hr is None or not math.isfinite(s.hr) or not 25 <= s.hr <= s.hr_peak):
            continue
        segments = [(minutes, hr) for minutes, hr in s.segs or ()
                    if math.isfinite(minutes) and math.isfinite(hr)
                    and .5 <= minutes <= 10 and 25 <= hr <= s.hr_peak]
        coverage = sum(minutes for minutes, _ in segments)
        high = [minutes for minutes, hr in segments if hr >= s.hr_peak - 10]
        if (not min(10, s.minutes / 2) <= coverage <= s.minutes * 1.25
                or len(high) < 2 or sum(high) < 3):
            continue
        if s.day not in days or s.hr_peak > days[s.day][0]:
            days[s.day] = (s.hr_peak, s.id)
    for peak in sorted({peak for peak, _ in days.values()}, reverse=True):
        support = [(day, value, sid) for day, (value, sid) in days.items() if peak - 5 <= value <= peak]
        if len(support) >= 2 and max(day for day, _, _ in support) >= today - timedelta(days=90):
            return {"reference": math.floor(median(value for _, value, _ in support) + .5),
                    "evidence": [{"day": day, "peak": round(value), "id": sid}
                                 for day, value, sid in sorted(support, reverse=True)]}
    return None


def resolve(sessions: Sequence[Any], today: date | None, maximum: "float | Profile | None" = None) -> dict:
    """Confirmed profile value first, else corroborated completed runs as of the day, else the age-predicted one.
    `maximum`: the typed value, or the athlete's whole Profile (which also brings the birth date)."""
    known = maximum if isinstance(maximum, Profile) else Profile(maximum)
    result: dict[str, Any] = {"reference": None, "source": "unavailable", "estimated": False, "evidence": []}
    if known.maximum is not None and valid_max_hr(known.maximum):
        return {**result, "reference": int(known.maximum), "source": "confirmed"}
    observed = observed_reference(sessions, today) if today is not None else None
    if observed:
        return {**result, **observed, "source": "observed", "estimated": True}
    predicted = age_predicted(known, today)
    if predicted is not None:
        return {**result, "reference": predicted, "source": "age", "estimated": True}
    return result


def label(reference: dict | None) -> str:
    """How a reference is named on every page: what it comes from."""
    source = (reference or {}).get("source")
    return {"confirmed": "FC maximale renseignée", "age": "FC maximale estimée par l’âge"}.get(
        source or "", "Repère observé provisoire")


async def for_athlete(db, user_id: int, today: date, *, sessions=None, zone=None) -> dict:
    """Read only this athlete's profile and detailed activities before resolving."""
    from app.models.user import User
    from app.services import sante_training as st

    user = await db.get(User, user_id)
    sessions = sessions if sessions is not None else await st.load_sessions(db, user_id, today, zone=zone)
    await st.load_hr_segments(db, user_id, sessions, today - timedelta(days=st.HISTORY_DAYS))
    return resolve(sessions, today, profile(user))
