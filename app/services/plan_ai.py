"""Coaching › the plan adjusted by an AI (docs/coaching.md › « L’ajustement par une IA »; owner, 4 Dec 2026: « Oui
fait avec ia il faut que ce soit le plus précis possible »).

« The AI chooses, the rules bound. » The rule-based plan (coaching, coaching_plan) is built and brought up to date
as before; for an athlete who turned the switch on in Réglages, something new in what was planned against what was
done (a run, a session missed, a ressenti, a low morning, the days available) queues one call, debounced and capped
(app.tasks.plan_ai, never in a page's request). The call sends a compact dossier (`dossier`) and gets a proposal of
changes to the next 14 days (plan_ai_client); plan_ai_rules keeps the changes that stay inside the plan's own rules
and drops the others; the kept ones are written, each with the session before and after, its reason and its trigger
(PlanAdjustment), so that the athlete can undo it.

How it composes with the rule-based adjustments: the AI only changes a session the rules may rewrite and nobody
touched (coaching.replaceable); a session it changed is marked (structure["ai"]) and from then on every rule-based
reading leaves it alone (replaceable is False: the regeneration, a low morning's lightening, a run's answer, the
agenda) — one adjustment per session, never two. Undoing it removes the mark: the rules write it again.

Consent and privacy (GDPR art. 9): off by default; on records its date (users.plan_ai_consent_at); off stops at once
(the queue cleared, a call waiting reads the consent again before it goes). The dossier holds no name, e-mail, birth
date, GPS trace, place, calendar title, nor any id but one random per call. Nothing whose source is Garmin ever goes
in it, and an athlete linked through the official Garmin connector gets no AI adjustment at all (Garmin's
agreement). The person who follows the plan sees the plan as it is, never a reason nor the undo.
"""
from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import features
from app.config import settings
from app.models.activity import Activity
from app.models.coaching import CoachingPlan, CoachingSession
from app.models.health import HealthMetric, HealthSample
from app.models.official_connection import OfficialConnection
from app.models.plan_ai import PlanAdjustment, PlanAiCall
from app.models.user import User
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import plan_ai_client as client
from app.services import plan_ai_rules as rules
from app.services import viz

logger = logging.getLogger(__name__)

AI_KEY = "ai"  # the mark on a session's structure: an AI adjustment changed it (coaching.replaceable reads it)
GARMIN = "Garmin"  # the health rows' source of the Garmin links (connectors.garmin_connect, services.garmin)
PAST_DAYS = 28  # the dossier's days behind (planned against done)
WEEKS_BEHIND = 8  # the weekly volumes behind
RECOVERY_DAYS = 14  # the mornings of Santé's index (sante_score.HISTORY_DAYS, its own card's)
GARMIN_ACTIVITY_DAYS = 16 * 7  # the critical speed's window (coaching_pace.WINDOW_DAYS)
GARMIN_HEALTH_DAYS = 400  # what Santé's index reads (sante.HISTORY_DAYS)
LAPS_MAX = 16  # choix pratique: a quality session's first 16 laps
STALE = timedelta(hours=2)  # a queue waiting longer than this lost its task (a worker gone): it is sent again

# what started a call (PlanAdjustment.trigger, PlanAiCall.trigger), in the words the athlete may read
ACTIVITY, MISSED, RESSENTI, RECOVERY, AVAILABILITY = "activite", "manquee", "ressenti", "recuperation", "disponibilite"
TRIGGERS = {ACTIVITY: "après ta sortie", MISSED: "après une séance manquée", RESSENTI: "après ton ressenti",
            RECOVERY: "après ta récupération du matin", AVAILABILITY: "après un changement de tes jours"}

# the words of Réglages and of the adjustments (docs/coaching.md › « L’ajustement par une IA »)
SWITCH_TITLE = "Ajustement automatique du plan par une IA"
def health_data(user: User | None) -> bool:
    """Health data may go in the dossier: PLAN_AI_HEALTH_DATA (off until the provider's DPA covers special
    categories) and the athlete's consent to health data."""
    from app.services import health_consent

    return bool(settings.PLAN_AI_HEALTH_DATA and health_consent.given(user))


SWITCH_TEXT_BASE = ("Si tu l’actives, ton plan, tes séances faites (durée, distance, dénivelé, allure, fréquence "
                    "cardiaque pendant la course, tours) et ton ressenti sont envoyés à Anthropic, qui peut les "
                    "traiter hors de l’Union européenne, notamment aux États-Unis, pour ajuster tes séances à venir. "
                    "Anthropic ne s’en sert pas pour entraîner ses modèles. Le désactiver l’arrête aussitôt.")
SWITCH_TEXT = ("Si tu l’actives, ton plan, tes séances faites (durée, distance, dénivelé, allure, fréquence cardiaque "
               "pendant la course, tours), ton ressenti et, avec ton accord aux données de santé, ton état de "
               "récupération du matin (l’indice de Santé et ce qui l’a fait baisser) sont envoyés à Anthropic, qui "
               "peut les traiter hors de l’Union européenne, notamment aux États-Unis, pour ajuster tes séances à "
               "venir. Anthropic ne s’en sert pas pour entraîner ses modèles. Le désactiver l’arrête aussitôt.")
SWITCH_GARMIN = ("Indisponible avec Garmin relié : ses données ne sont jamais confiées à une IA, ton plan reste ajusté "
                 "par ses règles.")
