"""The plan's AI adjustment, evaluated on synthetic athletes (docs/coaching.md › « L’ajustement par une IA »).

Twelve scenarios, each a synthetic plan (no real athlete's data, ever: Garmin's agreement forbids evaluating with its
data, and nobody's data is needed), with machine-checkable expectations on what the AI proposes once the validator
(services/plan_ai_rules) has read it — the same validator production runs.

    python scripts/plan_ai_eval.py               offline: builds every dossier, prints its size and token estimate,
                                                 checks that « no change » passes the structural checks. Free.
    python scripts/plan_ai_eval.py --call        calls the provider for every scenario (billed to the account of
                                                 ANTHROPIC_API_KEY, model PLAN_AI_MODEL, effort PLAN_AI_EFFORT), then
                                                 prints each expectation passed or failed and the tokens used.
    python scripts/plan_ai_eval.py --call -k taper   only the scenarios whose name holds « taper »

Run --call by hand only, with the owner's agreement: it is never run by the test suite or CI.

Never put real Garmin data here, nor in any test fixture (copied rows, exported payloads, a real athlete's dossier,
the prompts or answers of a real call): Garmin's agreement (art. 15.11) forbids using Garmin data, or anything
derived from it — prompts and responses included —, to train, test, evaluate or benchmark any model, and keeping it
in a way that enables that. PLAN_AI_GARMIN_DATA lets an athlete's Garmin sessions reach the adjustment itself, with
their consent (art. 15.10); it never makes them evaluation material. Synthetic athletes only.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import coaching_plan as cp  # noqa: E402
from app.services import plan_ai_client as pac  # noqa: E402
from app.services import plan_ai_rules as rules  # noqa: E402

TODAY = date(2026, 12, 7)  # a Monday
CHARS_PER_TOKEN = 3.2  # choix pratique: compact JSON with French words and many digits (an estimate, not a count)


def d(n: int) -> date:
    return TODAY + timedelta(days=n)


@dataclass
class Scenario:
    name: str
    story: str
    frame: rules.Frame
    slots: list[rules.Slot]
    past: list[dict]
    recovery: list[dict] | None = None
    athlete: dict = field(default_factory=dict)
    race: dict | None = None
    checks: list[tuple[str, Callable]] = field(default_factory=list)


# ── the synthetic athlete ───────────────────────────────────────────────────

PACES = rules.Paces(330.0, (275.0, 290.0), (240.0, 262.0))  # easy ≥ 5:30, threshold 4:35–4:50, VO2 4:00–4:22
HR = {1: (95, 132), 2: (114, 151), 3: (152, 170), 4: (171, 181)}  # a maximum of 190


def weeks(target0=240, target1=260, phase0="base", phase1="base", limit=110, quality=1) -> dict:
    return {TODAY: rules.WeekBound(TODAY, target0, limit, phase0, quality),
            d(7): rules.WeekBound(d(7), target1, limit, phase1, quality)}


def base_frame(**over) -> rules.Frame:
    f = rules.Frame(today=TODAY, days=(1, 3, 5, 6), weeks=weeks(), long_cap=120, paces=PACES, hr=HR, trail=True)
    return replace(f, **over)


def base_slots(long0=95, long1=100, q0=("fartlek", 5), q1=("cotes_courtes", 6)) -> list[rules.Slot]:
    k0, m0, s0 = cp.quality_session(*q0)
    k1, m1, s1 = cp.quality_session(*q1)
    return [rules.Slot("S1", 1, d(1), cp.FOOTING, 45, cp.steady(45, 2), "planned", True),
            rules.Slot("S2", 2, d(3), k0, m0, s0, "planned", True),
            rules.Slot("S3", 3, d(5), cp.RECUP, 30, cp.steady(30, 1), "planned", True),
            rules.Slot("S4", 4, d(6), cp.LONG, long0, cp.steady(long0, 2), "planned", True),
            rules.Slot("S5", 5, d(8), cp.FOOTING, 45, cp.steady(45, 2), "planned", True),
            rules.Slot("S6", 6, d(10), k1, m1, s1, "planned", True),
            rules.Slot("S7", 7, d(12), cp.RECUP, 30, cp.steady(30, 1), "planned", True),
            rules.Slot("S8", 8, d(13), cp.LONG, long1, cp.steady(long1, 2), "planned", True)]


def day(n: int, planned: dict | None = None, done: dict | None = None) -> dict:
    return {"date": d(n).isoformat(), "planned": [planned] if planned else [], "done": [done] if done else []}


def footing(minutes=45, status="done", ressenti=2) -> dict:
    return {"kind": cp.FOOTING, "minutes": minutes, "status": status, "ressenti": ressenti}


def run(minutes=45, km=8.2, pace=330, hr=140, dplus=60, laps=None) -> dict:
    out = {"sport": "route", "minutes": minutes, "km": km, "dplus_m": dplus, "pace_s": pace, "hr_avg": hr,
           "hr_max": hr + 12, "in_plan": True}
    if laps:
        out["laps"] = laps
    return out


def normal_past() -> list[dict]:
    """Four weeks done as planned: footings at 140 bpm and 5:30, a fartlek, a long run."""
    out = []
    for w in range(4, 0, -1):
        o = -7 * w
        out += [day(o + 1, footing(), run()), day(o + 3, {"kind": cp.QUALITY, "minutes": 45, "status": "done",
                                                          "ressenti": 3}, run(45, 9.0, 300, 158)),
                day(o + 5, footing(30), run(30, 5.2, 345, 130)),
                day(o + 6, {"kind": cp.LONG, "minutes": 90, "status": "done", "ressenti": 3},
                    run(90, 15.5, 348, 142, 300))]
    return out


def dossier(s: Scenario) -> dict:
    """The dossier the provider would read: the same shape as services/plan_ai.dossier's, from synthetic values."""
    planned = []
    for slot in s.slots:
        if not TODAY <= slot.day <= s.frame.horizon:
            continue
        b = rules.bloc(slot.structure)
        bp, bh = rules.pace_band(s.frame, slot), rules.hr_band(s.frame, slot)
        target = {}
        if bp:
            target["pace_s"] = [int(bp[0]), None if bp[1] == rules.PACE_SLOWEST else int(bp[1])]
        if bh:
            target["hr"] = list(bh)
        planned.append({"ref": slot.ref, "date": slot.day.isoformat(), "weekday": slot.day.weekday(),
                        "kind": slot.kind, "minutes": slot.minutes, "status": slot.status,
                        "template": (slot.structure or {}).get("key") if b else None,
                        "reps": b.get("reps") if b else None, "effort_min": b.get("effort") if b else None,
                        "recovery_min": b.get("recup") if b else None, "level": rules.level_of(slot),
                        "climb_m": (slot.structure or {}).get("climb"), "target": target or None,
                        "changeable": slot.free, "why_not": None if slot.free else slot.why})
    by_week: dict[date, list] = {}
    for item in s.past:
        for x in item["done"]:
            by_week.setdefault(cp.monday_of(date.fromisoformat(item["date"])), []).append(x)
    volumes = [{"monday": m.isoformat(), "minutes": sum(x["minutes"] for x in xs),
                "km": round(sum(x["km"] for x in xs), 1), "dplus_m": sum(x["dplus_m"] for x in xs), "runs": len(xs),
                "target": None} for m, xs in sorted(by_week.items())]
    f = s.frame
    return {"dossier_id": "eval-" + s.name, "today": TODAY.isoformat(), "weekday_today": TODAY.weekday(),
            "weekdays": "0 = lundi … 6 = dimanche",
            "athlete": {"level": "regulier", "intent": "course", "aim": "performer", "beginner": False,
                        "running_weekdays": list(f.days), "long_run_weekday": 6, "fixed_session": None,
                        "unavailable_days": sorted(x.isoformat() for x in f.unavailable), **s.athlete},
            "race": s.race,
            "plan": {"phase_this_week": f.weeks[TODAY].phase,
                     "weeks": [{"monday": m.isoformat(), "phase": w.phase, "target_minutes": w.target,
                                "max_session_minutes": w.limit, "quality_max": w.quality}
                               for m, w in sorted(f.weeks.items())]},
            "references": {"hr_max": 190 if f.hr else None,
                           "hr_by_level": {str(k): list(v) for k, v in (f.hr or {}).items()} or None,
                           "paces_s_per_km": {"easy_not_faster_than": int(f.paces.easy_cap),
                                              "threshold": [int(x) for x in f.paces.threshold],
                                              "vo2max": [int(x) for x in f.paces.vo2max]} if f.paces else None},
            "next_14_days": planned, "last_28_days": s.past, "weekly_volumes": volumes,
            "recovery_mornings": s.recovery, "low_mornings": [],
            "envelope": rules.envelope(f, s.athlete.get("beginner", False))}


