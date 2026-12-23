"""The public pages' figures (landing, /methode): the one place they come from.

Owner, 4 Dec. 2026: « met à jour les pages marketing en mettant en avant les données utilisés ». Three families:

- the race results and the model's check on them: ``app/data/model_stats.json`` (``dataset``, ``fit``,
  ``validation``), refreshed by the race-data scripts, each block dated (``dataset.measured``,
  ``validation.measured``);
- the published studies the rules apply: ``studies`` in the same file (scripts/count_cited_studies.py);
- the athlete's own data: the windows the app reads, taken from the code's constants (``athlete_figures``),
  so that a page never says « 60 nuits » while the code reads another number.

This module only reads (the file cached on its mtime, so a refresh is picked up without a restart) and formats the
numbers the French way. A missing or broken file gives empty values: the templates then hide the figures instead of
showing stale or invented ones. tests/test_public_figures.py fails when a page shows a number of these families
that is not this module's. How to refresh: docs/race-data-maintenance.md › « Chiffres publics ».
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

STATS_PATH = Path(__file__).resolve().parent.parent / "data" / "model_stats.json"

NNBSP = " "  # narrow no-break space: French thousands separator
_MONTHS_FR = [
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
]

_cache: dict[str, Any] = {"key": None, "raw": {}}


def fmt_int(value: Any) -> str:
    """119512 -> '119 512' (narrow no-break spaces). Empty string if not a number."""
    try:
        n = int(round(float(value)))
    except (TypeError, ValueError):
        return ""
    return f"{n:,}".replace(",", NNBSP)


def fmt_dec(value: Any, digits: int = 1) -> str:
    """21.5 -> '21,5'; 21.0 -> '21'. Empty string if not a number."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return ""
    s = f"{x:.{digits}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    whole, _, frac = s.partition(".")
    whole = fmt_int(whole) if whole.lstrip("-").isdigit() else whole
    return f"{whole},{frac}" if frac else whole


def fmt_date(value: Any) -> str:
    """'2026-10-04' -> '4 octobre 2026'. Empty string if unreadable."""
    try:
        d = date.fromisoformat(str(value)[:10])
    except ValueError:
        return ""
    return f"{d.day} {_MONTHS_FR[d.month - 1]} {d.year}"


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _read_raw(path: Path) -> dict:
    try:
        key = (str(path), path.stat().st_mtime_ns)
    except OSError:
        return {}
    if _cache["key"] == key:
        return _cache["raw"]
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("not an object")
    except (OSError, ValueError):
        logger.warning("model_stats: cannot read %s", path)
        raw = {}
    _cache["key"], _cache["raw"] = key, raw
    return raw


def _section(raw: dict, name: str) -> dict:
    sec = raw.get(name)
    return sec if isinstance(sec, dict) else {}


def _km_range(note: Any) -> tuple[str, str]:
    """'... UTMB Live races 40-180 km ...' -> ('40', '180'); ('', '') if absent."""
    m = re.search(r"(\d+)\s*[-–]\s*(\d+)\s*km", str(note or ""))
    return (m.group(1), m.group(2)) if m else ("", "")


def _train_split(fit: dict) -> tuple[Any, Any]:
    """Races and finishers the curve was fitted on (the held-out races excluded).

    Read from fit.train_races / fit.train_finisher_results, else from the note
    ('... train events: 71 races, 12464 finishers ...'). (None, None) if absent:
    fit.races counts the training and the test races together, so it is never
    shown as the training base.
    """
    races, finishers = fit.get("train_races"), fit.get("train_finisher_results")
    if _num(races) and _num(finishers):
        return races, finishers
    m = re.search(r"train[^:()]*:\s*(\d+)\s*races?,\s*(\d+)\s*finishers", str(fit.get("note") or ""))
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def _transjeju(val: dict) -> dict | None:
    """Optional check on the Trans Jeju 2026, shown only with an all-finishers gap.

    A single runner's gap (validation.transjeju_2026.mean_abs_gap_min, for one
    bib) is never shown as the race's mean gap.
    """
    tj = val.get("transjeju_2026")
    if not isinstance(tj, dict):
        return None
    gap = _num(tj.get("all_finishers_mean_abs_gap_min"))
    if gap is None:
        return None
    runners = _num(tj.get("all_finishers", tj.get("finisher_results", tj.get("finishers"))))
    return {
        "gap_after": fmt_dec(gap),
        "finishers": fmt_int(runners) if runners else "",
    }