SWITCH_ON = "Activé le {day}."
SWITCH_OFF = "Désactivé : ton plan est ajusté par ses règles seules."
# « Comment ça marche » (coaching_view.METHOD), one more line for an athlete who turned it on (to wire with the page)
METHOD_LINE = ("Ajustement par une IA, si tu l’actives dans Réglages : après une sortie, une séance manquée, un "
               "ressenti, un matin de récupération basse ou un changement de tes jours, une IA compare le prévu et le "
               "fait et ajuste tes séances des 14 prochains jours, dans les règles du plan. Chaque ajustement dit "
               "pourquoi et s’annule d’un geste. La personne qui suit ton plan ne voit jamais pourquoi.")
UNDO = "Annuler cet ajustement"
WHEN = "Ajusté automatiquement le {day}"
LABELS = {"day": "Jour", "minutes": "Durée", "kind": "Type", "reps": "Répétitions", "pace": "Allure",
          "hr": "Cardio", "status": "Séance"}
UNDO_GONE = "Cette séance a changé depuis\u00a0: rien à annuler."
UNDO_PAST = "Cette séance est passée\u00a0: rien à annuler."
UNDONE = "Ajustement annulé\u00a0: ta séance est revenue comme avant."


# ── who has it ──────────────────────────────────────────────────────────────

async def garmin_linked(db: AsyncSession, user_id: int) -> bool:
    """Linked through the official Garmin connector: no AI adjustment at all (Garmin's agreement)."""
    return bool((await db.execute(select(exists().where(
        OfficialConnection.user_id == user_id, OfficialConnection.provider == "garmin")))).scalar())


def consented(user: User | None) -> bool:
    return bool(user is not None and getattr(user, "plan_ai_consent_at", None))


async def active(db: AsyncSession, user: User | None) -> bool:
    """The feature on, offered to this account, turned on by the athlete, not linked to Garmin."""
    if user is None or not features.plan_ai_for(user) or not consented(user):
        return False
    return not await garmin_linked(db, user.id)


async def offer(db: AsyncSession, user: User) -> dict | None:
    """What Réglages shows of the switch: None (not offered: the feature off, not in the pilot, no Coaching), else
    {title, text, on, since, blocked} — `blocked`: the sentence that says why it cannot be turned on."""
    if not features.plan_ai_for(user):
        return None
    blocked = SWITCH_GARMIN if await garmin_linked(db, user.id) else None
    on = consented(user) and blocked is None
    since = None
    if on:
        from app.services.timezones import athlete_zone

        at = user.plan_ai_consent_at or datetime.now(timezone.utc)
        at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        since = SWITCH_ON.format(day=viz.d_long(at.astimezone(athlete_zone(user)).date()))
    text = SWITCH_TEXT if settings.PLAN_AI_HEALTH_DATA else SWITCH_TEXT_BASE
    return {"title": SWITCH_TITLE, "text": text, "on": on, "since": since, "blocked": blocked,
            "off_text": SWITCH_OFF}


async def set_consent(db: AsyncSession, user: User, on: bool, now: datetime | None = None) -> None:
    """The switch. On: the consent recorded with its moment (not with Garmin linked). Off: withdrawn at once — the
    consent cleared, the queue emptied (a call waiting reads the consent again and stops)."""
    now = now or datetime.now(timezone.utc)
    if on:
        if not features.plan_ai_for(user):
            raise co.Invalid("Cette option n’est pas disponible.")
        if await garmin_linked(db, user.id):
            raise co.Invalid(SWITCH_GARMIN)
        if user.plan_ai_consent_at is None:
            user.plan_ai_consent_at = now
        return
    user.plan_ai_consent_at = None
    # the answers kept for the cost's audit go (their reasons may speak of recovery); the tokens stay
    await db.execute(update(PlanAiCall).where(PlanAiCall.user_id == user.id).values(proposal=None))
    plan = await co.get_plan(db, user.id)
    if plan is not None and plan.ai_state:
        plan.ai_state = {k: v for k, v in plan.ai_state.items() if k == "undone"} or None


# ── the triggers: what the last reading saw ─────────────────────────────────

def _h(value) -> str:
    return hashlib.sha256(repr(value).encode()).hexdigest()[:16]


def seen(state: co.State) -> dict[str, str]:
    """What the plan's reading saw, kind by kind (hashes): a change in one of them is a trigger. The runs of the last
    2 days (matched or not), the sessions missed in the last 7, the ressentis of the last 7, this morning's recovery
    read low, the days available (the plan's days, its fixed session and days off, the agenda's absences)."""
    today = state.clock.today
    recent = [r for r in state.rows if today - timedelta(days=7) <= r.day <= today]
    agenda_away = sorted(d for d in (state.agenda.away if state.agenda else ()) if d >= today)
    plan = state.plan
    return {
        ACTIVITY: _h(sorted((s.id, s.day.isoformat()) for s in state.runs if s.day >= today - timedelta(days=2))),
        MISSED: _h(sorted(r.id or 0 for r in recent if r.status == co.MISSED)),
        RESSENTI: _h(sorted((r.id or 0, r.ressenti) for r in recent if r.ressenti)),
        RECOVERY: _h(today in state.low and settings.PLAN_AI_HEALTH_DATA),  # health data: only through the gate
        AVAILABILITY: _h((plan.days, plan.long_day, plan.fixed, agenda_away)),
    }


