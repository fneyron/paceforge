"""Forces et faiblesses: the runner's profile, read from their own runs (docs/forces-faiblesses.md).

The determinants of endurance performance are a ceiling (V̇O2max), the share of it held (the threshold, here the
critical speed) and economy (Joyner & Coyle 2008), plus how well they hold over hours, « durability » (Maunder 2021;
Jones 2024). PaceForge measures some of them from training data, never V̇O2max nor economy (a laboratory's). Each
quality is placed against a published reference — the same one for every athlete, the reference's population is
said — and only when the data the reference needs are there: else « pas encore mesuré », never a guess.

- the critical speed (coaching_pace, Smyth & Muniz-Pumares 2020) is the athlete's own anchor, not rated;
- the speed above the threshold: D′ against the recreational marathoners of the same paper, those of the athlete's sex
  when they said it (Réglages › Profil);
- durability: the heart-rate/speed decoupling between the start and the end of the long runs, read as Smyth 2022 read
  it in the marathon;
- the training habit: coaching_plan.read_level (12 weeks), whose sources are in docs/coaching.md;
- the blood lactate thresholds: measured only by a test (Santé › Tests lactate), shown, never inferred.
Every constant marked (H) is PaceForge's, not a study's.
"""
import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.services import coaching_pace as pace
from app.services import coaching_plan as cp
from app.services import sante_training as st
from app.services import viz

FORCE, MOYENNE, FAIBLESSE = "force", "moyenne", "faiblesse"

# ── D′: the distance that can be run above CS (Smyth & Muniz-Pumares 2020, recreational marathoners, best model):
# men 133 ± 37 m, women 144 ± 41 m: a strength above the mean + 1 SD, a weakness under the mean − 1 SD (H), those of the
# athlete's sex; the sex unsaid, above both means + 1 SD and under both means − 1 SD. From training data D′ is far
# less reliable than CS (CV 14.6 % against 0.7 %, theirs).
D_PRIME = {"M": (133 - 37, 133 + 37), "F": (144 - 41, 144 + 41)}  # (low, high) m: 96–170, 103–185
D_PRIME_LOW = 133 - 37  # 96 m, the sex unsaid
D_PRIME_HIGH = 144 + 41  # 185 m, the sex unsaid

# ── durability (Smyth 2022, 82,303 marathons): decoupling = (%HRmax / %CS) of the end over that of the start; its
# onset is a rise past 1.025, and the third of runners under 1.1 ran faster (88 % of CS against 82 % for ≥ 1.2).
ONSET = 1.025  # theirs: no decoupling (a strength)
HIGH = 1.10  # theirs: past the « low » group (a weakness)
LONG_MIN = 90  # (H) a long run: 90 min or more of moving time
WINDOW_DAYS = 16 * 7  # (H) the critical speed's window (coaching_pace.WINDOW_DAYS)
LAST_RUNS = 5  # (H) the long runs read, the most recent
MIN_RUNS = 3  # (H) fewer: not measured
SKIP_MIN = 10  # the first 10 min left out (sante_training.STEADY_AFTER_MIN: HR still rising)
FLAT_GRADE = 0.02  # km splits within ± 2 % (sante_training.FLAT_GRADE)
PART_MIN_KM = 2.0  # (H) each third holds 2 km of flat splits at least
SPLIT_MIN_KM = 0.5  # (H) a shorter split (the last one, a lap) is left out


@dataclass(frozen=True)
class Quality:
    key: str
    name: str
    verdict: str | None  # FORCE, MOYENNE, FAIBLESSE; None: not measured yet
    value: str = ""  # what was measured, in words
    reference: str = ""  # the published reference it is placed against
    missing: str = ""  # without a verdict: what it needs