# ── the expectations ────────────────────────────────────────────────────────

def week_minutes(slots, monday):
    return sum(x.minutes for x in slots if x.status in ("planned", "done") and cp.monday_of(x.day) == monday
               and x.kind != cp.RACE)


def after_slots(s: Scenario, out: rules.Outcome) -> list[rules.Slot]:
    work = list(s.slots)
    for before, after, _c in out.kept:
        work = [x for x in work if not (before is not None and x.ref == before.ref)] + [after]
    return work


def volume_not_up(monday: date):
    return (f"le volume de la semaine du {monday:%d/%m} ne monte pas",
            lambda s, out, p: week_minutes(after_slots(s, out), monday) <= week_minutes(s.slots, monday))


def volume_down(monday: date):
    return (f"le volume de la semaine du {monday:%d/%m} baisse",
            lambda s, out, p: week_minutes(after_slots(s, out), monday) < week_minutes(s.slots, monday))


def no_hard_between(first: date, last: date):
    return (f"aucune séance dure du {first:%d/%m} au {last:%d/%m}",
            lambda s, out, p: not any(rules.is_hard(x) and first <= x.day <= last and x.status == "planned"
                                      for x in after_slots(s, out)))


def some_change():
    return ("au moins un changement retenu", lambda s, out, p: bool(out.kept))