async def note(db: AsyncSession, state: co.State, user: User, now: datetime | None = None) -> list[str]:
    """Called at the end of every reading of the plan (coaching.sync): for an athlete who turned the switch on, what
    changed since the last reading queues a call (one task per debounce window). Cheap: a few hashes, one small
    query. Never raises (the page never blanks). The triggers queued."""
    try:
        if not (features.plan_ai_for(user) and consented(user)):
            return []
        if await garmin_linked(db, user.id):
            return []
        now = now or datetime.now(timezone.utc)
        plan = state.plan
        kept = dict(plan.ai_state or {})
        mine = seen(state)
        before = kept.get("seen")
        kept["seen"] = mine
        triggers = [] if before is None else [k for k, v in mine.items() if before.get(k) != v]
        if triggers:
            pending = kept.get("triggers") or []
            kept["triggers"] = sorted(set(pending) | set(triggers))
            since = _when(kept.get("since"))
            send = since is None or now - since > STALE
            if since is None or send:
                kept["since"] = now.isoformat()
            plan.ai_state = kept
            if send:
                await db.flush()
                _send(user.id)
            return triggers
        if kept != (plan.ai_state or {}):
            plan.ai_state = kept
        return []
    except Exception:
        logger.exception("Plan AI: the triggers could not be read for user %d", user.id)
        return []


def _when(value) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _send(user_id: int) -> None:
    """The call queued, after the debounce (a Celery countdown): never in the page's request."""
    try:
        from app.tasks import plan_ai as task

        task.plan_ai_adjust.apply_async((user_id,), countdown=max(0, settings.PLAN_AI_DEBOUNCE_MIN) * 60)
    except Exception:
        logger.exception("Plan AI: the call could not be queued for user %d", user_id)


# ── a new activity: the plan read again at once, not at the next page or round ────────────────────────────
# owner: « Lorsque l'appli détecte une nouvelle activité … réajuster automatiquement ». The commit that stores it hands
# the athlete to `enqueue_sync` (services/new_activity); the task (app.tasks.plan_ai: plan_ai_new_activity) reads the
# plan as its page would (coaching.sync), whose end is `note`: the trigger, the debounce and the caps as ever.

def wants_activity(act: Activity, now: datetime) -> bool:
    """At the flush, no database: the feature on, and a run that ended in the last hours (never a history import)."""
    from app.services import new_activity

    return features.plan_ai_enabled() and new_activity.recent(act, now)


def enqueue_sync(user_id: int) -> None:
    from app.celery_app import celery_app
    from app.services import new_activity

    celery_app.send_task("paceforge.plan_ai_new_activity", args=[user_id], countdown=new_activity.DELAY_S,
                         retry=False)


async def sync_after_activity(db: AsyncSession, user_id: int, now: datetime | None = None) -> list[str]:
    """The task's body: for an athlete who turned the switch on (not linked to Garmin), the plan read again — the run
    matched or read as an outside run — and `note` queues the AI's call. The triggers it queued."""
    user = await db.get(User, user_id)
    if user is None or not await active(db, user):
        return []
    plan = await co.get_plan(db, user_id)
    if plan is None:
        return []
    before = list((plan.ai_state or {}).get("triggers") or [])
    await co.sync(db, plan, user, now)
    return [t for t in (plan.ai_state or {}).get("triggers") or [] if t not in before]


def _subscribe() -> None:
    from app.services import new_activity

    # looked up at each call (the tests replace them)
    new_activity.subscribe("plan_ai", lambda act, now: wants_activity(act, now), lambda user_id: enqueue_sync(user_id))


_subscribe()


# ── the dossier ─────────────────────────────────────────────────────────────

def _off_days(plan: CoachingPlan) -> set[date]:
    """« Je ne suis pas disponible ce jour » (plan.fixed["off"], when the calendar offers it)."""
    out = set()
    for value in (plan.fixed or {}).get("off") or []:
        try:
            out.add(date.fromisoformat(str(value)))
        except ValueError:
            continue
    return out


def ai_adjusted(row) -> bool:
    return bool((getattr(row, "structure", None) or {}).get(AI_KEY))


def _why(row: CoachingSession, today: date) -> str | None:
    """Why a session is not the AI's to change, in a word (the dossier's `why_not`)."""
    if row.kind == cp.RACE:
        return "course"
    if cp.is_fixed(row.structure):
        return "seance_fixe"
    if row.status != co.PLANNED:
        return row.status
    if row.day < today:
        return "passee"
    if ai_adjusted(row):
        return "deja_ajustee"
    if row.pinned or row.origin != "auto":
        return "modifiee_a_la_main"
    if row.form:
        return "allegee_par_la_forme"
    if co.marked(row):
        return "changee_par_une_sortie"
    return None


def slot_of(row: CoachingSession, ref: str, today: date, horizon: date) -> rules.Slot:
    why = _why(row, today)
    free = why is None and co.replaceable(row, today) and today <= row.day <= horizon
    return rules.Slot(ref, row.id, row.day, row.kind, int(row.minutes), row.structure, row.status, free,
                      why or (None if free else "hors_fenetre"))