@dataclass
class Profile:
    critical: pace.Critical | None
    qualities: list[Quality] = field(default_factory=list)

    @property
    def measured(self) -> bool:
        """At least one quality placed (a verdict): else Santé shows no panel."""
        return any(q.verdict is not None for q in self.qualities)

    def of(self, verdict: str | None) -> list[Quality]:
        return [q for q in self.qualities if q.verdict == verdict]


def pace_label(speed: float) -> str:
    """m/s → « 4:21/km »."""
    m, s = divmod(round(1000 / speed), 60)
    return f"{m}:{s:02d}/km"


def _num(x: float, digits: int = 0) -> str:
    return f"{x:.{digits}f}".replace(".", ",")


# ── the qualities ───────────────────────────────────────────────────────────

def speed_reserve(critical: pace.Critical | None, sex: str | None = None) -> Quality:
    """D′ against the recreational marathoners of Smyth & Muniz-Pumares 2020 (those of `sex`, « F » or « M », when
    known)."""
    name = "Vitesse au-dessus du seuil"
    reference = ("D′, la distance courue au-dessus de ta vitesse critique. Marathoniens amateurs : 133 ± 37 m "
                 "(hommes), 144 ± 41 m (femmes) (Smyth et Muniz-Pumares 2020). Peu fiable depuis l’entraînement : "
                 "à confirmer.")
    if critical is None:
        return Quality("vitesse", name, None, reference=reference, missing=(
            f"{pace.MIN_RUNS} sorties en {pace.WINDOW_DAYS // 7} semaines, avec des efforts rapides de 400 m à 5 km."))
    d = critical.d_prime
    low, high = D_PRIME.get(sex or "", (D_PRIME_LOW, D_PRIME_HIGH))
    verdict = FORCE if d > high else FAIBLESSE if d < low else MOYENNE
    return Quality("vitesse", name, verdict, f"D′ {round(d)} m", reference)


def decoupling(splits) -> float | None:
    """(HR / speed) of the last third over that of the first third of a run's flat km splits after its first
    SKIP_MIN minutes — Smyth 2022's ratio of %HRmax / %CS, whose constants cancel out. None without two thirds of
    PART_MIN_KM each."""
    kept, elapsed = [], 0.0
    for minutes, km, hr, grade in splits or ():
        start, elapsed = elapsed, elapsed + minutes
        if start < SKIP_MIN or hr is None or km < SPLIT_MIN_KM or minutes <= 0 \
                or (grade is not None and abs(grade) > FLAT_GRADE):
            continue
        kept.append((minutes, km, hr))
    total = sum(m for m, _, _ in kept)
    if total <= 0:
        return None
    first, last, t = [], [], 0.0
    for m, km, hr in kept:
        middle, t = t + m / 2, t + m
        if middle <= total / 3:
            first.append((m, km, hr))
        elif middle >= 2 * total / 3:
            last.append((m, km, hr))

    def cost(part):
        minutes, km = sum(p[0] for p in part), sum(p[1] for p in part)
        if km < PART_MIN_KM:
            return None
        hr = sum(p[0] * p[2] for p in part) / minutes
        return hr / (km / minutes)

    a, b = cost(first), cost(last)
    return None if a is None or b is None else b / a


def long_runs(sessions, today: date) -> list:
    """The long runs of the window, the most recent first: outdoor runs of LONG_MIN minutes or more, not hot (heat
    raises HR at a given speed, Racinais 2015; sante_training.is_hot)."""
    since = today - timedelta(days=WINDOW_DAYS)
    return sorted((s for s in sessions if s.sport in st.RUNS and s.minutes >= LONG_MIN and since < s.day <= today
                   and s.hr and not s.indoor and not st.is_hot(s)), key=lambda s: s.start, reverse=True)


