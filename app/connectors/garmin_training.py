"""Garmin's Training API: a Coaching session as a structured RUNNING workout, scheduled on its day in the athlete's
Garmin Connect calendar (app/services/watch_targets runs it; docs/official-connectors.md › « Contrat Garmin »).

The API (enabled for PaceForge's application on Garmin's portal on 8 Dec 2026): POST /workout → its workoutId, POST
/schedule {workoutId, date} → the scheduleId (a bare integer), PUT / DELETE on each by id, with the athlete's OAuth
token (the wellness one) and the permission WORKOUT_IMPORT granted on Garmin's consent page; without it every call
answers 412.

What the payload's shape and units rest on (public sources, read 8 Dec 2026; the report of the branch lists them):
- a repeat is a « WorkoutRepeatStep » (REPEAT_UNTIL_STEPS_CMPLT, repeatValue = the repetitions) whose children are in
  its own `steps`; stepOrder counts every step in order, the repeat before its children;
- a TIME duration is in seconds; a HEART_RATE target is targetValueLow / targetValueHigh in bpm;
- PACE: metres per second, the slow pace as the low value — read so by two integrations, but no PaceForge pace is
  sent until a real watch shows it right (settings.GARMIN_TRAINING_PACE, off);
- workoutProvider and workoutSourceId at most 20 characters; a workout's description at most 1024, a step's 512
  (Garmin truncates); an update carries the workoutId of its path; ownerId is never sent.

The mapping (`workout`), from the session as the day's « Prévu » writes it (coaching_screen.plan_lines):
- the name as the calendar names it: « Footing 30 min », « Sortie longue 1h10 », « Fartlek 5 × 2 min », the fixed
  session's own name and duration, the race's name;
- the description: the session's line as the calendar feed and « Prévu » say it (its blocks, a climb to aim at, its
  target or, without a number, the feel: « Facile : tu peux tenir une conversation. »);
- the steps: warm-up, the efforts in a repeat block with their recoveries (none after the last one: skipLastRestStep),
  cool-down, each a TIME duration. A heart-rate range is a step's target where « Prévu » prints one as a plain range
  (the easy runs, a warm-up, a cool-down, the « soutenu » efforts); the « vite » efforts' range is reached by the end
  of the effort (« en fin d'effort »): a target would make the watch alert during the first minutes, it is said in
  the step's words instead; the efforts under 3 min keep the feel. Without a number the target is OPEN and the step
  says the feel;
- hills: the efforts « En côte, à l'effort », the recoveries « Récup en descente », never a pace;
- the fixed session (a club's): one step of its duration, open, « Son contenu est le tien. »;
- the race day: one open step named after the race, no duration (the race lasts what it lasts).
"""
import asyncio
import hashlib
import json
import logging
import math

import httpx

from app.config import settings
from app.connectors import base

logger = logging.getLogger(__name__)

PROVIDER = "garmin"
PROVIDER_NAME = "PaceForge"  # workoutProvider and workoutSourceId (≤ 20 characters)
NAME_MAX, DESCRIPTION_MAX, STEP_MAX = 60, 1024, 512  # the name's: choix pratique (a watch's line); the others Garmin's
API_PATHS = {"workout": "/training-api/workout", "schedule": "/training-api/schedule"}
PACE_ROOM_S = 5  # choix pratique: s/km on either side of a single pace a person chose
SPACING_S = 0.5  # choix pratique: between two calls to Garmin, never a burst (tests set it to 0)


def urls() -> dict[str, str]:
    api = settings.GARMIN_CONNECT_API_BASE_URL.rstrip("/")
    return base.endpoints({key: api + path for key, path in API_PATHS.items()}, settings.GARMIN_CONNECT_URLS)


def granted(scopes: str | None) -> bool:
    """The link's permissions include WORKOUT_IMPORT (unknown permissions: not granted)."""
    from app.connectors import garmin_connect

    return garmin_connect.can_send(scopes)


# ── the words, as a watch shows them ────────────────────────────────────────

def plain(text: str | None, limit: int) -> str:
    """French typography a watch font may not hold made plain (the narrow and plain no-break spaces, the word joiner,
    the en dash, the curly apostrophe), the spaces collapsed, held to `limit` characters."""
    out = (text or "").replace(" ", " ").replace(" ", " ").replace("⁠", "").replace("–", "-")
    out = out.replace("’", "'")
    out = " ".join(out.split(" "))
    while "  " in out:
        out = out.replace("  ", " ")
    out = out.strip()
    return out if len(out) <= limit else out[:limit - 1].rstrip() + "…"