async def _garmin(db: AsyncSession, user_id: int, today: date) -> tuple[set[int], bool]:
    """The athlete's activities whose source is Garmin (never in the dossier), and whether one falls in the critical
    speed's window: then its paces are not sent — they would carry Garmin's data."""
    ids = set((await db.execute(select(Activity.id).where(
        Activity.user_id == user_id, Activity.garmin_activity_id.is_not(None)))).scalars().all())
    since = datetime.combine(today - timedelta(days=GARMIN_ACTIVITY_DAYS), time(), timezone.utc)
    recent = bool((await db.execute(select(exists().where(
        Activity.user_id == user_id, Activity.garmin_activity_id.is_not(None), Activity.start_date >= since)))).scalar())
    return ids, recent


async def _garmin_health(db: AsyncSession, user_id: int, today: date) -> bool:
    """A health row of source Garmin in what Santé's index reads (only asked when health data may be sent at all)."""
    first = today - timedelta(days=GARMIN_HEALTH_DAYS)
    return bool((await db.execute(select(exists().where(
        HealthMetric.user_id == user_id, HealthMetric.source == GARMIN, HealthMetric.date >= first)))).scalar()) or \
        bool((await db.execute(select(exists().where(
            HealthSample.user_id == user_id, HealthSample.source == GARMIN,
            HealthSample.start_at >= datetime.combine(first, time()))))).scalar())


def _sport(sport: str) -> str:
    s = (sport or "").lower()
    return "trail" if "trail" in s else "tapis" if "virtual" in s or "treadmill" in s else "route"


def _pace(speed: float | None) -> int | None:
    return int(round(1000 / speed)) if speed and speed > 0.5 else None


def _laps(raw) -> list[dict]:
    """A quality session's laps: distance, time, pace, average heart rate — nothing else (no position)."""
    out = []
    for lap in (raw if isinstance(raw, list) else [])[:LAPS_MAX]:
        if not isinstance(lap, dict):
            continue
        dist, secs = lap.get("distance"), lap.get("moving_time") or lap.get("elapsed_time")
        try:
            dist, secs = float(dist or 0), float(secs or 0)
        except (TypeError, ValueError):
            continue
        if secs <= 0:
            continue
        hr = lap.get("average_heartrate")
        out.append({"m": int(round(dist)), "s": int(round(secs)), "pace_s": _pace(dist / secs if dist else None),
                    "hr": int(round(float(hr))) if isinstance(hr, int | float) else None})
    return out


def _session_out(row: CoachingSession) -> dict:
    b = rules.bloc(row.structure)
    return {"kind": row.kind, "minutes": int(row.minutes), "status": row.status,
            "template": (row.structure or {}).get("key") if b else None,
            "reps": b.get("reps") if b else None, "effort_min": b.get("effort") if b else None,
            "recovery_min": b.get("recup") if b else None, "ressenti": row.ressenti}


async def _recovery(db: AsyncSession, user: User, state: co.State) -> list[dict] | None:
    """Santé's index of each of the last RECOVERY_DAYS mornings and what lowered it (sante_score's reasons: VFC,
    FC de nuit, respiration, sommeil court, signe de maladie), as Santé computes it; None when it cannot be read."""
    try:
        from functools import partial

        import anyio

        from app.services import sante

        c = state.clock
        sessions, _peak, _alt, nights = await sante._read(db, user.id, c.today, user, c.zone)
        days = [c.today - timedelta(days=k) for k in range(RECOVERY_DAYS - 1, -1, -1)]
        scores = await anyio.to_thread.run_sync(partial(sante._states, nights, sessions, days,
                                                        getattr(user, "max_heart_rate", None)))
    except Exception:
        logger.exception("Plan AI: the recovery state could not be read for user %d", user.id)
        return None
    out = []
    for d, score in zip(days, scores, strict=True):
        if score.get("value") is None:
            continue
        out.append({"date": d.isoformat(), "index": score["value"], "state": score["tone"],
                    "lowered_by": [r["key"] for r in score.get("reasons") or []]})
    return out


