"""What training alone says, never recovery (v4.1, owner 2026-10-08), read from the activities, never a planned race:

- the single-run spike (spike_ids), a worded tag on the run's row in the list (Coaching › Liste), « plus longue
  que d'habitude »: a run > 10 % longer, on distance, than the longest of the 30 days before it, never a race nor
  an effort of 6 h or more (Frandsen 2025: 1.5–2.3× overuse injuries);
- « FC en footing » (footing), Santé's card: its runs are runs): one dot per flat easy run, its HR and
  speed from its km splits after the first 10 min within ± 2 % of grade when
  the athlete's runs have them (Vesterinen 2014; sante_training.comparable),
  its HR moved to the athlete's reference pace (one Theil–Sen slope over 12
  months), hot runs (≥ 25 °C felt, H: sante_training.is_hot) hollow and out of the normal; the normal is
  the median of the 28 days before ± 3 bpm (H; Nuuttila 2022's 3–4 bpm edge)
  with 3 runs at least (H); drawn only with ≥ 6 qualifying runs in the last 6
  weeks (H). « à surveiller » when the 2 latest runs, both in the last 14
  days, are each ≥ 3 bpm above the median of the runs of the 14 days before
  it (H; Nuuttila 2022: against the previous 2 weeks); for 21 days after an
  ultra (sante_training.after_ultra, H) the same runs are annotated « après
  ultra » instead, the fold left closed (Chambers 1998, n = 8: HR at fixed
  speeds higher to day 25 after 90 km). One model (sante_training.easy_model
  / easy_watch), shared with Santé's « FC en footing » tile, which prints the
  bpm: here the line says it in words. HR alone is « not a clear marker of
  fatigue » (Buchheit 2014): never « fatigue ».
"""
import logging
from datetime import date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import sante_training as st
from app.services import viz
from app.services.viz import MOIS_L, num

logger = logging.getLogger(__name__)

SPIKE, SPIKE_DAYS = 1.10, 30  # Frandsen 2025
FORM_DAYS = 120
EASY_DAYS = 182  # the dots of 6 months
# « FC en footing » leads with a number and a word (owner, 2026-11-07: « FC à allure comparable, je comprends pas
# trop »): the normal of the last 4 weeks (today included) and its change since the chart's first normal, the line
# the chart draws (owner, 2026-11-19: « le graphique de forme n'est pas très clair » — the word said 8 weeks while
# the chart showed 6 months), named by Nuuttila 2022's 3–4 bpm edge: lower is « en progrès », higher « en hausse ».
TREND_MIN_DAYS = 28  # (H) a change is said only over 4 weeks at least of the line
TREND_BPM = st.EASY_BPM
EASY_HELP = ("Chaque point est un footing sur du plat, sa FC ramenée à {pace} pour comparer tes sorties entre elles. "
             "La ligne suit ta FC habituelle (médiane de 4 semaines) ; en tête, sa valeur aujourd’hui et son évolution "
             "depuis le début du graphique. Si elle baisse, ton cœur travaille moins pour la même allure : ta forme "
             "progresse. Une hausse sur plusieurs sorties "
             "peut venir de la fatigue, de la chaleur ou d’une maladie.")
FLAG_LINE = "Tes 2 dernières sorties faciles : cœur plus haut que d'habitude, à la même allure."
AFTER_ULTRA = "après ultra"  # the fold's note instead of « à surveiller », 21 days after an ultra (H)
SPIKE_TAG = "plus longue que d'habitude"  # the list row's tag of a single-run spike (v4.3)


# ── the list's spikes ───────────────────────────────────────────────────────

def is_race(s: st.Session) -> bool:
    """A race, from the activity alone: marked so on Strava, or an effort of 6
    h or more (sante_training.effort_of: an ultra, planned in the app or not)."""
    return s.workout_type == 1 or bool((e := st.effort_of(s)) and e.big)


def spikes(sessions: list[st.Session], since: date) -> list[tuple[st.Session, float]]:
    """Runs since `since` more than 10 % longer (distance) than the longest
    run of the 30 days before each, races excluded (Frandsen 2025)."""
    runs = sorted((s for s in sessions if s.sport in st.RUNS and s.km > 0), key=lambda s: s.start)
    first = min((s.day for s in sessions), default=None)
    out = []
    for s in runs:
        if s.day < since or is_race(s) or (s.day - first).days < SPIKE_DAYS:
            continue  # a race, or a run without 30 days of history before it (H): nothing to compare with
        before = [x.km for x in runs if s.day - timedelta(days=SPIKE_DAYS) <= x.day < s.day]
        if before and s.km > SPIKE * max(before):
            out.append((s, s.km / max(before)))
    return out


async def spike_ids(db: AsyncSession, user_id: int, since: date, now: datetime | None = None,
                    zone=None, *, today: date | None = None, sessions: list[st.Session] | None = None) -> set[int]:
    """The activities of the list (since `since`) that are a single-run spike (spikes): their rows say « plus
    longue que d'habitude » (v4.3: no ▲ on the chart any more). Never fails the list. `zone`:
    sante_training.athlete_clock's, when the caller read it."""
    try:
        zone = zone if zone is not None else await st.athlete_clock(db, user_id)
        today = today if today is not None else await st.athlete_today(db, user_id, now, zone=zone)
        sessions = sessions if sessions is not None else await st.load_sessions(db, user_id, today, zone=zone)
        return {s.id for s, _ in spikes(sessions, since)}
    except Exception:
        logger.exception("Activités › spikes failed for user %d", user_id)
        return set()