# ── the mapping ─────────────────────────────────────────────────────────────

def _zone_range(reference: float | None, level: int) -> tuple[int, int] | None:
    """The bpm range « Prévu » prints for a steady level (the app's zones: cp.HR_ZONES), None without a maximum."""
    from app.services import coaching_plan as cp
    from app.services import coaching_view as cv

    rows, zones = cv.hr_rows(reference), cp.HR_ZONES.get(min(level, 3))
    if not rows or not zones:
        return None
    return int(rows[zones[0] - 1]["low"]), int(rows[zones[1] - 1]["high"])


def _fast_range(reference: float | None) -> tuple[int, int] | None:
    from app.services import coaching_plan as cp

    if not reference:
        return None
    lo, hi = (math.ceil(reference * p / 100) for p in cp.HR_FAST)
    return lo, hi


def _bpm(r: tuple[int, int]) -> str:
    return f"{r[0]}-{r[1]} bpm"


def _pace_target(aim: tuple[float, float]) -> tuple[float, float]:
    """(slow, fast) s/km for a watch: one single pace is given PACE_ROOM_S on either side, or it would alert at every
    step."""
    fast, slow = min(aim), max(aim)
    return (slow + PACE_ROOM_S, fast - PACE_ROOM_S) if slow == fast else (slow, fast)


def _speed(seconds_per_km: float) -> float:
    return round(1000 / seconds_per_km, 3)


def name(row, goal=None) -> str:
    """The workout's name as the calendar names it."""
    from app.services import coaching_plan as cp
    from app.services import coaching_view as cv
    from app.services.viz import hm, num

    structure = row.structure or {}
    if row.kind == cp.RACE:
        return plain((goal.name if goal is not None and goal.name else None) or structure.get("text") or "Course",
                     NAME_MAX)
    bloc = next((s for s in structure.get("steps") or [] if s.get("t") == "bloc"), None)
    key = str(structure.get("key"))
    if bloc is not None and key in cv.NAME_BY_KEY:
        return plain(f"{cv.NAME_BY_KEY[key]} {int(bloc.get('reps') or 0)} × {num(float(bloc.get('effort') or 0))} min",
                     NAME_MAX)
    return plain(f"{cp.title(row.kind, structure)} {hm(row.minutes)}", NAME_MAX)


def _step(order: int, intensity: str, description: str, seconds: float | None = None,
          hr: tuple[int, int] | None = None, pace: tuple[float, float] | None = None, metres: int = 0) -> dict:
    """One WorkoutStep: a TIME duration (OPEN without one; `metres`: a DISTANCE), a heart-rate or pace target (OPEN
    without)."""
    step: dict = {"type": "WorkoutStep", "stepOrder": order, "intensity": intensity,
                  "description": plain(description, STEP_MAX)}
    if metres:
        step.update(durationType="DISTANCE", durationValue=float(metres))
    elif seconds:
        step.update(durationType="TIME", durationValue=float(round(seconds)))
    else:
        step.update(durationType="OPEN")
    if pace is not None:  # (slow s/km, fast s/km): the slow pace is the low speed
        step.update(targetType="PACE", targetValueLow=_speed(pace[0]), targetValueHigh=_speed(pace[1]))
    elif hr is not None:
        step.update(targetType="HEART_RATE", targetValueLow=float(hr[0]), targetValueHigh=float(hr[1]))
    else:
        step.update(targetType="OPEN")
    return step