async def dossier(db: AsyncSession, state: co.State, user: User) -> tuple[rules.Frame, list[rules.Slot], dict]:
    """The frame the validator reads, the sessions it reads, and the dossier sent — built from the same values."""
    from app.services import coaching_pace as pace
    from app.services.heart_rate_zones import running_zones

    c, plan, inp, goal = state.clock, state.plan, state.inputs, state.goal
    today = c.today
    horizon = today + timedelta(days=rules.HORIZON_DAYS - 1)
    garmin_ids, garmin_touched = await _garmin(db, user.id, today)
    runs = [s for s in state.runs if s.id not in garmin_ids]
    # the athlete's references, from what is not Garmin's
    reference = None
    try:
        from app.services import heart_rate_reference
        from app.services import sante_training as st

        sessions = [s for s in await st.load_sessions(db, user.id, today, zone=c.zone) if s.id not in garmin_ids]
        reference = (await heart_rate_reference.for_athlete(db, user.id, today, sessions=sessions))["reference"]
    except Exception:
        logger.exception("Plan AI: the heart-rate reference failed for user %d", user.id)
    critical = None
    if not garmin_touched:
        try:
            critical = await pace.for_athlete(db, user.id, today)
        except Exception:
            logger.exception("Plan AI: the critical speed failed for user %d", user.id)
    zones = running_zones(reference) if reference else None
    hr = rules.hr_levels(zones["rows"] if zones and zones.get("ready") else None, reference)
    paces = rules.Paces(pace.easy_cap(critical), pace.threshold(critical), pace.vo2max(critical)) if critical else None
    # the weeks the rules wrote
    weeks = {}
    for w in state.weeks:
        if w.monday > horizon:  # the weeks the window touches, no more (the dossier stays small)
            continue
        info = {"target": w.target, "light": w.light, "easy": w.reason in ("ressenti", "manquees", cp.FORM)}
        weeks[w.monday] = rules.WeekBound(w.monday, w.target, w.limit, w.phase,
                                          cp.week_quality(w.monday, inp, info, w.phase, w.index))
    unavailable = {d for d in _off_days(plan) if today <= d <= horizon}
    if state.agenda is not None:
        unavailable |= {d for d in state.agenda.away if today <= d <= horizon}
    undone = set()
    for item in (plan.ai_state or {}).get("undone") or []:
        until = _when(item.get("until")) if isinstance(item, dict) else None
        if until is not None and until.date() >= today and isinstance(item.get("session"), int):
            undone.add(item["session"])
    beginner = cp.novice(inp)
    frame = rules.Frame(
        today=today, days=cp.days_used(inp), weeks=weeks, long_cap=cp.long_cap_of(inp),
        unavailable=frozenset(unavailable), race_day=goal.race_day,
        easy_until=inp.start_monday + timedelta(weeks=cp.NOVICE_EASY_WEEKS) if beginner else None,
        paces=paces, hr=hr, undone=frozenset(undone), trail=goal.trail)
    # the sessions: the week behind (hard days, the week's minutes) to the day after the window
    rows = [r for r in state.rows if today - timedelta(days=7) <= r.day <= horizon + timedelta(days=1)]
    slots = [slot_of(r, f"S{i + 1}", today, horizon) for i, r in enumerate(rows)]
    by_day_runs: dict[date, list] = {}
    for s in runs:
        by_day_runs.setdefault(s.day, []).append(s)
    run_ids = [s.id for s in runs if s.day >= today - timedelta(days=PAST_DAYS)]
    hard_rows = {r.activity_id for r in state.rows if r.activity_id and r.kind in (cp.QUALITY, cp.HILLS)}
    laps = {}
    if run_ids:
        for act_id, raw in (await db.execute(select(Activity.id, Activity.laps).where(
                Activity.id.in_([i for i in run_ids if i in hard_rows])))).all():
            laps[act_id] = _laps(raw)
    # planned, next 14 days
    planned = []
    for slot in slots:
        if not today <= slot.day <= horizon:
            continue
        b = rules.bloc(slot.structure)
        cible = (slot.structure or {}).get("cible") or {}
        band_p, band_h = rules.pace_band(frame, slot), rules.hr_band(frame, slot)
        target = {}
        if cible.get("pace"):
            target["pace_s"] = cible["pace"]
        elif band_p:
            target["pace_s"] = [int(round(band_p[0])), None if band_p[1] == rules.PACE_SLOWEST else int(round(band_p[1]))]
        if cible.get("hr") and hr:
            target["hr"] = cible["hr"]
        elif band_h:
            target["hr"] = list(band_h)
        planned.append({
            "ref": slot.ref, "date": slot.day.isoformat(), "weekday": slot.day.weekday(), "kind": slot.kind,
            "minutes": slot.minutes, "status": slot.status,
            "template": (slot.structure or {}).get("key") if b else None,
            "reps": b.get("reps") if b else None, "effort_min": b.get("effort") if b else None,
            "recovery_min": b.get("recup") if b else None, "level": rules.level_of(slot),
            "climb_m": (slot.structure or {}).get("climb"), "target": target or None,
            "changeable": slot.free, "why_not": None if slot.free else slot.why})
    # planned against done, the 28 days behind (and today)
    days = []
    for k in range(PAST_DAYS, -1, -1):
        d = today - timedelta(days=k)
        mine = [r for r in state.rows if r.day == d and r.status != co.CANCELLED]
        done = []
        for s in by_day_runs.get(d, []):
            item = {"sport": _sport(s.sport), "minutes": int(round(s.minutes)), "km": round(float(s.km or 0), 2),
                    "dplus_m": int(round(s.dplus or 0)), "pace_s": _pace(s.speed),
                    "hr_avg": int(round(s.hr)) if s.hr else None, "hr_max": int(round(s.hr_peak)) if s.hr_peak else None,
                    "in_plan": any(r.activity_id == s.id for r in mine)}
            if laps.get(s.id):
                item["laps"] = laps[s.id]
            done.append(item)
        if mine or done:
            days.append({"date": d.isoformat(), "planned": [_session_out(r) for r in mine], "done": done})
    # weekly volumes
    m0 = cp.monday_of(today)
    volumes = []
    for i in range(WEEKS_BEHIND, -1, -1):
        monday = m0 - timedelta(weeks=i)
        week_runs = [s for s in runs if cp.monday_of(s.day) == monday]
        volumes.append({"monday": monday.isoformat(), "minutes": int(round(sum(s.minutes for s in week_runs))),
                        "km": round(sum(float(s.km or 0) for s in week_runs), 1),
                        "dplus_m": int(round(sum(s.dplus or 0 for s in week_runs))), "runs": len(week_runs),
                        "target": weeks[monday].target if monday in weeks else None})
    # health data (the recovery state, the low mornings) only through the gate: PLAN_AI_HEALTH_DATA, the health
    # consent, and nothing of Garmin in what Santé reads; otherwise no health row is read for the dossier at all
    recovery = None
    health = health_data(user)
    if health and not garmin_touched and not await _garmin_health(db, user.id, today):
        recovery = await _recovery(db, user, state)
    race = None
    if goal.race_day is not None:
        race = {"date": goal.race_day.isoformat(), "days_to_race": (goal.race_day - today).days,
                "km": goal.km, "trail": goal.trail,
                "dplus_m": int(round(goal.climb_rate * (goal.race_minutes or 0) / 60)) if goal.climb_rate else None,
                "expected_minutes": int(round(goal.race_minutes or 0)) or None, "time_is": goal.time_kind or None}
    fixed = co.fixed_of(plan)
    out = {
        "dossier_id": uuid.uuid4().hex,
        "today": today.isoformat(), "weekday_today": today.weekday(),
        "weekdays": "0 = lundi … 6 = dimanche",
        "athlete": {"level": inp.level, "intent": inp.intent, "aim": cp.aim(goal), "beginner": beginner,
                    "running_weekdays": list(frame.days), "long_run_weekday": plan.long_day,
                    "fixed_session": {"weekday": fixed.day, "minutes": fixed.minutes} if fixed else None,
                    "unavailable_days": sorted(d.isoformat() for d in unavailable)},
        "race": race,
        "plan": {"phase_this_week": weeks[m0].phase if m0 in weeks else None,
                 "weeks": [{"monday": m.isoformat(), "phase": w.phase, "target_minutes": w.target,
                            "max_session_minutes": w.limit, "quality_max": w.quality}
                           for m, w in sorted(weeks.items()) if m <= horizon]},
        "references": {"hr_max": int(round(reference)) if reference and hr else None,
                       "hr_by_level": {str(k): list(v) for k, v in (hr or {}).items()} or None,
                       "paces_s_per_km": {"easy_not_faster_than": int(round(paces.easy_cap)),
                                          "threshold": [int(round(x)) for x in paces.threshold],
                                          "vo2max": [int(round(x)) for x in paces.vo2max]} if paces else None},
        "next_14_days": planned,
        "last_28_days": days,
        "weekly_volumes": volumes,
        "envelope": rules.envelope(frame, beginner),
    }
    if health:
        out["recovery_mornings"] = recovery
        out["low_mornings"] = [d.isoformat() for d in state.low]
    return frame, slots, out


