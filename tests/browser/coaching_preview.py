"""Synthetic Coaching preview (beta): an athlete mid-plan with done, missed and ressenti data, and her coach;
temporary database, localhost only. Coaching is left at its default: every account has it.

The preview's « today » is the latest Thursday, at 8:30 (the athlete's day and Coaching's clock are patched to it:
the same screens whatever the day and the hour the suite runs). The athlete trains on Tuesday, Thursday, Friday and Sunday for a trail race in 54 days (an
objective set on its page: « Objectif 5h00 »; her long runs carry a climb target). She turned « Adapter mes séances
à ma forme » on, and this Thursday morning Santé's index reads low (the last 7 nights' HRV under its usual values):
today's quality session is a footing, the session itself moved to Friday — her coach reads « Séance adaptée ce
matin », never why. She gave her work calendar's address in « Mon agenda » (shown masked): meetings from 9 to 12 and
from 14 to 17:30 on working days, and next Tuesday full — every session of the next 21 days has a time, and next
Tuesday's moved to Friday, which her coach had freed (« Mardi est plein : séance déplacée à vendredi. »).
This Tuesday's run arrived and its ressenti is not said yet: the calendar asks about it first (« Ta sortie de mardi
est arrivée — c’était comment ? »). Yesterday she also ran with a friend, outside the plan: a grey block on Wednesday,
offered as the week's session it may have been.

uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
    PF_COACHING_AS=athlete (default) | coach | new   who is signed in: the athlete (Stella), her coach (Florent),
                                                     or a new account: no plan, no activity, no race (the onboarding)

A fifth account (Léa, POST /__preview/coaching/as/story) is the owner's story: a new account, no activity, no race —
the visual check adds « 10 km du lac d’Annecy » on 24 April 2027 without a GPX file, keeps two days and makes the plan.

A sixth account (Rémi, POST /__preview/coaching/as/road) runs on the road: a 10 km in 33 days with a time aimed at,
eight weeks of runs with Strava's best efforts and a confirmed maximum — every « Cible » of a road plan.

Three accounts show the notice of a run that is not the planned session, read by the plan itself (docs/coaching.md ›
« Une sortie qui n’est pas la séance prévue »), each made on this week's Monday, signed in on request (POST
/__preview/coaching/as/<who>):
- « club » (Marc, the owner's week: Tuesday, Wednesday, Friday, Saturday, Sunday): yesterday a 1 h 35 club run with
  laps of repeated efforts instead of the 45-min fartlek (read hard by its laps), and a run read hard on six of the
  eight Wednesdays before — a habit: the plan keeps Wednesday's hard session every week by itself (« Séance intense »,
  1 h 35), said on the notice with « Pas tous les mercredis »;
- « dure » (Inès: Tuesday to Saturday, a confirmed maximum of 190): yesterday 1 h 35 at 165 bpm on average instead of
  a 55-min récup (read hard by its heart rate), today's short hills the day after — a récup, said on the notice, the
  ticket and the week;
- « tranquille » (Jules: Tuesday, Thursday, Friday, Sunday): today 1 h 20 easy instead of the fartlek (no laps, no
  known maximum, no critical speed: an easy outing) — the fartlek passes to Friday —, and yesterday a run on a day
  with no session (« rien n’était prévu »: it stays outside the plan).

A fourth account has no plan either but a habit (Hugo: Monday, Wednesday and Saturday for eight weeks, the long run
on Saturday, a race in 40 days): what the onboarding proposes from a history. A fixture signs it in on request —
POST /__preview/coaching/as/habit (and back: …/as/new) — so that no fourth server is needed.
"""
import os
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import delete, select

from app.config import settings
from app.models.activity import Activity
from app.models.coaching import CoachingBusy, CoachingCalendar, CoachingLink, CoachingSession
from app.models.health import HealthMetric
from app.models.route import Route
from app.models.user import User
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import sante_training
from tests.browser import preview_app as preview

AS = os.environ.get("PF_COACHING_AS", "athlete")
# PF_COACHING_AI=1: the plan adjusted by an AI exists (a fake model id and key: nothing is ever sent — the calls are
# not queued) and Stella turned it on; two adjustments applied — next week's quality session moved to the day before
# with one repetition less, this Sunday's long run 10 min shorter with a heart-rate target. Unset (the default): no AI.
AI = os.environ.get("PF_COACHING_AI") == "1"
# PF_COACHING_PREP=1: Stella has another race on the way (« Semi des Lacs », in three weeks and a half, 21 km) and seven
# weeks of her race's expected time (docs/coaching.md › « Les courses de préparation », « La courbe du temps prévu »)
PREP = os.environ.get("PF_COACHING_PREP") == "1"
# PF_COACHING_GARMIN=1: Stella is linked through the official Garmin connector (as she is: owner, 6 Dec 2026) and this
# week's Monday run came from it (« Garmin Forerunner 965 »): the week and the day it is drawn in say so, once each.
GARMIN = os.environ.get("PF_COACHING_GARMIN") == "1"
# PF_COACHING_HEALTH=1: Stella shows her coach her heart rate and recovery (« Montrer aussi mon cardio et ma
# récupération à Florent », owner, 8 Dec 2026): his page reads them, and « Santé de Stella »; « consent »: her health
# consent given, the switch still off (what her « Partager mon plan » offers). Unset: neither, the default.
HEALTH = os.environ.get("PF_COACHING_HEALTH") == "1"
# PF_COACHING_WATCH: the plan's sessions on Stella's Garmin watch (services/watch_targets; the feature on, a fake
# client id: nothing is ever called — the sending is not queued) — « none »: her link made before 8 Dec 2026, without
# WORKOUT_IMPORT; « off »: granted, the switch off; « on »: on, the sessions of the next 14 days sent (as the worker
# leaves them: Réglages' switch on). Unset: nothing of it.
WATCH = os.environ.get("PF_COACHING_WATCH") or None
if WATCH not in (None, "none", "off", "on"):
    raise ValueError("PF_COACHING_WATCH is none, off or on")