def _bands(ds: dict) -> list[dict]:
    """The corpus by the validation's distance bands, in order, with bar widths (the widest band 100 %)."""
    by_band = ds.get("by_band")
    raw: dict = by_band if isinstance(by_band, dict) else {}
    rows: list[tuple[str, float]] = []
    for key, label in (("40-60", "40 à 60 km"), ("60-100", "60 à 100 km"), ("100-140", "100 à 140 km"),
                       ("140-180", "140 à 180 km")):
        n = _num(raw.get(key))
        if not n:
            return []
        rows.append((label, n))
    top = max(n for _, n in rows)
    return [{"label": label, "races": fmt_int(n), "pct": max(4, round(n / top * 100))} for label, n in rows]


def _years(ds: dict) -> tuple[str, str]:
    years = ds.get("years")
    if isinstance(years, list) and len(years) == 2 and all(isinstance(y, int) for y in years):
        return str(years[0]), str(years[1])
    return "", ""


def athlete_figures() -> dict:
    """What the athlete's own data feeds, with the windows the code reads (its constants, never a copy)."""
    from app.services import coaching_pace, nights

    return {
        "usual_nights": fmt_int(nights.BAND_DAYS),          # the usual values: the 60 nights of J−67 → J−8
        "usual_full": fmt_int(nights.MIN_BAND_NIGHTS),      # a full reference from 14 nights measured
        "pace_weeks": fmt_int(coaching_pace.WINDOW_DAYS // 7),  # the critical speed's window
        "pace_runs": fmt_int(coaching_pace.MIN_RUNS),       # …with 24 runs in it at least
    }


def study_examples() -> list[dict]:
    """A handful of the studies the rules apply: author, year, the rule in one line, its figure from the code.

    ``plan``: the rule is the training plan's (shown only while every account has it).
    """
    from app.services import coaching_pace as cpace
    from app.services import coaching_plan as cp
    from app.services import nights
    from app.services import race_prep as rp

    def pct(x: float, digits: int = 0) -> str:
        return fmt_dec(x * 100, digits)

    return [
        {"who": "Frandsen et al., 2025", "plan": True, "about": f"{fmt_int(5205)} coureurs suivis 18 mois",
         "rule": f"Aucune séance ne dépasse de plus de {pct(cp.SPIKE)}\u00a0% ta plus longue sortie "
                 f"des {cp.SPIKE_DAYS} derniers jours."},
        {"who": "Muñoz et al., 2014", "plan": True, "about": "30 coureurs amateurs, 10 semaines",
         "rule": f"Au plus {pct(cp.HARD_SHARE)}\u00a0% du temps de la semaine en efforts intenses."},
        {"who": "Smyth et Muniz-Pumares, 2020", "plan": True,
         "about": f"carnets de plus de {fmt_int(25000)} marathoniens amateurs",
         "rule": f"Tes allures cibles viennent de tes meilleurs efforts de 400\u00a0m à 5\u00a0km "
                 f"des {cpace.WINDOW_DAYS // 7} dernières semaines."},
        {"who": "Hunter et al., 2024", "plan": True, "about": "méta-analyse, 26 études, 527 participants",
         "rule": f"Un footing ne va pas plus vite que {pct(cpace.EASY_CAP, 1)}\u00a0% de ta vitesse critique."},
        {"who": "Bosquet et al., 2007", "plan": False, "about": "méta-analyse, 27 études",
         "rule": f"Les {rp.TAPER_DAYS} jours avant ta course : moins de volume, la même intensité."},
        {"who": "Plews et al., 2014", "plan": False, "about": "combien de nuits pour une lecture valide",
         "rule": f"Une tendance de VFC demande au moins {nights.MIN_MEAN_NIGHTS} nuits mesurées sur 7."},
    ]


def load_model_stats(path: Path | None = None) -> dict:
    """Formatted numbers for the templates. Every value is a string ('' = unknown)."""
    raw = _read_raw(path or STATS_PATH)
    ds, fit, val = _section(raw, "dataset"), _section(raw, "fit"), _section(raw, "validation")
    src = ds.get("sources") if isinstance(ds.get("sources"), dict) else {}
    km_min, km_max = _km_range(fit.get("note"))
    train_races, train_finishers = _train_split(fit)
    # "before" = the app before the fitted model. Newer files name it legacy_*
    # (there, *_before equals *_after: both are the app as it ships).
    before = _num(val.get("legacy_mean_abs_gap_min", val.get("mean_abs_gap_min_before")))
    after = _num(val.get("mean_abs_gap_min_after"))
    improved = _num(val.get("races_improved_vs_legacy", val.get("races_improved")))
    if before is not None and after is not None and round(before, 1) == round(after, 1):
        before = None  # same figure twice: no "previous version" bar
    if not before or not improved:
        improved = None  # "better on 0 races" says nothing

    years_from, years_to = _years(ds)
    fpr = ds.get("finishers_per_race")
    per_race: dict = fpr if isinstance(fpr, dict) else {}
    st = _section(raw, "studies")
    stats = {
        "updated": fmt_date(raw.get("updated")),
        "dataset": {
            "measured": fmt_date(ds.get("measured")),
            "editions": fmt_int(ds.get("editions")),
            "years_from": years_from,
            "years_to": years_to,
            "per_race_median": fmt_int(per_race.get("median")),
            "bands": _bands(ds),
            "races": fmt_int(ds.get("races")),
            "events": fmt_int(ds.get("events")),
            "finisher_results": fmt_int(ds.get("finisher_results")),
            "checkpoint_passages": fmt_int(ds.get("checkpoint_passages")),
            "utmb_live": fmt_int(src.get("utmb_live")),
            "livetrail": fmt_int(src.get("livetrail")),
        },
        "fit": {
            "races": fmt_int(fit.get("races")),
            "finisher_results": fmt_int(fit.get("finisher_results")),
            "train_races": fmt_int(train_races),
            "train_finisher_results": fmt_int(train_finishers),
            "km_min": km_min,
            "km_max": km_max,
        },
        "validation": {
            "measured": fmt_date(val.get("measured")),
            "held_out_finishers": fmt_int(val.get("held_out_finishers")),
            "held_out_races": fmt_int(val.get("held_out_races")),
            "held_out_events": fmt_int(val.get("held_out_events")),
            "gap_before": fmt_dec(before),
            "gap_after": fmt_dec(after),
            "races_improved": fmt_int(improved),
            "transjeju_2026": _transjeju(val),
        },
    }
    # bar widths on the method page, relative to the larger of the two gaps
    top = max(before or 0, after or 0)
    stats["validation"]["bar_before_pct"] = max(5, round(before / top * 100)) if before and top else 0
    stats["validation"]["bar_after_pct"] = max(5, round(after / top * 100)) if after and top else 0
    stats["studies"] = {"cited": fmt_int(st.get("cited_in_rules")), "measured": fmt_date(st.get("measured"))}
    stats["has_dataset"] = bool(stats["dataset"]["races"] and stats["dataset"]["finisher_results"])
    v = stats["validation"]
    stats["has_validation"] = bool(v["gap_after"] and v["held_out_races"])
    return stats
