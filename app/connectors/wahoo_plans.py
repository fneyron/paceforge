"""Wahoo, the other way: the plan's coming sessions as structured workouts on the athlete's Wahoo (ELEMNT computers, RIVAL
watch), owner, 23 Dec 2026: « ça peut être garmin wahoo amazfit etc », then « connecte tout le monde ».

One more target of services/watch_targets (the same names as garmin_training), over the link wahoo_cloud makes. Off
until WAHOO_PLANS_ENABLED, set once the app's page in Wahoo's developer portal lists the scopes of `SCOPES`: asked for
before, they could make every connection fail. A link made before that keeps reading; Réglages offers to authorise it
again.

What Wahoo publishes (cloud-api.wahooligan.com and its plan-json-format.pdf 1.0.0, read 23 Dec 2026):
- a plan (POST, PUT, DELETE /v1/plans: a plan.json in base64, our external_id) sits in the athlete's library; a workout
  (/v1/workouts: name, workout_token, workout_type_id, starts, day_code, minutes, plan_id) puts it on a day. Here a
  record's workout_id is the plan, its schedule_id the workout.
- a planned workout shows on the devices from its day to six days ahead: WINDOW_DAYS.
- an interval ends on a time; its targets are ranges, only the first is shown.
- 422 also answers an app not approved for what it asks.
ASSUMED until a first real sending: an interval without a target is taken; a plan deleted and its workout deleted
leave nothing on the device; the day read from day_code (starts is noon UTC, the same date nearly everywhere).

The workout: garmin_training.steps, so the plan's own targets, by heart rate only: Wahoo's running workouts refused paces
(Intervals.icu's developer, April 2024) and every step must aim at the same thing. Each repetition is written out: a
repeat block would add a recovery after the last effort. A race is not sent: its day is not a workout.
"""
import base64
import hashlib
import json
import logging
import re
from datetime import date, datetime, timezone

import httpx

from app.connectors import base, wahoo_cloud
from app.connectors import garmin_training as gt

logger = logging.getLogger(__name__)

PROVIDER = "wahoo"
SCOPES = "workouts_write plans_read plans_write"  # asked with wahoo_cloud.SCOPES
WINDOW_DAYS = 7  # today and the six days after: what Wahoo shows
SCHEDULE_SAYS = True  # the workout repeats the plan's name and duration: written again with it
BIKING, RUNNING, OUTDOOR = 0, 1, 1  # workout_type_family, workout_type_location
RIDE_TYPE, RUN_TYPE = 0, 1  # workout_type_id (wahoo_cloud.WORKOUT_TYPES)
DAY_ZERO = date(2020, 1, 1)
INTENSITY = {"WARMUP": ("wu", "Échauffement"), "COOLDOWN": ("cd", "Retour au calme"), "RECOVERY": ("recover", "Récup"),
             "INTERVAL": ("active", "Effort"), "ACTIVE": ("active", "")}


def granted(scopes: str | None) -> bool:
    have = set(re.split(r"[\s,]+", scopes or ""))
    return set(SCOPES.split()) <= have


# ── the workout ─────────────────────────────────────────────────────────────

def sends(row) -> bool:
    from app.services import coaching_plan as cp

    return row.kind != cp.RACE


def _interval(step: dict, label: str | None = None) -> dict:
    kind, word = INTENSITY.get(step["intensity"], INTENSITY["ACTIVE"])
    out = {"name": label or word or "Séance", "exit_trigger_type": "time",
           "exit_trigger_value": int(step["durationValue"]), "intensity_type": kind}
    if step["targetType"] == "HEART_RATE":
        out["targets"] = [{"type": "hr", "low": int(step["targetValueLow"]), "high": int(step["targetValueHigh"])}]
    return out


def intervals(steps: list[dict]) -> list[dict]:
    out: list[dict] = []
    for step in steps:
        if step["type"] != "WorkoutRepeatStep":
            if step.get("durationValue"):
                out.append(_interval(step))
            continue
        reps = int(step["repeatValue"])
        for i in range(1, reps + 1):
            for child in step["steps"]:
                effort = child["intensity"] == "INTERVAL"
                if effort or i < reps:
                    out.append(_interval(child, f"Effort {i}/{reps}" if effort else None))
    return out


def workout(row, *, reference: float | None = None, critical=None, goal=None, pace_on: bool = False) -> dict:
    """What a session is at Wahoo: its plan.json and what its workout says."""
    from app.services import coaching_plan as cp

    bike = cp.is_bike(row.structure)
    if bike:
        critical = None  # a ride has no pace
    name = gt.name(row, goal)
    steps = gt.steps(row, reference=reference, critical=critical, goal=goal, pace_on=False)
    plan = {"header": {"name": name, "version": "1.0.0",
                       "description": gt.description(row, reference=reference, critical=critical, goal=goal),
                       "workout_type_family": BIKING if bike else RUNNING, "workout_type_location": OUTDOOR},
            "intervals": intervals(steps)}
    return {"external_id": f"paceforge-{row.id}", "name": name, "minutes": int(row.minutes),
            "workout_type_id": RIDE_TYPE if bike else RUN_TYPE, "plan": plan}