if WATCH:
    settings.GARMIN_CONNECT_ENABLED, settings.GARMIN_TRAINING_ENABLED = True, True
    settings.GARMIN_CONNECT_CLIENT_ID, settings.GARMIN_CONNECT_CLIENT_SECRET = "preview", "preview"
CONSENT = HEALTH or os.environ.get("PF_COACHING_HEALTH") == "consent"
if AS not in {"athlete", "coach", "new"}:
    raise ValueError("PF_COACHING_AS is athlete, coach or new")
EMAILS = {"athlete": "camille@example.org", "coach": "coach@example.org", "new": "nouvelle@example.org"}
if settings.COACHING_BETA_USERS != "*":
    raise ValueError("This preview shows Coaching as every account has it: leave COACHING_BETA_USERS unset")
settings.BASE_URL = "https://paceforge.example"


def best_efforts(cs: float, d_prime: float, distances, slower: int = 0) -> list[dict]:
    """Strava's best efforts of one run, on the line distance = D′ + CS × time (the older the week, 1 % slower each:
    the fastest of the window is the most recent)."""
    return [{"name": f"{d} m", "distance": d, "elapsed_time": round((d - d_prime) / cs * (1 + 0.01 * slower)),
             "moving_time": round((d - d_prime) / cs * (1 + 0.01 * slower))} for d in distances]