def durability(runs) -> Quality:
    """The median decoupling of the LAST_RUNS most recent long runs that can be read (`runs`: long_runs, splits
    read)."""
    name = "Endurance sur la durée"
    reference = ("Dérive de ta FC par rapport à ton allure entre le début et la fin de tes sorties longues. "
                 "Marathon (Smyth 2022, 82 303 coureurs) : sous 1,025, pas de décrochage ; à 1,10 et plus, "
                 "moins durable que le tiers le plus résistant, qui courait plus vite.")
    ratios = [r for r in (decoupling(getattr(s, "splits", None)) for s in runs) if r is not None][:LAST_RUNS]
    if len(ratios) < MIN_RUNS:
        return Quality("durabilite", name, None, reference=reference, missing=(
            f"{MIN_RUNS} sorties longues de {LONG_MIN} min ou plus en {WINDOW_DAYS // 7} semaines, "
            f"avec FC et temps au kilomètre, sur le plat ({len(ratios)} pour l’instant)."))
    ratio = statistics.median(ratios)
    verdict = FORCE if ratio < ONSET else FAIBLESSE if ratio >= HIGH else MOYENNE
    return Quality("durabilite", name, verdict, f"Dérive {_num(ratio, 2)} sur {len(ratios)} sorties", reference)


def habit(level: cp.Level | None) -> Quality:
    """The training habit of the last 12 weeks (coaching_plan.read_level, docs/coaching.md › « Le niveau »)."""
    name = "Régularité"
    reference = ("Tes 12 dernières semaines : semaines courues, sorties par semaine, volume médian, plus longue "
                 "sortie. Les débutants se blessent deux fois plus par heure de course (Videbæk 2015).")
    if level is None or not level.history:
        return Quality("regularite", name, None, reference=reference,
                       missing="Des sorties enregistrées sur les 12 dernières semaines.")
    verdict = {cp.DEBUTANT: FAIBLESSE, cp.ENTRAINE: FORCE}.get(level.level, MOYENNE)
    h, m = divmod(level.median, 60)
    value = f"{level.weeks} semaines courues sur {cp.LEVEL_WEEKS}"
    return Quality("regularite", name, verdict, value + (f", {h}h{m:02d} par semaine" if level.median else ""),
                   reference)


def lactate(tests: int, last: date | None) -> Quality:
    """The blood lactate thresholds: a test's, never a verdict (S1 and S2 are on Santé's « Seuils lactate » panel)."""
    reference = "Mesurés au lactate capillaire, palier par palier."
    if not tests or last is None:
        return Quality("lactate", "Seuils au lactate", None, reference=reference,
                       missing="Un test au lactate (Santé › Seuils lactate).")
    return Quality("lactate", "Seuils au lactate", None, f"Dernier test le {viz.d_full(last)}", reference)


def build(critical, runs, level, tests: int = 0, last_test: date | None = None, sex: str | None = None) -> Profile:
    return Profile(critical, [speed_reserve(critical, sex), durability(runs), habit(level), lactate(tests, last_test)])


# ── the loader ──────────────────────────────────────────────────────────────

async def for_athlete(db, user_id: int) -> Profile:
    from sqlalchemy import func, select

    from app.models.lactate import LactateTest

    today = await st.athlete_today(db, user_id)
    sessions = await st.load_sessions(db, user_id, today)
    longs = long_runs(sessions, today)
    await st.load_hr_segments(db, user_id, longs, today - timedelta(days=WINDOW_DAYS))
    # the level as Coaching reads it: every run of the family (treadmill included), and the sessions ticked « Fait »
    from app.services import coaching as co

    plan = await co.get_plan(db, user_id)
    history = co.history([s for s in sessions if co.is_run(s)], await co.sessions_of(db, plan) if plan else [])
    level = cp.read_level(history, today, 0) if history else None
    critical = await pace.for_athlete(db, user_id, today)
    tests, last = (await db.execute(select(func.count(LactateTest.id), func.max(LactateTest.tested_on))
                                    .where(LactateTest.user_id == user_id, LactateTest.mode != "power"))).one()
    from app.models.user import User

    user = await db.get(User, user_id)
    return build(critical, longs, level, tests or 0, last, getattr(user, "sex", None))