# ── A2 FC en footing ────────────────────────────────────────────────────────

def easy_trend(line: list[tuple[date, float | None]]) -> dict | None:
    """The chart's headline, read off its own line [(day, normal | None)]: {value: « 142 bpm » (today's normal),
    word: « en progrès » | « stable » | « en hausse » | None, line: « −6 bpm depuis mai · en progrès » (« ces 4
    dernières semaines » when the line is younger than TREND_MIN_DAYS), status: the same (None without a change to
    say), aria}. None without a normal today (under 3 cool runs in the last 4 weeks)."""
    drawn = [(d, v) for d, v in line if v is not None]
    if not drawn or drawn[-1][0] != line[-1][0]:
        return None
    (first_day, first), (last_day, now) = drawn[0], drawn[-1]
    value = num(now, 0, "bpm")
    if (last_day - first_day).days < TREND_MIN_DAYS:
        return {"value": value, "word": None, "line": "ces 4 dernières semaines", "status": None,
                "aria": f"ta FC habituelle de ces 4 dernières semaines : {num(now)} battements par minute"}
    delta = round(now - first)
    word = "en progrès" if delta <= -TREND_BPM else "en hausse" if delta >= TREND_BPM else "stable"
    since = f"depuis {MOIS_L[first_day.month - 1]}"
    line_text = f"{'+' if delta > 0 else ''}{num(delta, 0, 'bpm')} {since} · {word}" if delta else f"stable {since}"
    return {"value": value, "word": word, "line": line_text, "status": line_text,
            "aria": (f"ta FC habituelle de ces 4 dernières semaines : {num(now)} battements par minute, "
                     f"{line_text.replace(' · ', ', ')}")}


def footing(sessions: list[st.Session], today: date, peak: float | None) -> dict | None:
    """The dots of 6 months, small and faint, under the line of the rolling normal (the 4 weeks up to each day:
    sante_training.easy_model, the model Santé's « FC en footing » tile reads too; owner, 2026-11-19: the line is what
    the eye follows, the band it replaced blurred it); « à surveiller »
    is sante_training.easy_watch. Its number (the bpm over the normal) is
    printed once, on Santé's tile: the line here says it in words."""
    model = st.easy_model(sessions, today, peak)
    if not st.line_ok(model, today):  # ≥ 6 qualifying runs in 6 weeks (H, evidence row 16)
        return None
    shown = [s for s in model["runs"] if s.day > today - timedelta(days=EASY_DAYS)]
    if not shown:
        return None
    value, centre = model["value"], model["centre"]
    lo = today - timedelta(days=EASY_DAYS - 1)
    days = [lo + timedelta(days=i) for i in range(EASY_DAYS)]
    normal = [centre(d + timedelta(days=1)) for d in days]  # each day's normal, that day's runs included
    points = []
    for s in shown:
        m = centre(s.day)
        points.append({"day": s.day, "value": value[s.id], "hot": st.is_hot(s),
                       "label": f"d'habitude {num(m - st.EASY_BPM)}–{num(m + st.EASY_BPM)}" if m is not None else "",
                       "href": {"href": f"/activity/{s.id}", "label": "Ouvrir la sortie"}})
    # drawn smoothed over 7 days (a median of whole bpm moves in steps the eye reads as noise); the headline keeps
    # the normal itself
    drawn = []
    for i in range(len(normal)):
        near = [v for v in normal[max(0, i - 3):i + 4] if v is not None]
        drawn.append(sum(near) / len(near) if normal[i] is not None and near else None)
    c = viz.dots(days, points, line=drawn, min_span=10)
    watch = st.easy_watch(model, today)
    flagged = bool(watch and watch["flag"])
    # for 21 days after an ultra a raised easy-pace HR is « après ultra », never flagged (Chambers 1998, H)
    ultra = flagged and st.after_ultra(st.efforts(sessions), watch["deltas"][-1][0]) is not None
    flagged = flagged and not ultra
    mins, secs = divmod(model["pace"], 60)
    line = FLAG_LINE if flagged else f"{FLAG_LINE[:-1]}, {AFTER_ULTRA}." if ultra else None
    pace = f"{mins}:{secs:02d}/km"
    trend = easy_trend(list(zip(days, normal)))
    c.update(flagged=flagged, after_ultra=ultra, pace=pace, line=line, trend=trend, help=EASY_HELP.format(pace=pace),
             summary=(f"FC en footing sur 6 mois, ramenée à {mins}:{secs:02d} par kilomètre : {len(points)} sortie"
                      f"{'s' if len(points) > 1 else ''} facile{'s' if len(points) > 1 else ''}"))
    # its number is printed once: Santé › Forme rests on it (sante.py); Activités keeps its latest run and says the
    # word on its fold
    return c