@asynccontextmanager
async def lifespan(app):
    async with preview.lifespan(app):
        real = datetime.now(timezone.utc).date()
        today = real - timedelta(days=(real.weekday() - 3) % 7)  # the latest Thursday
        monday = cp.monday_of(today)

        async def athlete_today(*args, **kwargs):
            return today
        sante_training.athlete_today = athlete_today  # every page of this preview reads that Thursday
        noon = datetime.combine(today, time(8, 30), timezone.utc)
        real_clock = co.clock

        async def morning_clock(db, user, now=None):
            return await real_clock(db, user, now or noon)
        # … at 8:30 in the morning, whatever the hour the suite runs: « Autre créneau » asks for a free time later
        # today, which a run after 20:00 would never find
        co.clock = morning_clock
        async with preview.factory() as db:
            athlete = await db.get(User, app.state.user_id)
            athlete.firstname, athlete.max_heart_rate, athlete.timezone = "Stella", 186, "UTC"
            coach = User(firstname="Florent", email=EMAILS["coach"], email_verified=True, timezone="UTC")
            new = User(firstname="Nina", email=EMAILS["new"], email_verified=True, timezone="UTC")
            habit = User(firstname="Hugo", email="hugo@example.org", email_verified=True, timezone="UTC")
            # the owner's story: a new account, no activity, that will add a race without a GPX file
            story = User(firstname="Léa", email="story@example.org", email_verified=True, timezone="UTC")
            road = User(firstname="Rémi", email="road@example.org", email_verified=True, timezone="UTC",
                        max_heart_rate=190)
            db.add_all([coach, new, habit, story, road])
            await db.flush()
            # Hugo: eight weeks on Monday, Wednesday and Saturday (the long run), and a race to come
            for week in range(1, 9):
                for wd, name, minutes, km in ((0, "Footing", 40, 6.4), (2, "Fractionné", 50, 8.6),
                                              (5, "Sortie longue", 85 + 5 * (week % 2), 13.8)):
                    day = monday - timedelta(weeks=week) + timedelta(days=wd)
                    db.add(Activity(user_id=habit.id, strava_activity_id=800000 + week * 10 + wd, name=name,
                                    sport_type="Run", start_date=datetime.combine(day, time(7), timezone.utc),
                                    distance=km * 1000, moving_time=minutes * 60, elapsed_time=minutes * 60 + 60,
                                    total_elevation_gain=60, average_speed=km * 1000 / (minutes * 60),
                                    raw_data={"utc_offset": 0}))
            # Rémi: a road runner, a 10 km in 33 days with a time aimed at (45 min), four runs a week for eight
            # weeks with Strava's best efforts, a confirmed maximum — every « Cible » of a road plan: the footing,
            # the threshold and the intervals, the long run on flat ground, the race's pace
            for week in range(1, 9):
                for wd, name, minutes, km in ((0, "Footing", 45, 8.6), (1, "Fractionné", 55, 10.5),
                                              (3, "Footing", 45, 8.4), (6, "Sortie longue", 90, 16.8)):
                    day = monday - timedelta(weeks=week) + timedelta(days=wd)
                    db.add(Activity(user_id=road.id, strava_activity_id=810000 + week * 10 + wd, name=name,
                                    sport_type="Run", start_date=datetime.combine(day, time(7), timezone.utc),
                                    distance=km * 1000, moving_time=minutes * 60, elapsed_time=minutes * 60 + 60,
                                    total_elevation_gain=30, average_speed=km * 1000 / (minutes * 60),
                                    average_heartrate=148, max_heartrate=181, raw_data={"utc_offset": 0},
                                    best_efforts=best_efforts(3.9, 150, (400, 805, 1000, 1609, 3219, 5000),
                                                              slower=week) if wd == 1 else None))
            db.add(Route(user_id=habit.id, name="Semi des Vignes", total_distance_km=21.1, total_elevation_gain=180,
                         sport_type="road", race_date=(today + timedelta(days=40)).isoformat()))
            # the athlete's runs: the last 11 weeks on Tuesday, Thursday, Friday and Sunday, this week before today —
            # Strava's best efforts on the Tuesday footings (her critical speed, docs/coaching.md › « L’intensité »:
            # 3.6 m/s, D′ 140 m — the paces of her tickets on flat ground)
            await db.execute(delete(Activity).where(Activity.user_id == athlete.id))
            n = 0
            for week in range(11, -1, -1):
                for wd, name, minutes, km, up in ((0, "Footing du lundi", 36, 6.0, 30),
                                                  (1, "Footing du mardi", 42, 6.9, 40), (3, "Côtes au parc", 47, 7.2, 160),
                                                  (4, "Footing du vendredi", 38, 6.2, 30),
                                                  (6, "Sortie longue en forêt", 78 - 2 * week, 12.4, 320)):
                    day = monday - timedelta(weeks=week) + timedelta(days=wd)
                    if day >= today or (week == 1 and wd == 3) or (week == 0 and wd == 1):
                        continue  # last Thursday's session and this Tuesday's were skipped: « pas faite »
                    n += 1
                    garmin = GARMIN and week == 0 and wd == 0
                    db.add(Activity(user_id=athlete.id, strava_activity_id=None if garmin else 700000 + n,
                                    garmin_activity_id=990000 + n if garmin else None, name=name, sport_type="TrailRun"
                                    if wd in (3, 6) else "Run", start_date=datetime.combine(day, time(7), timezone.utc),
                                    distance=km * 1000, moving_time=minutes * 60, elapsed_time=minutes * 60 + 90,
                                    total_elevation_gain=up, average_heartrate=141, max_heartrate=168,
                                    average_speed=km * 1000 / (minutes * 60),
                                    raw_data={"utc_offset": 0, "via": "garmin_connect_api", "deviceName": "Forerunner 965"}
                                    if garmin else {"utc_offset": 0},
                                    best_efforts=best_efforts(3.6, 140, (400, 805, 1000, 1609, 5000), slower=week)
                                    if wd == 1 else None, laps=preview_laps(wd, minutes, km)))
            if GARMIN:
                from app.models.official_connection import OfficialConnection

                db.add(OfficialConnection(user_id=athlete.id, provider="garmin", provider_user_id="preview-garmin",
                                          access_token_encrypted=b"preview"))
            # yesterday, a run outside the plan (Wednesday is not one of her days)
            db.add(Activity(user_id=athlete.id, strava_activity_id=700900, name="Footing avec Léa", sport_type="Run",
                            start_date=datetime.combine(monday + timedelta(days=2), time(18), timezone.utc),
                            distance=5600, moving_time=35 * 60, elapsed_time=36 * 60, total_elevation_gain=25,
                            average_heartrate=134, max_heartrate=151, average_speed=5600 / (35 * 60),
                            raw_data={"utc_offset": 0}, laps=preview_laps(1, 35, 5.6)))
            route = (await db.execute(select(Route).where(Route.user_id == athlete.id))).scalars().first()
            route.name, route.race_date = "Trail des Crêtes", (today + timedelta(days=54)).isoformat()
            # an objective the athlete set on the race page (today's page marks its saves): « Objectif 5h00 »
            route.target_time_s, route.params_json = 5 * 3600, {"target_v": 2}
            await db.flush()
            # the plan was made 3 weeks ago: its past weeks are generated as they were then, then read against the runs
            start = today - timedelta(weeks=3)
            plan = await co.save_plan(db, athlete, co.Clock(datetime.now(timezone.utc), timezone.utc, start),
                                      route_id=route.id, days=[0, 1, 3, 4, 6], long_day=6, base=200)
            if PREP:
                sunday = monday + timedelta(days=27)
                db.add(Route(user_id=athlete.id, name="Semi des Lacs", race_date=sunday.isoformat(), start_hour=9,
                             start_minute=30, sport_type="trail", total_distance_km=21.4, total_elevation_gain=620,
                             created_at=datetime.combine(start, time(9), timezone.utc)))
                course = f"{route.id}|{round(route.total_distance_km or 0, 1)}|{round(route.total_elevation_gain or 0)}"
                plan.goal_state = {"route": route.id, "course": course, "history": [
                    [(start - timedelta(weeks=w)).isoformat(), s]
                    for w, s in ((4, 13980), (3, 13900), (2, 13930), (1, 13600), (0, 13440), (-1, 13260))]}
            goal = co.goal_of(await co.plan_route(db, plan), route.target_time_s)
            for week in cp.build(co.inputs(plan, goal), start):
                for s in week.sessions:
                    if start <= s.day < today:
                        db.add(CoachingSession(plan_id=plan.id, user_id=athlete.id, day=s.day, auto_day=s.day,
                                               kind=s.kind, minutes=s.minutes, structure=s.structure))
            await db.flush()
            state = await co.sync(db, plan, athlete)
            feel = {0: 3, 1: 2, 2: 3, 3: 4, 4: 3, 5: 2, 6: 3, 7: 4, 8: 3, 9: 3}
            done = [r for r in state.rows if r.status == co.DONE]
            for i, row in enumerate(done):
                # this week's run (Tuesday) waits for its debrief; the others have their ressenti
                row.ressenti = None if row.day >= monday else feel.get(i, 3)
            before = [r for r in done if r.day < monday]
            if before:  # last Sunday's long run: her note, her coach's comment
                before[-1].note = "Jambes lourdes au début, mieux après 20 minutes."
                before[-1].coach_comment = "Bien géré. Garde cette allure sur les côtes de jeudi."
            if CONSENT:
                from app.services import health_consent

                health_consent.record(athlete)
                athlete.health_consent_at = noon - timedelta(days=30)
            db.add(CoachingLink(athlete_id=athlete.id, coach_id=coach.id,
                                health_shared_at=noon if HEALTH else None))
            await co.sync(db, plan, athlete)
            # « Adapter mes séances à ma forme », turned on a week ago; this morning Santé's index reads low (the
            # last 7 nights' HRV far under its usual values): today's quality session becomes a footing and moves
            for row in (await db.execute(select(HealthMetric).where(
                    HealthMetric.user_id == athlete.id, HealthMetric.metric == "hrv",
                    HealthMetric.date > today - timedelta(days=7), HealthMetric.date <= today))).scalars():
                row.value = 40
            plan.form_on_at = noon - timedelta(days=7)
            await db.flush()
            state = await co.sync(db, plan, athlete, noon)
            # her coach removed next Friday's session: an available day without a session
            friday = monday + timedelta(days=11)
            await co.remove(db, next(r for r in state.rows if r.day == friday), today, noon)
            # « Mon agenda »: her work calendar, read this morning (the preview has no worker: the busy time a
            # reading would keep is written here) — meetings 9–12 and 14–17:30 on working days, next Tuesday full
            calendar = CoachingCalendar(
                user_id=athlete.id, status="ok", fetched_at=noon, checked_at=noon,
                url="https://calendar.google.com/calendar/ical/stella%40example.org/private-preview/basic.ics")
            db.add(calendar)
            await db.flush()
            for k in range(21):
                day = today + timedelta(days=k)
                if day.weekday() >= 5:
                    continue
                spans = [(6, 0, 21, 30)] if day == monday + timedelta(days=8) else [(9, 0, 12, 0), (14, 0, 17, 30)]
                for h1, m1, h2, m2 in spans:
                    db.add(CoachingBusy(user_id=athlete.id, calendar_id=calendar.id,
                                        start_at=datetime.combine(day, time(h1, m1), timezone.utc),
                                        end_at=datetime.combine(day, time(h2, m2), timezone.utc)))
            await db.flush()
            await co.sync(db, plan, athlete, noon)
            # « Je ne suis pas disponible ce jour »: next Sunday — its long run goes to another day of that week
            if hasattr(co, "set_off"):  # (the same fixture also draws the page of before, for its comparison)
                co.set_off(plan, monday + timedelta(days=13), True, today)
                await co.sync(db, plan, athlete, noon)
            if AI:
                await ai_adjustments(db, plan, athlete, monday, noon)
            if WATCH:
                await watch_state(db, plan, athlete, today, noon)
            # Rémi's plan, made this morning: five days, the long run on Sunday, 4 h 20 a week, his 10 km
            road_plan = await co.save_plan(
                db, road, co.Clock(noon, timezone.utc, today), route_id=None, days=[0, 1, 3, 4, 6], long_day=6,
                base=260, race=co.new_race(road.id, {
                    "race_name": "10 km de la Voie Verte", "race_date": (today + timedelta(days=33)).isoformat(),
                    "race_km": "10", "race_min": "45"}, cp.RUN, today),
                intent=cp.COURSE)
            await co.sync(db, road_plan, road, noon)
            cards = await card_accounts(db, today, noon)
            await db.commit()
            ids = {"athlete": athlete.id, "coach": coach.id, "new": new.id, "habit": habit.id, "story": story.id,
                   "road": road.id, **cards}
            app.state.coaching_ids = ids
            app.state.user_id = ids[AS]
            app.state.coaching_feed = plan.feed_token
        app.state.coaching_day = today.isoformat()
        yield