def steps(row, *, reference: float | None, critical=None, goal=None, pace_on: bool = False,
          by_distance: bool = False) -> list[dict]:
    """The session's steps (see the module's docstring). `reference`: the athlete's maximum heart rate (None: no
    heart-rate target); `critical`: their critical speed (the words' paces; a target only with `pace_on`).
    `by_distance`: an effort written as a distance ends at its metres (COROS, whose tools say so); without, at the
    time it takes at its pace, the distance said in its words (Garmin and Wahoo: never tried with a distance)."""
    from app.services import coaching_pace as pace
    from app.services import coaching_plan as cp
    from app.services import coaching_screen as cs_
    from app.services import coaching_view as cv
    from app.services.viz import dplus

    structure = row.structure or {}
    kind = row.kind
    order = 0

    def nxt() -> int:
        nonlocal order
        order += 1
        return order

    if kind == cp.RACE:
        return [_step(nxt(), "ACTIVE", name(row, goal))]
    if cp.is_held(structure) or cp.is_declared(structure):
        said = cs_.FIXED_LINE + "." + (f" {structure['note']}" if structure.get("note") else "")
        if cp.is_event(structure):
            said = cp.describe(kind, structure)
        return [_step(nxt(), "ACTIVE", said, row.minutes * 60)]
    cible = structure.get("cible") or {}
    aim_pace: tuple[float, float] | None = (float(cible["pace"][0]), float(cible["pace"][1])) if len(
        cible.get("pace") or ()) == 2 else None
    aim_hr: tuple[int, int] | None = (int(cible["hr"][0]), int(cible["hr"][1])) if len(
        cible.get("hr") or ()) == 2 else None
    climb = cv.climb_of(row)
    blocs = any(s.get("t") == "bloc" for s in structure.get("steps") or [])
    if kind == cp.FOOTING and not blocs and critical is not None and not aim_pace \
            and cp.main_level(kind, structure) == 3:  # a footing a person made « soutenu »: the threshold's pace
        aim_pace = pace.threshold(critical)
    out: list[dict] = []
    for st in structure.get("steps") or []:
        t, level = st.get("t"), int(st.get("level") or 2)
        if t == "bloc" and st.get("parts") and not cp.is_bike(structure):
            # efforts chained, a distance, a typed pace (coaching_plan.custom_session): one step per effort
            reps, parts = int(st.get("reps") or 0), cp.parts_of(st)
            if reps < 1:
                continue
            chain: list[tuple] = []
            for i, p in enumerate(parts):
                plevel = int(p.get("level") or 3)
                words, hr, speed, band = [], None, None, None
                if kind == cp.HILLS:
                    words.append("En côte, à l'effort.")
                elif p.get("pace"):
                    band = (float(p["pace"]), float(p["pace"]))
                    words.append(f"{int(p['m'])} m en {cp.clock(p['s'])}, allure {cp.pace_said(p['pace'])} /km."
                                 if p.get("m") else f"Allure {cp.pace_said(p['pace'])} /km sur le plat.")
                elif critical is not None and plevel >= 3:
                    band = pace.vo2max(critical) if plevel >= 4 else pace.threshold(critical)
                    words.append(f"Allure {cv.pace_range(min(band), max(band))} /km sur le plat.")
                else:
                    words.append(cp.FEEL.get(plevel, cp.FEEL[3]))
                if p.get("m") and not p.get("pace"):
                    words.insert(0, f"{int(p['m'])} m.")
                if band and pace_on:
                    speed = _pace_target((min(band), max(band)))
                if p["s"] / 60 < cp.LAG_MIN:
                    words.append(cs_.SHORT_HR[:1].upper() + cs_.SHORT_HR[1:] + ".")
                elif plevel >= 4:
                    r = _fast_range(reference)
                    if r:
                        words.append(f"Cardio en fin d'effort : {_bpm(r)}.")
                else:
                    hr = _zone_range(reference, plevel)
                    if hr:
                        words.append(f"Cardio {_bpm(hr)}.")
                chain.append(("INTERVAL", " ".join(words), p["s"], hr, speed,
                                 int(p["m"]) if by_distance and p.get("m") else 0))
                if p.get("recup") and (reps > 1 or i < len(parts) - 1):
                    chain.append(("RECOVERY", "Récup en descente." if kind == cp.HILLS else "Trot.", p["recup"],
                                     None, None, 0))
            if reps == 1:
                out += [_step(nxt(), *c) for c in chain]
                continue
            group: dict = {"type": "WorkoutRepeatStep", "stepOrder": nxt(), "repeatType": "REPEAT_UNTIL_STEPS_CMPLT",
                           "repeatValue": reps, "skipLastRestStep": True}
            group["steps"] = [_step(nxt(), *c) for c in chain]
            out.append(group)
        elif t == "bloc":
            reps, effort, recov = int(st.get("reps") or 0), float(st.get("effort") or 0), float(st.get("recup") or 0)
            if reps < 1 or effort <= 0:
                continue
            words, hr, speed = [], None, None
            if kind == cp.HILLS:
                words.append("En côte, à l'effort.")
            fast = level >= 4
            if kind == cp.QUALITY and level >= 3:
                band = None
                if aim_pace:
                    band = aim_pace
                elif critical is not None:
                    band = pace.vo2max(critical) if fast else pace.threshold(critical)
                if band:
                    fast_s, slow_s = min(band), max(band)
                    words.append(f"Allure {cv.pace_range(fast_s, slow_s)} /km sur le plat.")
                    if pace_on:
                        speed = _pace_target((fast_s, slow_s))
            if speed is None and not any(w.startswith("Allure") for w in words) and kind != cp.HILLS:
                words.append(cp.FEEL.get(level, cp.FEEL[3]))
            if effort < cp.LAG_MIN:
                words.append(cs_.SHORT_HR[:1].upper() + cs_.SHORT_HR[1:] + ".")
            elif fast:
                r = aim_hr if aim_hr and reference else _fast_range(reference)
                if r:
                    words.append(f"Cardio en fin d'effort : {_bpm(r)}.")
            else:
                hr = aim_hr if aim_hr and reference else _zone_range(reference, level)
                if hr:
                    words.append(f"Cardio {_bpm(hr)}.")
            if not words:
                words.append(cv.feel(kind, structure))
            said = " ".join(words)
            if reps == 1:
                out.append(_step(nxt(), "INTERVAL", said, effort * 60, hr, speed))
                continue
            repeat: dict = {"type": "WorkoutRepeatStep", "stepOrder": nxt(), "repeatType": "REPEAT_UNTIL_STEPS_CMPLT",
                            "repeatValue": reps, "skipLastRestStep": True}
            children = [_step(nxt(), "INTERVAL", said, effort * 60, hr, speed)]
            if recov > 0:
                children.append(_step(nxt(), "RECOVERY", "Récup en descente." if kind == cp.HILLS else "Trot.",
                                      recov * 60))
            repeat["steps"] = children
            out.append(repeat)
        elif st.get("min"):
            minutes = float(st["min"])
            main = t not in cs_.STEP_WORD and not blocs
            intensity = ("WARMUP" if t == "echauffement" else "COOLDOWN" if t == "retour"
                         else "RECOVERY" if t == "recup" else "ACTIVE")
            words, speed = [], None
            if main and aim_pace:
                words.append(f"Allure {cv.pace_range(min(aim_pace), max(aim_pace))} /km sur le plat.")
                if pace_on:
                    speed = _pace_target(aim_pace)
            elif level <= 2 and critical is not None and not climb:
                words.append(f"Pas plus vite que {cv.pace_label(pace.easy_cap(critical))} /km.")
            elif climb and kind == cp.LONG and main:
                words.append(f"À l'effort, vise {dplus(climb)}.")
            hr = aim_hr if main and aim_hr and reference else _zone_range(reference, level)
            if hr:
                words.append(f"Cardio {_bpm(hr)}.")
            if not words:
                words.append(cs_.WARM_FEEL if t == "echauffement" else cs_.COOL_FEEL if t == "retour"
                             else cp.FEEL[level] if blocs else cv.feel(kind, structure))
            out.append(_step(nxt(), intensity, " ".join(words), minutes * 60, hr, speed))
    if not out:  # a structure without steps: the session's duration, open
        out.append(_step(nxt(), "ACTIVE", cv.feel(kind, structure), row.minutes * 60))
    return out


