"""Stable source selection, independent of import order. Originals stay stored."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime, timedelta

from app.models.health import HealthMetric

# the direct links first (the watches, then the ring and the strap), the phone's copies last (owner, 16 Dec 2026:
# « rallier les différents constructeurs »): the order between equals. The nights are merged (night_fusion, owner,
# 24 Dec 2026), whatever the device. Polar after the others: its HRV
# covers the first four hours only and was the least accurate against an ECG strap (Dial et al. 2025, Physiol Rep:
# CCC 0.82 for a Grit X Pro, 0.87 Garmin, 0.94 WHOOP, 0.97 to 0.99 Oura)
WATCH_PRIORITY = ("COROS", "Garmin", "Oura", "WHOOP", "Withings", "Polar", "Apple Santé", "Health Connect")
PHONE_FAMILIES = ("Apple Santé", "Health Connect")  # a night's source: « <family>:<writer's digest> » (apple_nights)


def phone_family(source: str | None) -> str | None:
    """« Apple Santé » or « Health Connect » for a night the phone sent, else None."""
    return next((f for f in PHONE_FAMILIES if source and source.startswith(f + ":")), None)


def family(source):
    return phone_family(source) or source


SERIES_DAYS = 28  # owner, 2026-10-14: scientific basis — between writers of one family, the most worn of 28 days


def _measured(row) -> float:
    """When a weigh-in was measured (seconds, UTC); 0 for a value without that instant, and for every other metric."""
    if row.metric not in ("weight", "body_fat"):
        return 0.0
    try:
        at = datetime.fromisoformat((row.details or {}).get("measured_at", ""))
    except (TypeError, ValueError):
        return 0.0
    return at.timestamp() if at.tzinfo else 0.0


def select_metrics(rows) -> dict[tuple, HealthMetric]:
    """One row per (day, metric), direct watches before phone copies: the daily values (steps, weight), and the
    nights for a reader that names one source (nights.read_rows, merge=False).

    A night follows its sleep source where possible; a missing heart metric
    may use the other watch with its own baseline. Never add two daily totals
    or take naps from a second watch over an already selected main night.
    Between two writers of one family (two Apple devices), the one with the most
    days of that metric in the 28 days up to the day (owner, 2026-10-14:
    scientific basis — they were ranked by their hash, so a second device could
    take the night over by its name), then the name.
    A weight or a body fat is the latest measured one of the day, never before it the weight typed in a brand's
    profile (WHOOP, Oura: no `measured_at`), whatever the brand (24 Dec 2026: a profile's 74 kg hid a 75 kg weigh-in).
    Callers validate supported measurement methods before selection.
    """
    rows = list(rows)
    order = WATCH_PRIORITY
    days: dict[tuple, list] = defaultdict(list)  # (source, metric) → its days, sorted
    for row in rows:
        days[row.source or "", row.metric].append(row.date)
    for v in days.values():
        v.sort()

    def worn(row) -> int:
        """The days of this row's metric its source holds in the 28 days up to the row's day (no later day)."""
        ds = days[row.source or "", row.metric]
        return bisect_right(ds, row.date) - bisect_left(ds, row.date - timedelta(days=SERIES_DAYS - 1))

    def rank(row, anchor=None):
        src = row.source or ""
        return (
            -_measured(row),
            0 if anchor is not None and src == anchor else 1,
            order.index(family(src)) if family(src) in order else len(order),
            -worn(row),
            src,
        )

    grouped = defaultdict(list)
    for row in rows:
        grouped[row.date, row.metric].append(row)
    chosen = {key: min(items, key=rank) for key, items in grouped.items()}
    for (day, metric), items in grouped.items():
        sleep = chosen.get((day, "sleep"))
        if sleep is None or metric not in ("nap", "hrv", "hr_night", "resp_night"):
            continue
        same = [r for r in items if r.source == sleep.source]
        if metric == "nap" and not same:
            chosen.pop((day, metric), None)
        else:
            chosen[day, metric] = min(same or items, key=rank)
    return chosen