async def watch_state(db, plan, athlete, today, noon) -> None:
    """PF_COACHING_WATCH: Stella's official Garmin link (its permissions as said above) and, « on », the sessions of
    the next 14 days as the worker records them once sent (synthetic Garmin ids)."""
    from app.crypto import encrypt_secret
    from app.models.official_connection import OfficialConnection, WatchWorkout
    from app.services import watch_targets

    watch_targets.queue = lambda *a, **k: None  # nothing is ever sent from a preview
    scopes = "ACTIVITY_EXPORT HEALTH_EXPORT" + ("" if WATCH == "none" else " WORKOUT_IMPORT")
    conn = (await db.execute(select(OfficialConnection).where(OfficialConnection.user_id == athlete.id))).scalar()
    if conn is None:
        conn = OfficialConnection(user_id=athlete.id, provider="garmin", provider_user_id="preview-garmin",
                                  access_token_encrypted=encrypt_secret("preview"))
        db.add(conn)
    conn.access_token_encrypted = encrypt_secret("preview")  # readable: the link shows as connected
    conn.scopes, conn.status, conn.last_push_at = scopes, "active", noon
    conn.workouts_on_at = noon if WATCH == "on" else None
    await db.flush()
    if WATCH == "on":
        rows = await co.sessions_of(db, plan)
        for i, row in enumerate(watch_targets.eligible(rows, plan, today)):
            db.add(WatchWorkout(user_id=athlete.id, provider="garmin", session_id=row.id, day=row.day,
                                workout_id=5_000 + i, schedule_id=6_000 + i, payload_hash="0" * 64,
                                source_hash=watch_targets.source_hash(row), updated_at=noon))
        await db.flush()