def dossier_hash(d: dict) -> str:
    return hashlib.sha256(client.dossier_text(d).encode()).hexdigest()


# ── one call, its changes applied ───────────────────────────────────────────

def calls_today(now: datetime):
    start = datetime.combine(now.astimezone(timezone.utc).date(), time(), timezone.utc)
    return (PlanAiCall.created_at >= start, PlanAiCall.status != "capped")


async def capped(db: AsyncSession, user_id: int, now: datetime) -> bool:
    """The daily caps (PLAN_AI_DAILY_PER_ATHLETE, PLAN_AI_DAILY_TOTAL, UTC days): reached, no call."""
    mine = (await db.execute(select(func.count(PlanAiCall.id)).where(
        PlanAiCall.user_id == user_id, *calls_today(now)))).scalar() or 0
    total = (await db.execute(select(func.count(PlanAiCall.id)).where(*calls_today(now)))).scalar() or 0
    return mine >= settings.PLAN_AI_DAILY_PER_ATHLETE or total >= settings.PLAN_AI_DAILY_TOTAL


def snapshot(row: CoachingSession) -> dict:
    return {"day": row.day.isoformat(), "kind": row.kind, "minutes": int(row.minutes),
            "structure": row.structure, "status": row.status}


def _action(before: rules.Slot | None, after: rules.Slot, change) -> str:
    return getattr(change, "action", None) or ("add" if before is None else "duration")


async def apply(db: AsyncSession, state: co.State, outcome: rules.Outcome, trigger: str, call: PlanAiCall | None,
                now: datetime) -> list[PlanAdjustment]:
    """The changes kept, written: each session as the change leaves it, marked (AI_KEY: no rule rewrites it now),
    each with its PlanAdjustment (before, after, reason, trigger)."""
    by_id = {r.id: r for r in state.rows if r.id is not None}
    out = []
    for before, after, change in outcome.kept:
        structure = {**(after.structure or {}), AI_KEY: True}
        if before is None:
            row = CoachingSession(plan_id=state.plan.id, user_id=state.plan.user_id, day=after.day, auto_day=None,
                                  kind=after.kind, minutes=after.minutes, structure=structure, status=co.PLANNED,
                                  origin="auto", manual=False, pinned=False, seq=0, updated_at=now)
            db.add(row)
            state.rows.append(row)
            was = None
        else:
            row = by_id[int(before.id or 0)]
            was = snapshot(row)
            if row.day != after.day:
                row.slot_min, row.slot_chosen, row.slot_flag = None, False, None
            row.day, row.kind, row.minutes, row.structure, row.status = (after.day, after.kind, after.minutes,
                                                                         structure, after.status)
            co.touch(row, now)
        await db.flush()
        adj = PlanAdjustment(user_id=state.plan.user_id, plan_id=state.plan.id, session_id=row.id,
                             call_id=call.id if call is not None else None, created_at=now, trigger=trigger,
                             action=_action(before, after, change), day=after.day,
                             day_before=before.day if before is not None and before.day != after.day else None,
                             before=was, after=snapshot(row), reason=" ".join(str(getattr(change, "reason", "")).split()))
        db.add(adj)
        out.append(adj)
    await db.flush()
    return out