def description(row, *, reference: float | None, critical=None, goal=None) -> str:
    """The session's line, as the calendar feed and the day's « Prévu » say it."""
    from app.services import coaching_ics as ics
    from app.services import coaching_view as cv

    from app.services import coaching_plan as cp

    if cp.is_held(row.structure) or cp.is_declared(row.structure):  # its content is the athlete's: no feel, no target
        return plain((row.structure or {}).get("text") or cp.FIXED_TEXT, DESCRIPTION_MAX)
    parts = [ics.description(row, "").strip(), cv.guidance(row.kind, row.structure, reference, critical, goal)]
    said = []
    for part in (p.strip() for text in parts for p in text.split("\n")):
        if part:
            part = part[:1].upper() + part[1:]
            said.append(part if part.endswith((".", "!", "?", "…")) else part + ".")
    return plain(" ".join(said), DESCRIPTION_MAX)


def workout(row, *, reference: float | None, critical=None, goal=None, pace_on: bool = False) -> dict:
    """The Workout sent for a session (never its workoutId: `with_id` adds it for an update)."""
    from app.services import coaching_plan as cp

    minutes = (goal.race_minutes if row.kind == cp.RACE and goal is not None and goal.race_minutes else row.minutes)
    bike = cp.is_bike(row.structure)  # a ride (docs/coaching.md › « Le vélo »): a cycling workout, never a pace
    if bike:
        critical, pace_on = None, False
    return {"workoutName": name(row, goal),
            "description": description(row, reference=reference, critical=critical, goal=goal),
            "sport": "CYCLING" if bike else "RUNNING", "estimatedDurationInSecs": int(round(float(minutes) * 60)),
            "workoutProvider": PROVIDER_NAME, "workoutSourceId": PROVIDER_NAME,
            "steps": steps(row, reference=reference, critical=critical, goal=goal, pace_on=pace_on)}