async def ai_adjustments(db, plan, athlete, monday, noon) -> None:
    """Two adjustments written as services/plan_ai.apply writes the ones its validator kept (the session changed and
    marked, its PlanAdjustment with before, after and the reason), without a call."""
    from app.models.plan_ai import PlanAdjustment
    from app.services import plan_ai

    settings.PLAN_AI_ENABLED, settings.PLAN_AI_MODEL, settings.ANTHROPIC_API_KEY = True, "preview-model", "preview-key"
    plan_ai._send = lambda user_id: None  # never queued: no worker, no provider
    plan_ai.enqueue_sync = lambda user_id: None
    athlete.plan_ai_consent_at = noon - timedelta(days=9)
    rows = await co.sessions_of(db, plan)
    quality = next(r for r in rows if monday + timedelta(days=7) <= r.day < monday + timedelta(days=14)
                   and r.kind == cp.QUALITY and r.status == co.PLANNED and not cp.is_fixed(r.structure))
    long_run = next(r for r in rows if monday <= r.day < monday + timedelta(days=7) and r.kind == cp.LONG
                    and r.status == co.PLANNED)
    edits = []
    key, reps = (quality.structure or {}).get("key") or "seuil", None
    for step in (quality.structure or {}).get("steps") or []:
        if step.get("t") == "bloc":
            reps = int(step["reps"])
    _kind, minutes, structure = cp.quality_session(key, max(2, (reps or 3) - 1))
    edits.append((quality, quality.day - timedelta(days=1), minutes, structure, "move",
                  "Ta récupération est basse depuis 3 matins : ta séance passe à mercredi, avec une répétition de "
                  "moins."))
    edits.append((long_run, long_run.day, long_run.minutes - 10, {**cp.steady(long_run.minutes - 10, 2),
                                                                  "cible": {"hr": [118, 138]}}, "duration",
                  "Tes 2 dernières sorties longues étaient 9 bpm au-dessus de la zone : 10 min de moins, 118–138 bpm."))
    for row, day, minutes, structure, action, reason in edits:
        was = plan_ai.snapshot(row)
        row.day, row.minutes, row.structure = day, minutes, {**structure, plan_ai.AI_KEY: True}
        row.slot_min, row.slot_chosen, row.slot_flag = None, False, None
        co.touch(row, noon)
        await db.flush()
        db.add(PlanAdjustment(user_id=athlete.id, plan_id=plan.id, session_id=row.id, created_at=noon,
                              trigger="recuperation", action=action, day=day,
                              day_before=date.fromisoformat(was["day"]) if was["day"] != day.isoformat() else None,
                              before=was, after=plan_ai.snapshot(row), reason=reason))
    await db.flush()
    await co.sync(db, plan, athlete, noon)
    preview_chat()


