"""The result of a session done, said one way wherever it shows (owner, 25 Dec 2026: « il y a plein d'incohérence il faut
utiliser le dry un même module réutiliser »): the run's page (activity_detail.html), the day a follower opens in
Coaching (coaching_screen._done_block) and the short lines that lead there (Coaching's day, « + »'s panel).

`facts` writes each figure once, `brief` the short line, `chart` the drawing (its intervals when the athlete pressed
« lap », else its kilometres). partials/_session.html draws them; nothing else formats a run's distance, time or pace.
"""
from app.services import activity_laps
from app.services.activity_dedupe import sport_group
from app.services.viz import NNBSP, fr_int, fr_num

ON_FOOT = ("Run", "TrailRun", "VirtualRun", "Hike", "Walk")


def clock(seconds: float) -> str:
    """« 26'31" », « 1h02'05" »."""
    hours, rest = divmod(int(round(seconds)), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}h{minutes:02d}'{secs:02d}\"" if hours else f"{minutes}'{secs:02d}\""


def pace(speed: float | None, sport_type: str) -> tuple[str, str] | None:
    """(value, unit) of a speed in m/s, as the sport reads it: « 7:03 » « /km », « 22,1 » « km/h », « 2:05 » « /100m »."""
    if not speed or speed <= 0:
        return None
    if sport_group(sport_type) == "bike":  # every bike sport (gravel, VTT, e-bike…)
        return fr_num(speed * 3.6, 1), "km/h"
    metres = 100 if sport_type == "Swim" else 1000
    p = int(metres / speed + 1e-6)
    return f"{p // 60}:{p % 60:02d}", "/100m" if metres == 100 else "/km"


def facts(sport_type: str, *, distance: float | None, seconds: float, speed: float | None = None, dplus: float | None = None,
          dplus_aim: str | None = None, hr: float | None = None, hr_max: float | None = None, cadence: float | None = None,
          watts: float | None = None, calories: float | None = None) -> list[dict]:
    """[{label, value, unit, note}], only what was measured. `cadence` is per leg on foot, as Strava sends it and as every
    source is stored: both feet are counted here."""
    out: list[dict] = []

    def add(label: str, value: str, unit: str = "", note: str | None = None) -> None:
        out.append({"label": label, "value": value, "unit": unit, "note": note})

    if distance and distance > 0:  # a session without a distance (renforcement, mobilité) shows no « 0 km »
        add("Distance", fr_num(round(distance / 1000, 2)), "km")
    add("Durée", clock(seconds))
    if p := pace(speed, sport_type):
        add("Vitesse" if p[1] == "km/h" else "Allure", *p)
    if dplus and dplus >= 1:
        add("D+", fr_int(dplus), "m", f"visé {dplus_aim}" if dplus_aim else None)
    if hr:
        add("FC moyenne", str(int(round(hr))), "bpm")
    if hr_max:
        add("FC max", str(int(round(hr_max))), "bpm")
    if cadence:
        foot = sport_type in ON_FOOT
        add("Cadence", str(int(round(cadence * (2 if foot else 1)))), "pas/min" if foot else "tr/min")
    if watts:
        add("Puissance", str(int(round(watts))), "W")
    if calories:
        add("Calories", str(int(round(calories))), "kcal")
    return out


def brief(items: list[dict], said: bool = False) -> list[str]:
    """The short line's parts: the distance, the time, the pace. `said`: the time is already in what stands beside it
    (« Raccourcie · 27 min sur 45 min prévues »), it is not repeated."""
    keep = ("Distance", "Allure", "Vitesse") if said else ("Distance", "Durée", "Allure", "Vitesse")
    return [f["value"] + ("" if f["unit"].startswith("/") else NNBSP) * bool(f["unit"]) + f["unit"]
            for f in items if f["label"] in keep]


def chart(laps, sport_type: str, *, pieces: int = 1, distance: float | None = None, seconds: float | None = None) -> dict | None:
    """{figure, title, rows, km, mile}: the session drawn, one way for everyone (owner, 25 Dec 2026: « Pourquoi ce n'est
    pas graphique comme Stella le résultat de séance »). `figure` is None when no lap can be measured (its table stays).
    The kilometres are the watch's own: « garde l'auto lap s'il est activé », « mais ne le met pas s'il est désactivé »
    (owner, 25 Dec 2026). So never Strava's splits, which it computes for every run."""
    laps = [lap for lap in laps if isinstance(lap, dict)] if isinstance(laps, list) else []
    group = sport_group(sport_type)
    auto = activity_laps.auto_laps(laps, pieces)
    if len(laps) > 2 and not auto:
        return {"figure": activity_laps.lap_chart(laps, group), "title": "Intervalles", "rows": laps, "km": False,
                "mile": False}
    rows = laps if auto else []
    rows = [r for r in rows if activity_laps._n(r.get("distance"))]  # a last lap without a distance says nothing
    if len(rows) < 2:
        return None
    mile = activity_laps.by_mile(rows)
    title = "Vitesse par segment" if group == "bike" else "Par mile" if mile else "Par kilomètre"
    return {"figure": activity_laps.lap_chart(rows, group, km=(distance, seconds)), "title": title, "rows": rows,
            "km": True, "mile": mile}