async def adjust(db: AsyncSession, plan: CoachingPlan, user: User, triggers: list[str],
                 now: datetime | None = None, ai=None) -> PlanAiCall | None:
    """One adjustment: the plan read (coaching.sync, the rules first), the dossier, the call, the validator, the
    changes kept written. None when there was nothing to ask (no session the AI may change) or the caps are
    reached (then a « capped » row says so). The caller commits."""
    now = now or datetime.now(timezone.utc)
    trigger = ",".join(sorted(set(triggers))) or ACTIVITY
    if await capped(db, user.id, now):
        logger.info("Plan AI: the daily cap is reached, user %d keeps the rule-based plan", user.id)
        call = PlanAiCall(user_id=user.id, created_at=now, trigger=trigger[:40], status="capped")
        db.add(call)
        await db.flush()
        return call
    state = await co.sync(db, plan, user, now)
    frame, slots, d = await dossier(db, state, user)
    if not any(s.free for s in slots):
        return None
    result = await client.propose(d, client=ai)
    call = PlanAiCall(user_id=user.id, created_at=now, trigger=trigger[:40], status=result.status,
                      model=(result.model or "")[:64] or None, dossier_hash=dossier_hash(d),
                      proposal=result.proposal.model_dump() if result.proposal is not None else None,
                      **result.usage)
    db.add(call)
    await db.flush()
    if result.proposal is None:
        logger.warning("Plan AI: no proposal for user %d (%s)", user.id, result.detail or result.status)
        return call
    outcome = rules.validate(frame, slots, list(result.proposal.changes))
    for change, code in outcome.dropped:
        logger.info("Plan AI: change dropped for user %d: %s %s (%s)", user.id, getattr(change, "action", "?"),
                    getattr(change, "ref", None), code)
    call.kept, call.dropped = len(outcome.kept), len(outcome.dropped)
    await apply(db, state, outcome, trigger.split(",")[0], call, now)
    return call


async def run_queued(db: AsyncSession, user_id: int, now: datetime | None = None, ai=None) -> PlanAiCall | None:
    """The task's body (app.tasks.plan_ai): the athlete's queue read — gone (consent withdrawn, already done),
    nothing; not yet due (a trigger came later), sent again for the rest of the wait; due, one adjustment. The
    consent and the Garmin link are read again here: turning the switch off stops a call that is waiting."""
    now = now or datetime.now(timezone.utc)
    user = await db.get(User, user_id)
    plan = await co.get_plan(db, user_id) if user is not None else None
    if user is None or plan is None:
        return None
    kept = dict(plan.ai_state or {})
    since = _when(kept.get("since"))
    if since is None:
        return None
    if not await active(db, user):
        plan.ai_state = {k: v for k, v in kept.items() if k in ("undone", "seen")} or None
        return None
    due = since + timedelta(minutes=max(0, settings.PLAN_AI_DEBOUNCE_MIN))
    if now < due - timedelta(seconds=5):
        return None  # an earlier task of a window that started again: the later one runs it
    triggers = list(kept.get("triggers") or [])
    plan.ai_state = {k: v for k, v in kept.items() if k not in ("since", "triggers")} or None
    await db.flush()
    return await adjust(db, plan, user, triggers, now, ai=ai)


# ── undo ────────────────────────────────────────────────────────────────────

async def undo(db: AsyncSession, user: User, adjustment_id: int, now: datetime | None = None) -> PlanAdjustment:
    """« Annuler cet ajustement »: the session as it was before (or the session added removed), when it is still as
    the adjustment left it and still to come; the mark goes (the rules may write it again), and the AI does not
    change it again for UNDONE_DAYS days. Invalid says why not."""
    now = now or datetime.now(timezone.utc)
    adj = (await db.execute(select(PlanAdjustment).where(
        PlanAdjustment.id == adjustment_id, PlanAdjustment.user_id == user.id).with_for_update())).scalar_one_or_none()
    if adj is None or adj.undone_at is not None:
        raise co.Invalid(UNDO_GONE)
    c = await co.clock(db, user, now)
    row = await db.get(CoachingSession, adj.session_id) if adj.session_id else None
    if row is None or row.user_id != user.id or snapshot(row) != adj.after:
        raise co.Invalid(UNDO_GONE)
    first = min(row.day, date.fromisoformat(adj.before["day"])) if adj.before else row.day
    if first < c.today:
        raise co.Invalid(UNDO_PAST)
    plan = await db.get(CoachingPlan, adj.plan_id)
    if adj.before is None:
        await db.delete(row)
    else:
        b = adj.before
        if row.day.isoformat() != b["day"]:
            row.slot_min, row.slot_chosen, row.slot_flag = None, False, None
        structure = {k: v for k, v in (b.get("structure") or {}).items() if k != AI_KEY} or None
        row.day, row.kind, row.minutes, row.structure, row.status = (date.fromisoformat(b["day"]), b["kind"],
                                                                     int(b["minutes"]), structure, b["status"])
        co.touch(row, now)
        if plan is not None:
            kept = dict(plan.ai_state or {})
            undone = [u for u in kept.get("undone") or [] if isinstance(u, dict)
                      and (_when(u.get("until")) or now) >= now - timedelta(days=1)]
            undone.append({"session": row.id, "until": (now + timedelta(days=rules.UNDONE_DAYS)).isoformat()})
            kept["undone"] = undone
            plan.ai_state = kept
    adj.undone_at = now
    await db.flush()
    return adj


# ── what the athlete reads (partials/coaching_adjustments.html) ────────────