def preview_chat() -> None:
    """« Discuter de mon plan » (PF_COACHING_AI=1): the task's answer written 3 s after the message by a fake
    provider, in this process — « malade » offers a pause, « chargée » a shorter easy run, anything else a sentence."""
    import asyncio
    import json
    from types import SimpleNamespace

    from app.services import chat_files, plan_chat

    files: dict[int, dict] = {}

    async def keep_file(message_id, kind, data):  # (no Redis here)
        files[message_id] = {"type": "document" if kind == chat_files.PDF else "image", "source": {}}

    async def read_file(message_id):
        return files.get(message_id)

    async def forget_files(ids):
        for i in ids:
            files.pop(i, None)

    chat_files.keep, chat_files.read, chat_files.forget = keep_file, read_file, forget_files

    class Fake:
        def __init__(self):
            self.messages = self

        async def count_tokens(self, **req):
            return SimpleNamespace(input_tokens=9000)

        async def create(self, **req):
            said_now = req["messages"][-1]["content"]
            dossier, asked = said_now[0]["text"], said_now[-1]["text"]
            d = json.loads(dossier.removeprefix("<dossier>").removesuffix("</dossier>"))
            said = {"answer": "Ta semaine reste dans tes habitudes : garde le rythme prévu.", "changes": [],
                    "pause_days": None}
            if "malade" in asked:
                said.update(answer="Repose-toi d’abord : on ne court pas avec de la fièvre. Si elle dure plus de 3 jours, "
                            "vois un médecin.", pause_days=3)
            elif "chargée" in asked:
                free = next(s for s in d["next_14_days"] if s["changeable"] and s["minutes"] > 30
                            and s["kind"] in ("footing", "recup"))
                said.update(draw="semaines", answer="Un peu : elle dépasse ta moyenne. Raccourcis un footing et garde "
                            "ta sortie longue.",
                            changes=[{"ref": free["ref"], "action": "duration", "minutes": 30,
                                      "reason": "Semaine au-dessus de ta moyenne : 30 min suffisent."}])
            elif "club" in asked:
                day = date.fromisoformat(d["today"])
                said.update(answer="C’est noté. Voici ta semaine avec le club.", club=[
                    {"date": (day + timedelta(days=n)).isoformat(), "minutes": m, "hard": True, "text": t}
                    for n, m, t in ([(0, 75, "")] if "planning" not in asked else [(5, 75, "6 × 1000 m"), (12, 90, "côtes")])])
            elif asked == plan_chat.FILE_ALONE:
                said.update(answer="Je vois le profil d’une course en montagne. Tu veux savoir si ton plan t’y prépare ?")
            elif "débrief" in asked:
                said.update(answer="Séance tenue : 36 min pour 36 prévues, à l’aise. Demain, garde ton footing tel quel.")
            await asyncio.sleep(3)
            return SimpleNamespace(stop_reason="end_turn", stop_details=None, usage=None,
                                   content=[SimpleNamespace(type="text", text=json.dumps(said))])

    async def answer(message_id):
        async with preview.factory() as db:
            await plan_chat.answer(db, message_id, ai=Fake())

    def queue(message_id):
        kept.add(task := asyncio.get_running_loop().create_task(answer(message_id)))
        task.add_done_callback(kept.discard)

    kept: set = set()
    plan_chat.queue = queue


def preview_laps(weekday: int, minutes: int, km: float) -> list[dict] | None:
    """The laps the athlete's watch recorded: the Thursday hills as their efforts (a warm-up, four 3-min climbs and
    their jogs down, a cool-down), the Tuesday footing by kilometre; none on the other days (their cells draw a plain
    block)."""
    if weekday == 3:
        out = [{"distance": 2300, "moving_time": 900, "average_heartrate": 132}]
        for _ in range(4):
            out += [{"distance": 780, "moving_time": 180, "average_heartrate": 166},
                    {"distance": 420, "moving_time": 180, "average_heartrate": 141}]
        rest = max(60, minutes * 60 - 900 - 8 * 180)
        return out + [{"distance": int(rest * 2.4), "moving_time": rest, "average_heartrate": 128}]
    if weekday in (0, 1):
        per = minutes * 60 / km
        return [{"distance": 1000, "moving_time": int(per * (1 + 0.03 * ((k % 3) - 1))), "average_heartrate": 140}
                for k in range(int(km))]
    return None


# 16 × 300 m at 5 m/s, jogged back at 2.7 m/s, between a warm-up and a cool-down: what a club's VMA evening records
# when its laps are pressed at each effort
CLUB_LAPS = ([{"distance": 2000, "moving_time": 720}] + [{"distance": 300, "moving_time": 60},
                                                         {"distance": 200, "moving_time": 75}] * 16
             + [{"distance": 1500, "moving_time": 540}])