def digest(payload: dict) -> str:
    """The payload's hash: nothing is sent again while it is the same."""
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# ── the calls ───────────────────────────────────────────────────────────────

class Stop(base.ConnectorError):
    """Garmin cannot be asked now (a 429, a 5xx, a timeout): the rest waits for a later try."""


class Refused(base.ConnectorError):
    """412: the link does not grant WORKOUT_IMPORT (any more)."""


class Rejected(base.ConnectorError):
    """Another 4xx: this session is not taken as it is written; the others are."""


class Gone(base.ConnectorError):
    """404 (or 403 on a read): the workout or schedule is no longer at Garmin."""


class Api:
    """The Training API for one link: sequential calls (SPACING_S apart), the token refreshed once on a 401
    (base.access_token: one refresh per link, the rotated pair committed at once)."""

    def __init__(self, db, conn, client: httpx.AsyncClient):
        self.db, self.conn, self.client = db, conn, client
        self.token: str | None = None
        self.calls = 0

    async def _send(self, method: str, url: str, body=None) -> httpx.Response:
        if self.token is None:
            self.token = await base.access_token(self.db, self.conn, self.client)
        for attempt in (1, 2):
            if self.calls:
                await asyncio.sleep(SPACING_S)
            self.calls += 1
            headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
            try:
                r = await self.client.request(method, url, json=body, headers=headers)
            except httpx.HTTPError as e:
                raise Stop("Garmin Connect ne répond pas pour l’instant.") from e
            if r.status_code == 401 and attempt == 1:
                self.token = await base.access_token(self.db, self.conn, self.client, rejected=self.token)
                continue
            if r.status_code == 401:
                raise base.ConnectorAuthError(base.module(PROVIDER).EXPIRED)
            if r.status_code == 412:
                raise Refused("Garmin Connect n’autorise pas l’envoi des séances.")
            if r.status_code == 429 or r.status_code >= 500:
                raise Stop(f"Garmin Connect répond {r.status_code}.")
            if r.status_code in (403, 404) and method != "POST":
                raise Gone(str(r.status_code))
            if r.status_code >= 400:
                logger.warning("Garmin Training API %s answered %d: %s", method, r.status_code, r.text[:200])
                raise Rejected(f"Garmin Connect a refusé la séance ({r.status_code}) : {r.text[:200]}")
            return r
        raise Stop("unreachable")  # pragma: no cover

    async def create(self, payload: dict) -> int:
        r = await self._send("POST", urls()["workout"], payload)
        try:
            wid = int(r.json()["workoutId"])
        except (ValueError, KeyError, TypeError) as e:
            raise Stop("Garmin Connect n’a pas renvoyé la séance créée.") from e
        return wid

    async def update(self, workout_id: int, payload: dict) -> None:
        await self._send("PUT", f"{urls()['workout']}/{workout_id}", {**payload, "workoutId": workout_id})

    async def delete(self, workout_id: int) -> None:
        await self._send("DELETE", f"{urls()['workout']}/{workout_id}")

    async def schedule(self, workout_id: int, day) -> int:
        r = await self._send("POST", urls()["schedule"], {"workoutId": workout_id, "date": day.isoformat()})
        try:
            body = r.json()
            sid = int(body["scheduleId"] if isinstance(body, dict) else body)
        except (ValueError, KeyError, TypeError) as e:
            raise Stop("Garmin Connect n’a pas renvoyé la date de la séance.") from e
        return sid

    async def reschedule(self, schedule_id: int, workout_id: int, day) -> None:
        await self._send("PUT", f"{urls()['schedule']}/{schedule_id}",
                         {"scheduleId": schedule_id, "workoutId": workout_id, "date": day.isoformat()})

    async def unschedule(self, schedule_id: int) -> None:
        await self._send("DELETE", f"{urls()['schedule']}/{schedule_id}")

    async def permissions(self) -> str | None:
        """The link's permissions read again (after a 412), as one space-separated string."""
        from app.connectors import garmin_connect

        url = garmin_connect.urls()["permissions"]
        try:
            r = await self.client.get(url, headers={"Authorization": f"Bearer {self.token}",
                                                    "Accept": "application/json"})
            perms = garmin_connect.parse_permissions(r.json()) if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None
        return " ".join(perms) if perms is not None else None