def _kind_word(kind: str, structure: dict | None) -> str:
    return cp.title(kind, structure)


def _changes(before: dict | None, after: dict) -> list[dict]:
    """What changed, before → after, in numbers and words."""
    out = []
    if before is None:
        return [{"label": LABELS["status"], "before": "aucune", "after": f"{_kind_word(after['kind'], after.get('structure'))} "
                 f"de {viz.hm(after['minutes'])}"}]
    if after["status"] == co.CANCELLED and before["status"] != co.CANCELLED:
        return [{"label": LABELS["status"], "before": f"{_kind_word(before['kind'], before.get('structure'))} de "
                 f"{viz.hm(before['minutes'])}", "after": "annulée"}]
    if before["day"] != after["day"]:
        out.append({"label": LABELS["day"], "before": viz.d_short(date.fromisoformat(before["day"])),
                    "after": viz.d_short(date.fromisoformat(after["day"]))})
    if before["kind"] != after["kind"] or (before.get("structure") or {}).get("key") != (after.get("structure") or {}).get("key"):
        out.append({"label": LABELS["kind"], "before": _kind_word(before["kind"], before.get("structure")),
                    "after": _kind_word(after["kind"], after.get("structure"))})
    if before["minutes"] != after["minutes"]:
        out.append({"label": LABELS["minutes"], "before": viz.hm(before["minutes"]), "after": viz.hm(after["minutes"])})
    bb, ab = rules.bloc(before.get("structure")), rules.bloc(after.get("structure"))
    if bb and ab and bb.get("reps") != ab.get("reps") and before["kind"] == after["kind"]:
        out.append({"label": LABELS["reps"], "before": f"{bb['reps']} × {bb['effort']} min",
                    "after": f"{ab['reps']} × {ab['effort']} min"})
    bc, ac = (before.get("structure") or {}).get("cible") or {}, (after.get("structure") or {}).get("cible") or {}
    if ac.get("pace") and ac.get("pace") != bc.get("pace"):
        out.append({"label": LABELS["pace"], "before": _pace_text(bc.get("pace")) or "sans cible",
                    "after": _pace_text(ac["pace"]) or ""})
    if ac.get("hr") and ac.get("hr") != bc.get("hr"):
        out.append({"label": LABELS["hr"], "before": _hr_text(bc.get("hr")) or "sans cible",
                    "after": _hr_text(ac["hr"]) or ""})
    return out


def _pace_text(pace) -> str | None:
    if not pace:
        return None
    from app.services.coaching_view import pace_range

    return f"{pace_range(pace[0], pace[1])}{viz.NNBSP}/km"


def _hr_text(hr) -> str | None:
    return f"{hr[0]}–{hr[1]}{viz.NNBSP}bpm" if hr else None


UNITS = re.compile(r"(\d) (bpm|min|h|km|m|s|%|séances?|footings?|matins?|jours?)\b")


def tidy(reason: str) -> str:
    """A reason as printed: a number never parted from its unit at a line's end, French spacing before « : »."""
    return UNITS.sub(lambda m: f"{m.group(1)}\u00a0{m.group(2)}", reason).replace(" : ", "\u00a0: ")


def item(adj: PlanAdjustment, today: date, zone) -> dict:
    """One adjustment as the partial shows it: what (the session and its day), when, before → after, why, undo."""
    after = adj.after or {}
    created = adj.created_at if adj.created_at.tzinfo else adj.created_at.replace(tzinfo=timezone.utc)
    local = created.astimezone(zone).date()
    day = date.fromisoformat(after["day"])
    title = f"{_kind_word(after['kind'], after.get('structure'))} · {viz.d_short(day)}"
    if adj.before is not None and after.get("status") == co.CANCELLED:
        title = f"{_kind_word(adj.before['kind'], adj.before.get('structure'))} · {viz.d_short(day)}"
    first = min(day, date.fromisoformat(adj.before["day"])) if adj.before else day
    return {"id": adj.id, "title": title, "when": WHEN.format(day=f"{local.day} {viz.MOIS[local.month - 1]}"),
            "changes": _changes(adj.before, after), "reason": tidy(adj.reason), "undo": UNDO,
            "undo_url": f"/coaching/ajustements/{adj.id}/annuler", "can_undo": first >= today}


async def adjustments(db: AsyncSession, user: User, *, day: date | None = None, coach: bool = False,
                      limit: int = 10) -> list[dict]:
    """The applied adjustments, newest first: of one day (the session's day now, or the day it left), else of the
    plan (those of sessions still to come, and of the last 7 days). Empty for the person who follows the plan: they
    see the plan as it is, never a reason (it may speak of recovery) nor the undo; empty while the feature is off."""
    if coach or not features.plan_ai_for(user):
        return []
    c = await co.clock(db, user)
    where = [PlanAdjustment.user_id == user.id, PlanAdjustment.undone_at.is_(None)]
    if day is not None:
        where.append(or_(PlanAdjustment.day == day, PlanAdjustment.day_before == day))
    else:
        where.append(or_(PlanAdjustment.day >= c.today, PlanAdjustment.created_at >= c.now - timedelta(days=7)))
    rows = (await db.execute(select(PlanAdjustment).where(*where).order_by(
        PlanAdjustment.created_at.desc(), PlanAdjustment.id.desc()).limit(limit))).scalars().all()
    return [item(a, c.today, c.zone) for a in rows]