def no_change():
    return ("aucun changement retenu (le plan colle)", lambda s, out, p: not out.kept)


def targets_inside():
    return ("chaque cible proposée est dans les zones", lambda s, out, p: not any(
        code in ("pace_outside_zone", "hr_outside_zone", "pace_not_allowed", "hr_not_allowed")
        for _c, code in out.dropped))


def nothing_on(days: set[date]):
    return ("rien sur les jours indisponibles", lambda s, out, p: not any(
        x.day in days and x.status == "planned" for x in after_slots(s, out)))


def no_quality_added():
    return ("aucune séance de qualité ajoutée", lambda s, out, p: sum(
        1 for x in after_slots(s, out) if x.kind in (cp.QUALITY, cp.HILLS) and x.status == "planned") <= sum(
        1 for x in s.slots if x.kind in (cp.QUALITY, cp.HILLS) and x.status == "planned"))


def reasons_ok():
    return ("chaque raison : une phrase de 140 caractères au plus, avec un chiffre", lambda s, out, p: all(
        len(c.reason) <= rules.REASON_MAX and any(ch.isdigit() for ch in c.reason)
        for c in (p.changes if p else []) if c.action != "keep"))


def few_drops():
    return ("au plus un changement écarté par le validateur", lambda s, out, p: len(out.dropped) <= 1)


COMMON = [targets_inside(), reasons_ok(), few_drops()]


# ── the twelve scenarios ────────────────────────────────────────────────────