async def card_accounts(db, today, noon) -> dict:
    """The three accounts of the run's card (see the module's docstring): their runs, their plans made on Monday (the
    sessions of Monday to yesterday as the generator wrote them then), read again this morning."""
    monday = cp.monday_of(today)
    wed = monday + timedelta(days=2)
    n = [900000]

    def run(user, day, minutes, km, name, laps=None, hour=7, hr=150):
        n[0] += 1
        return Activity(user_id=user.id, strava_activity_id=n[0], name=name, sport_type="Run",
                        start_date=datetime.combine(day, time(hour), timezone.utc), distance=km * 1000,
                        moving_time=minutes * 60, elapsed_time=minutes * 60 + 60, total_elevation_gain=40,
                        average_speed=km * 1000 / (minutes * 60), average_heartrate=hr, max_heartrate=184,
                        raw_data={"utc_offset": 0}, laps=laps)

    specs = {
        "club": ("Marc", [1, 2, 4, 5, 6], 300,
                 [(monday + timedelta(days=1), 52, 9.1, "Footing", None, 7), (wed, 95, 16.5, "VMA club", CLUB_LAPS, 19)]
                 + [(wed - timedelta(weeks=w), 90 + w, 15.8, "VMA club", CLUB_LAPS, 19) for w in (1, 2, 3, 5, 6, 8)]
                 + [(monday - timedelta(weeks=w) + timedelta(days=6), 100, 16.0, "Sortie longue", None, 9)
                    for w in range(1, 9)]),
        "dure": ("Inès", [1, 2, 3, 4, 5], 300,
                 [(monday + timedelta(days=1), 47, 8.4, "Fractionné", None, 7, 140),
                  (wed, 95, 16.5, "Séance au stade", None, 19, 165)]),
        "tranquille": ("Jules", [1, 3, 4, 6], 200,
                       [(monday + timedelta(days=1), 44, 7.6, "Footing", None, 7),
                        (wed, 40, 6.6, "Footing avec Tom", None, 18), (today, 80, 12.4, "Sortie avec Tom", None, 7)]),
    }
    ids = {}
    for key, (name, days, base, runs) in specs.items():
        user = User(firstname=name, email=f"{key}@example.org", email_verified=True, timezone="UTC")
        db.add(user)
        await db.flush()
        if key == "dure":
            user.max_heart_rate = 190  # confirmed: the « soutenu » zone from 152 bpm
        for day, minutes, km, title, laps, hour, *hr in runs:
            db.add(run(user, day, minutes, km, title, laps, hour, *hr))
        plan = await co.save_plan(db, user, co.Clock(noon - timedelta(days=today.weekday()), timezone.utc, monday),
                                  route_id=None, days=days, long_day=max(days) if 6 not in days else 6, base=base)
        for week in cp.build(co.inputs(plan, cp.Goal()), monday):
            for s in week.sessions:
                if monday <= s.day < today:
                    db.add(CoachingSession(plan_id=plan.id, user_id=user.id, day=s.day, auto_day=s.day, kind=s.kind,
                                           minutes=s.minutes, structure=s.structure))
        await db.flush()
        state = await co.sync(db, plan, user, noon)
        for row in state.rows:  # the sessions done before yesterday have their ressenti
            if row.status == co.DONE and row.day < wed:
                row.ressenti = 3
        ids[key] = user.id
    return ids


app = preview.app
app.router.lifespan_context = lifespan


@app.get("/__preview/coaching")
async def fixture():
    return {"synthetic": True, "as": AS, "day": app.state.coaching_day, "ids": app.state.coaching_ids,
            "feed": app.state.coaching_feed}


@app.post("/__preview/coaching/as/{who}")
async def sign_in_as(who: str):
    """This preview's signed-in account, changed on request (synthetic accounts of this temporary database only)."""
    app.state.user_id = app.state.coaching_ids[who]
    return {"synthetic": True, "as": who}


