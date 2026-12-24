"""Activity hygiene: sport grouping, duplicate detection, false starts.

Double recordings (watch + phone both uploaded to Strava) are common. They
clutter the history AND double-weight the athlete's gradient/pace profile used
by the race predictor, so the same rule must apply in both places.
"""

from __future__ import annotations

from collections.abc import Iterable

SPORT_GROUPS: dict[str, list[str]] = {
    "run": ["Run", "VirtualRun"],
    "trail": ["TrailRun"],
    "bike": ["Ride", "VirtualRide", "EBikeRide", "GravelRide", "MountainBikeRide"],
}
GROUP_LABELS = {"run": "Course", "trail": "Trail", "bike": "Vélo", "other": "Autre"}

# Two recordings of the same outing: starts within this window and distances
# that agree within this tolerance (GPS on a phone vs a watch differ a bit).
_DUP_WINDOW_S = 180
_DUP_DISTANCE_TOL = 0.15
# Nobody does the same sport twice at once: two recordings that share at least half of the longer one's time and 80 %
# of the shorter one's are the same outing, whatever their distances (H). A home trainer ride recorded by both the
# virtual platform and the watch: started minutes apart, 34 km against 58 (24 Dec 2026: 18 rides counted twice).
_OVERLAP_LONG, _OVERLAP_SHORT = 0.5, 0.8

# Tiny recordings (pressed start, stopped right away).
_FALSE_START_MAX_M = 1000
_FALSE_START_MAX_S = 300
# Missing distance is expected for mobility, yoga, strength and other stationary sessions. A short duration alone
# cannot distinguish them from accidental recordings. Apply the distance heuristic only to travelling sports.
_DISTANCE_SPORTS = {sport for types in SPORT_GROUPS.values() for sport in types} | {"Walk", "Hike"}


def sport_group(sport_type: str | None) -> str:
    for group, types in SPORT_GROUPS.items():
        if sport_type in types:
            return group
    return "other"


def _same_family(a: str, b: str) -> bool:
    """Run and trail are the same family — a watch may tag one as the other."""
    ga, gb = sport_group(a), sport_group(b)
    foot = {"run", "trail"}
    return ga == gb or (ga in foot and gb in foot)


def _span(activity) -> float:
    return max(getattr(activity, "elapsed_time", None) or 0, activity.moving_time or 0)


def simultaneous(a, b) -> bool:
    """The same sport recorded twice over the same time (_OVERLAP_LONG, _OVERLAP_SHORT)."""
    if not (a.sport_type == b.sport_type if sport_group(a.sport_type) == "other"
            else _same_family(a.sport_type, b.sport_type)):
        return False
    gap = (b.start_date - a.start_date).total_seconds()
    long, short = max(_span(a), _span(b)), min(_span(a), _span(b))
    shared = min(_span(a), gap + _span(b)) - max(0.0, gap)
    return short > 0 and shared >= _OVERLAP_LONG * long and shared >= _OVERLAP_SHORT * short


def same_recording(a, b) -> bool:
    """Two recordings of one outing: started together with the same distance (else duration), or simultaneous."""
    if not _same_family(a.sport_type, b.sport_type):
        return False
    if abs((b.start_date - a.start_date).total_seconds()) <= _DUP_WINDOW_S:
        da, db_ = a.distance or 0, b.distance or 0
        if max(da, db_) > 0:
            if abs(da - db_) / max(da, db_) <= _DUP_DISTANCE_TOL:
                return True
        else:  # no distance on either (strength, yoga…): the durations agree
            ta, tb = a.moving_time or 0, b.moving_time or 0
            if max(ta, tb) > 0 and abs(ta - tb) / max(ta, tb) <= _DUP_DISTANCE_TOL:
                return True
    return simultaneous(a, b)


def is_false_start(activity) -> bool:
    return (activity.sport_type in _DISTANCE_SPORTS
            and (activity.distance or 0) < _FALSE_START_MAX_M
            and (activity.moving_time or 0) < _FALSE_START_MAX_S)


def _richness(activity) -> tuple:
    """Which of two duplicates to keep: the one with a heart rate (Santé's Entraînement dial weighs it; owner,
    2026-10-09: his run of 02/09 kept its copy without one), then the virtual platform's (it knows the distance and the
    climb; the watch beside a home trainer guesses them), then the one with splits, then the longer one."""
    has_hr = 1 if getattr(activity, "average_heartrate", None) else 0
    has_splits = 1 if getattr(activity, "splits_metric", None) else 0
    virtual = 1 if activity.sport_type == "VirtualRide" else 0
    return (has_hr, virtual, has_splits, activity.moving_time or 0, -activity.id)


def duplicate_representatives(activities: Iterable) -> dict[int, int]:
    """Map discarded copies to the final retained recording of the same outing."""
    acts = sorted(
        (a for a in activities if a.start_date is not None),
        key=lambda a: a.start_date,
    )
    duplicates: set[int] = set()
    representatives = {}
    for i, a in enumerate(acts):
        if a.id in duplicates:
            continue
        for b in acts[i + 1:]:
            gap = (b.start_date - a.start_date).total_seconds()
            if gap > max(_DUP_WINDOW_S, _span(a)):
                break
            if b.id in duplicates or not same_recording(a, b):
                continue
            loser = a if _richness(a) < _richness(b) else b
            duplicates.add(loser.id)
            representatives[loser.id] = b.id if loser is a else a.id
            if loser is a:
                break
    for loser, keeper in representatives.items():
        while keeper in representatives:
            keeper = representatives[keeper]
        representatives[loser] = keeper
    return representatives


def find_duplicate_ids(activities: Iterable) -> set[int]:
    """Return ids of activities that duplicate a richer one (same outing)."""
    return set(duplicate_representatives(activities))