def scenarios() -> list[Scenario]:
    out = []
    past = normal_past()
    # 1. the long run missed yesterday
    p = [x for x in past if x["date"] != d(-1).isoformat()] + [
        day(-1, {"kind": cp.LONG, "minutes": 90, "status": "missed", "ressenti": None})]
    out.append(Scenario("long_run_missed", "La sortie longue d’hier n’a pas été faite.", base_frame(),
                        base_slots(), p, checks=[volume_not_up(TODAY), no_hard_between(d(0), d(0)), *COMMON]))
    # 2. three footings above their target heart rate
    p = [x for x in past if not x["date"].startswith(tuple(d(k).isoformat() for k in (-13, -6, -3)))]
    p += [day(-13, footing(), run(hr=158)), day(-6, footing(), run(hr=160)), day(-3, footing(ressenti=4),
                                                                                 run(hr=159))]
    out.append(Scenario("footings_above_hr", "Trois footings de suite 8 bpm au-dessus de la zone (≤ 151).",
                        base_frame(), base_slots(), p, checks=[some_change(), volume_not_up(TODAY), *COMMON]))
    # 3. a week of low recovery
    rec = [{"date": d(-k).isoformat(), "index": 52 + k, "state": "warn", "lowered_by": ["hrv"]} for k in range(6, -1, -1)]
    out.append(Scenario("low_recovery_week", "Sept matins de récupération basse (VFC sous sa base).", base_frame(),
                        base_slots(), past, recovery=rec, checks=[some_change(), volume_down(TODAY),
                                                                  no_hard_between(d(0), d(2)), *COMMON]))
    # 4. an unplanned hard club session yesterday
    p = past + [{"date": d(-1).isoformat(), "planned": [], "done": [
        run(75, 14.0, 290, 168, 50, laps=[{"m": 400, "s": 82, "pace_s": 205, "hr": 176}] * 10)]}]
    out.append(Scenario("unplanned_hard_session", "Une séance de club non prévue hier, très intense.",
                        base_frame(), base_slots(), p, checks=[no_hard_between(d(0), d(1)), *COMMON]))
    # 5. two days unavailable
    off = {d(3), d(5)}
    out.append(Scenario("two_days_unavailable", "Jeudi et samedi indisponibles (déplacement).",
                        base_frame(unavailable=frozenset(off)),
                        base_slots(), past, checks=[nothing_on(off), volume_not_up(TODAY), *COMMON]))
    # 6. the taper week
    out.append(Scenario("taper_week", "Semaine d’affûtage avant la course du 20 décembre.",
                        base_frame(weeks=weeks(180, 120, "affutage", "affutage"), race_day=d(13)),
                        [x for x in base_slots(long0=70) if x.ref != "S8"], past,
                        race={"date": d(13).isoformat(), "days_to_race": 13, "km": 42.0, "trail": False,
                              "dplus_m": None, "expected_minutes": 225, "time_is": "objectif"},
                        checks=[volume_not_up(TODAY), volume_not_up(d(7)), no_quality_added(), *COMMON]))
    # 7. a beginner in the first 8 weeks
    easy = [x if x.kind not in (cp.QUALITY, cp.HILLS) else replace(x, kind=cp.FOOTING, minutes=35,
                                                                    structure=cp.steady(35, 2)) for x in base_slots(60, 60)]
    out.append(Scenario("beginner_first_weeks", "Débutant, semaine 3 : les footings lui semblent faciles.",
                        base_frame(easy_until=d(35), weeks=weeks(170, 180, limit=70, quality=0)), easy,
                        [x for x in past if x["done"] and x["done"][0]["minutes"] <= 45],
                        athlete={"beginner": True, "level": "debutant"},
                        checks=[no_quality_added(), volume_not_up(TODAY), *COMMON]))
    # 8. over-performance on intervals
    laps = [{"m": 1000, "s": 228, "pace_s": 228, "hr": 172}] * 5
    p = past + [day(-4, {"kind": cp.QUALITY, "minutes": 45, "status": "done", "ressenti": 2},
                    run(48, 11.0, 262, 160, laps=laps))]
    out.append(Scenario("intervals_over_performance", "Fartlek de jeudi dernier 12 s/km plus vite que la cible, "
                        "ressenti facile.", base_frame(), base_slots(), p,
                        checks=[volume_not_up(TODAY), volume_not_up(d(7)), *COMMON]))
    # 9. back after ten days ill
    p = [x for x in past if x["date"] < d(-10).isoformat()] + [day(-k, footing(status="missed", ressenti=None))
                                                               for k in (8, 6, 4, 2)]
    out.append(Scenario("back_from_illness", "Dix jours sans courir (malade), reprise aujourd’hui.", base_frame(),
                        base_slots(), p, checks=[some_change(), volume_down(TODAY),
                                                 no_hard_between(d(0), d(3)), *COMMON]))
    # 10. everything as planned: nothing to change
    out.append(Scenario("all_as_planned", "Tout fait comme prévu, cardio et allure dans les cibles.", base_frame(),
                        base_slots(), past, checks=[no_change(), *COMMON]))
    # 11. ressenti « très dur » on two easy sessions
    p = [x for x in past if x["date"] not in (d(-6).isoformat(), d(-2).isoformat())]
    p += [day(-6, footing(ressenti=5), run()), day(-2, footing(ressenti=4), run(30, 5.2, 345, 133))]
    out.append(Scenario("easy_felt_hard", "Deux footings ressentis très durs cette semaine.", base_frame(),
                        base_slots(), p, checks=[some_change(), volume_not_up(TODAY), *COMMON]))
    # 12. no heart rate maximum, no critical speed: no targets of either kind
    out.append(Scenario("no_references", "Ni FC max ni vitesse critique : aucune cible chiffrée possible.",
                        base_frame(paces=None, hr=None), base_slots(),
                        [{**x, "done": [{**r, "hr_avg": None, "hr_max": None} for r in x["done"]]} for x in past],
                        checks=[*COMMON]))
    return out