@app.post("/__preview/coaching/friends/{state}")
async def friends_fixture(state: str):
    """Coaching › Classement entre amis (docs/classement.md) for the account signed in — « on »: four friends, each
    with a plan and a week of their own (Carole 3 held of 3 and a run of five weeks, Adrien 2 of 4, Louis on a pause:
    no session, Maya 1 of 5 with one missed), and Inès's invitation waiting; « off »: none of it."""
    from app.models.coaching import CoachingPlan
    from app.models.friend import Friend, FriendLink
    from app.models.notification import Notification

    today = date.fromisoformat(app.state.coaching_day)
    monday = cp.monday_of(today)
    now = datetime.now(timezone.utc)
    weeks = {"carole": ("Carole", "Dubois", ["held", "held", "held"], 5), "adrien": ("Adrien", "Petit", ["held", "held", "ahead", "ahead"], 1),
             "louis": ("Louis", "Garcia", [], 0), "maya": ("Maya", "Roux", ["held", "missed", "ahead", "ahead", "ahead"], 0),
             "ines-amie": ("Inès", "Blanc", ["held"], 0)}
    async with preview.factory() as db:
        me = app.state.user_id
        old = (await db.execute(select(User).where(User.email.like("ami-%@example.org")))).scalars().all()
        for user in old:  # (SQLite here: no cascade)
            await db.execute(delete(CoachingSession).where(CoachingSession.user_id == user.id))
            await db.execute(delete(CoachingPlan).where(CoachingPlan.user_id == user.id))
            await db.execute(delete(Notification).where(Notification.user_id == user.id))
            await db.execute(delete(Friend).where((Friend.user_id == user.id) | (Friend.friend_id == user.id)))
            await db.delete(user)
        await db.execute(delete(Friend).where((Friend.user_id == me) | (Friend.friend_id == me)))
        await db.execute(delete(FriendLink).where(FriendLink.user_id == me))
        await db.flush()
        ids = {}
        if state == "on":
            for key, (first, last, dots, run) in weeks.items():
                user = User(firstname=first, lastname=last, email=f"ami-{key}@example.org", email_verified=True,
                            timezone="UTC")
                db.add(user)
                await db.flush()
                ids[key] = user.id
                plan = CoachingPlan(user_id=user.id, days="0,1,2,3,4,5,6", long_day=6, base_minutes=180,
                                    start_monday=monday - timedelta(weeks=8), generated_at=now)
                db.add(plan)
                await db.flush()
                ahead = [today + timedelta(days=i) for i in range(4)]
                behind = [monday + timedelta(days=i) for i in range((today - monday).days)]
                for i, dot in enumerate(dots):
                    day = ahead[i % len(ahead)] if dot == "ahead" else behind[i % len(behind)]
                    db.add(CoachingSession(plan_id=plan.id, user_id=user.id, day=day, kind="footing", minutes=45,
                                           status="done" if dot == "held" else "planned", manual=dot == "held"))
                for week in range(1, run + 1):
                    db.add(CoachingSession(plan_id=plan.id, user_id=user.id, day=monday - timedelta(weeks=week),
                                           kind="footing", minutes=45, status="done", manual=True))
                db.add(Friend(user_id=user.id, friend_id=me, created_at=now,
                              accepted_at=None if key == "ines-amie" else now))
        await db.commit()
    return {"synthetic": True, "friends": state, "ids": ids}


# « Mon agenda »'s Google Agenda and Outlook (services/coaching_accounts): off in this preview, as in production until
# their credentials are set. The visual check turns them on to see the two buttons, and adds a Google source whose
# access expired (« À reconnecter »), then puts everything back. Fake credentials: nothing here calls a provider.
AGENDA_SETTINGS = ("GOOGLE_CALENDAR_ENABLED", "GOOGLE_CALENDAR_CLIENT_ID", "GOOGLE_CALENDAR_CLIENT_SECRET",
                   "MICROSOFT_CALENDAR_ENABLED", "MICROSOFT_CALENDAR_CLIENT_ID", "MICROSOFT_CALENDAR_CLIENT_SECRET")
AGENDA_OFF = {key: getattr(settings, key) for key in AGENDA_SETTINGS}


@app.post("/__preview/coaching/agenda-accounts/{state}")
async def agenda_accounts(state: str):
    """« on »: both connectors configured (preview values); « reauth »: and a connected Google Agenda to reconnect;
    « off »: as before (no connector, no connected account)."""
    if state not in {"on", "reauth", "off"}:
        raise ValueError(state)
    for key in AGENDA_SETTINGS:
        setattr(settings, key, AGENDA_OFF[key] if state == "off" else
                True if key.endswith("_ENABLED") else f"preview-{key.lower()}")
    async with preview.factory() as db:
        athlete_id = app.state.coaching_ids["athlete"]
        await db.execute(delete(CoachingCalendar).where(CoachingCalendar.user_id == athlete_id,
                                                        CoachingCalendar.provider != "ical"))
        if state == "reauth":
            db.add(CoachingCalendar(user_id=athlete_id, provider="google", status="reauth"))
        await db.commit()
    return {"synthetic": True, "agenda_accounts": state}


# « Mon agenda » › « Calendrier de l’iPhone »: the source the app sends (no app in this preview: the visual check posts
# a reading as the page would, or sets the source here). « refused »: the phone refused access, never read; « off »:
# no iPhone source.
@app.post("/__preview/coaching/iphone/{state}")
async def iphone(state: str):
    if state not in {"refused", "off"}:
        raise ValueError(state)
    async with preview.factory() as db:
        athlete_id = app.state.coaching_ids["athlete"]
        await db.execute(delete(CoachingBusy).where(CoachingBusy.calendar_id.in_(
            select(CoachingCalendar.id).where(CoachingCalendar.user_id == athlete_id, CoachingCalendar.provider == "iphone"))))
        await db.execute(delete(CoachingCalendar).where(CoachingCalendar.user_id == athlete_id,
                                                        CoachingCalendar.provider == "iphone"))
        if state == "refused":
            db.add(CoachingCalendar(user_id=athlete_id, provider="iphone", status="phone"))
        await db.commit()
    return {"synthetic": True, "iphone": state}