def digest(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# ── the calls ───────────────────────────────────────────────────────────────

class Stop(base.ConnectorError):
    """Wahoo cannot be asked now, or did not take the session: the rest waits for a later try."""


class Refused(base.ConnectorError):
    """403: the link does not let PaceForge write (any more)."""


class Rejected(base.ConnectorError):
    """Another 4xx: this session is not taken as it is written; the others are."""


class Gone(base.ConnectorError):
    """404 or 410: the plan or the workout is no longer at Wahoo."""


def _day_code(day: date) -> int:
    return (day - DAY_ZERO).days


class Api:
    """What services/watch_targets asks of a target. `payload` is the session at hand (watch_targets sets it): the
    workout that carries a plan says its name and duration too."""

    def __init__(self, db, conn, client: httpx.AsyncClient):
        self.db, self.conn, self.client = db, conn, client
        self.token: str | None = None
        self.calls = 0
        self.payload: dict = {}

    async def _send(self, method: str, path: str, **kw) -> httpx.Response:
        url = f"{wahoo_cloud.api_root()}{path}"
        if self.token is None:
            self.token = await base.access_token(self.db, self.conn, self.client)
        for attempt in (1, 2):
            self.calls += 1
            headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
            try:
                r = await self.client.request(method, url, headers=headers, **kw)
            except httpx.HTTPError as e:
                raise Stop("Wahoo ne répond pas pour l’instant.") from e
            if r.status_code != 401 or attempt == 2:
                break
            self.token = await base.access_token(self.db, self.conn, self.client, rejected=self.token)
        if r.status_code == 401:
            raise await base.mark_reauth(self.db, self.conn, wahoo_cloud.EXPIRED)
        if r.status_code == 403:
            raise Refused("Wahoo n’autorise pas l’envoi des séances.")
        if r.status_code in (404, 410) and method != "POST":
            raise Gone(str(r.status_code))
        if r.status_code >= 400:
            logger.warning("Wahoo %s %s answered %d: %s", method, path, r.status_code, r.text[:200])
            if r.status_code < 500 and r.status_code not in (408, 429):
                raise Rejected(f"Wahoo a refusé la séance ({r.status_code}) : {r.text[:200]}")
            raise Stop(f"Wahoo répond {r.status_code}.")
        return r

    @staticmethod
    def _items(r: httpx.Response, key: str) -> list[dict]:
        try:
            body = r.json()
        except ValueError as e:
            raise Stop("Wahoo a renvoyé une réponse illisible.") from e
        items = body.get(key) if isinstance(body, dict) else body
        return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []

    @staticmethod
    def _id(r: httpx.Response) -> int:
        try:
            return int(r.json()["id"])
        except (ValueError, KeyError, TypeError) as e:
            raise Stop("Wahoo n’a pas renvoyé la séance créée.") from e

    @staticmethod
    def _plan_form(payload: dict) -> dict:
        content = base64.b64encode(json.dumps(payload["plan"], ensure_ascii=False).encode()).decode()
        return {"plan[file]": f"data:application/json;base64,{content}", "plan[filename]": "plan.json",
                "plan[provider_updated_at]": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")}

    def _workout_form(self, plan_id: int, day: date) -> dict:
        p = self.payload
        return {"workout[name]": p["name"], "workout[workout_token]": p["external_id"],
                "workout[workout_type_id]": str(p["workout_type_id"]), "workout[starts]": f"{day.isoformat()}T12:00:00.000Z",
                "workout[day_code]": str(_day_code(day)), "workout[minutes]": str(p["minutes"]),
                "workout[plan_id]": str(plan_id)}

    async def create(self, payload: dict) -> int:
        """The plan made, or written again when Wahoo already holds this session's (an answer lost)."""
        ours = payload["external_id"]
        held = self._items(await self._send("GET", "/v1/plans", params={"external_id": ours}), "plans")
        for plan in held:
            if plan.get("external_id") == ours and not plan.get("deleted") and plan.get("id"):
                await self.update(int(plan["id"]), payload)
                return int(plan["id"])
        return self._id(await self._send("POST", "/v1/plans", data={**self._plan_form(payload),
                                                                    "plan[external_id]": ours}))

    async def update(self, workout_id: int, payload: dict) -> None:
        await self._send("PUT", f"/v1/plans/{workout_id}", data=self._plan_form(payload))

    async def delete(self, workout_id: int) -> None:
        await self._send("DELETE", f"/v1/plans/{workout_id}")

    async def schedule(self, workout_id: int, day: date) -> int:
        """The workout that puts the plan on its day, or the one already there (an answer lost)."""
        latest = self._items(await self._send("GET", "/v1/workouts", params={"page": 1, "per_page": 30}), "workouts")
        for w in latest:
            if w.get("workout_token") == self.payload["external_id"] and not w.get("workout_summary") and w.get("id"):
                await self.reschedule(int(w["id"]), workout_id, day)
                return int(w["id"])
        return self._id(await self._send("POST", "/v1/workouts", data=self._workout_form(workout_id, day)))

    async def _still_planned(self, schedule_id: int) -> None:
        """Gone once the athlete did it: a workout with its summary is their activity, never rewritten nor deleted."""
        r = await self._send("GET", f"/v1/workouts/{schedule_id}")
        try:
            done = bool(r.json().get("workout_summary"))
        except (ValueError, AttributeError) as e:
            raise Stop("Wahoo a renvoyé une réponse illisible.") from e
        if done:
            raise Gone("done")

    async def reschedule(self, schedule_id: int, workout_id: int, day: date) -> None:
        await self._still_planned(schedule_id)
        form = self._workout_form(workout_id, day)
        await self._send("PUT", f"/v1/workouts/{schedule_id}", data=form)

    async def unschedule(self, schedule_id: int) -> None:
        await self._still_planned(schedule_id)
        await self._send("DELETE", f"/v1/workouts/{schedule_id}")

    async def permissions(self) -> str | None:
        """After a 403: the link reads as before, and no longer writes (Réglages offers the authorisation again)."""
        return " ".join(s for s in (self.conn.scopes or "").split() if s not in SCOPES.split())