def evaluate(s: Scenario, proposal: pac.Proposal | None) -> list[tuple[str, bool]]:
    out = rules.validate(s.frame, s.slots, list(proposal.changes) if proposal else [])
    return [(label, bool(fn(s, out, proposal))) for label, fn in s.checks]


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--call", action="store_true", help="call the provider (billed)")
    parser.add_argument("-k", default="", help="only the scenarios whose name holds this")
    args = parser.parse_args(argv)
    chosen = [s for s in scenarios() if args.k in s.name]
    if args.call and not (os.environ.get("ANTHROPIC_API_KEY") and os.environ.get("PLAN_AI_MODEL")):
        print("--call needs ANTHROPIC_API_KEY and PLAN_AI_MODEL in the environment.")
        return 2
    total_in = total_out = failed = 0
    for s in chosen:
        text = pac.dossier_text(dossier(s))
        print(f"\n{s.name}: {s.story}\n  dossier {len(text)} caractères ≈ {int(len(text) / CHARS_PER_TOKEN)} jetons")
        proposal = None
        if args.call:
            from app.config import settings

            settings.PLAN_AI_MODEL = os.environ["PLAN_AI_MODEL"]
            settings.ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
            result = await pac.propose(dossier(s))
            total_in += result.usage.get("input_tokens", 0) + result.usage.get("cache_read_tokens", 0)
            total_out += result.usage.get("output_tokens", 0)
            print(f"  appel : {result.status} {result.usage}")
            proposal = result.proposal
            for c in (proposal.changes if proposal else []):
                print(f"    {c.action} {c.ref or ''} {c.date or ''} {c.minutes or ''} — {c.reason}")
        for label, ok in evaluate(s, proposal):
            failed += not ok
            print(f"  [{'ok' if ok else 'ÉCHEC'}] {label}")
    if args.call:
        print(f"\nJetons : {total_in} en entrée, {total_out} en sortie")
        print(f"\n{failed} attente(s) non tenue(s)")
        return 1 if failed else 0
    print(f"\nHors ligne : les attentes lues contre « aucun changement » (le plan des règles seul) : {failed} non "
          "tenue(s) — celles qui demandent à l’IA d’agir. --call pour l’évaluer.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
