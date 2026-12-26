"""The coach's call (owner, 2026-12-26: « déclenche peut être même un appel comme Duolingo », « Il faut appeller la
personne chat ia et appel coach », then « Comment fait Duolingo ? Tu calque sur lui »).

The principle is Duolingo's, the character and the words are ours: the screen rings until one picks up, the coach
speaks first, one answers, and the coach is the one who hangs up. Neither Apple nor Google lets an app that is not a
phone ring like one (the call screen and the full-screen permission are for calls and alarms): the first reminder of
the day (services/rappels) is a notification, « Ton coach t'appelle », and the call is a screen of Coaching
(static/js/coach-call.js, partials/coach_call.html), at /coaching?appel=1.

The coach's lines are recorded once (static/audio/coach, an original voice, nobody's imitation) and said again to
everyone: no cost per call. The session is written on the screen, never spoken. Nothing about health.

The spoken call (owner, 2026-12-26: « Et je n'ai pas pu discuter avec lui »): for the accounts named in
COACH_VOICE_USERS, picking up opens a live conversation with an ElevenLabs agent that has the same voice
(static/js/coach-call.js; the agent is set up in ElevenLabs, its id in COACH_VOICE_AGENT). It is told the session's
name and nothing else. Paid by the minute: capped per call, per athlete and for the site; anything that fails (the
microphone refused, the day's calls spent) falls back to the recorded call.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.models.user import User

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession

PATH = "/coaching?appel=1"
NAME = "Coach"
# the ringtone and the Android channel of the installed apps that hold them (mobile/src/reminders-native.ts)
SOUND, CHANNEL = "coach_call.wav", "appel"

# what the coach says: the file of static/audio/coach, and its words on the screen (read when the sound is off)
ALLO = ("allo", "Allô ? C’est ton coach. Dis donc, ta séance, elle va pas se faire toute seule ! Allez, on enfile les "
                "baskets, ou on la déplace. Mais on ne fait pas le mort !")
REST = ("repos", "Allô ? C’est ton coach. Rien au programme aujourd’hui. Repose-toi : ça aussi, c’est de "
                 "l’entraînement. Mais ne t’y habitue pas trop !")
# each answer: its button, what the coach says back, and what the screen does once he has hung up
ANSWERS = (
    ("go", "J’y vais 💪", "Ah, voilà ! Ça, c’est une réponse. Allez, file, et régale-toi !", "session"),
    ("move", "Je la déplace", "Bon. Ça arrive, même aux meilleurs. Choisis un autre jour. Mais je te surveille !",
     "session"),
    ("talk", "On en parle", "Tu veux discuter ? Très bien. Écris-moi tout, je t’écoute.", "chat"),
)


# what the live coach is told of the day when there is nothing to do
NOTHING = "aucune : jour de repos"


def voice_for(user: User) -> bool:
    """Whether the coach really talks with this athlete: an agent is set and the account is one of those named (a
    pilot: nobody while none is)."""
    from app.config import settings

    if not settings.COACH_VOICE_AGENT.strip():
        return False
    words = {w.strip().strip("'\"").lower() for w in settings.COACH_VOICE_USERS.split(",") if w.strip()}
    return str(user.id) in words or (user.email or "").strip().lower() in words


def _count(key: str) -> int | None:
    """One more call counted under `key` for a day; None when the count cannot be kept (then no call: it costs)."""
    from app.services import strava_state

    try:
        r = strava_state._redis()
        n = int(r.incr(strava_state.PREFIX + key))
        if n == 1:
            r.expire(strava_state.PREFIX + key, 2 * 86400)
        return n
    except Exception:
        return None


def voice_start(user: User, call: Call, now: datetime) -> dict | None:
    """What the page needs to start the spoken call, counted; None once the day's calls are spent (the athlete's, or
    the site's). Only the session's name leaves for ElevenLabs: no name, no e-mail, nothing of Santé."""
    from app.config import settings

    day = now.date().isoformat()
    total, mine = _count(f"coach-voice:{day}"), _count(f"coach-voice:{day}:{user.id}")
    if (total is None or mine is None or total > settings.COACH_VOICE_DAILY_TOTAL
            or mine > settings.COACH_VOICE_DAILY_PER_ATHLETE):
        return None
    return {"agent": settings.COACH_VOICE_AGENT.strip(), "seconds": settings.COACH_VOICE_SECONDS,
            "seance": call.session or NOTHING, "etat": "à faire aujourd’hui" if call.session else "repos"}


@dataclass(frozen=True)
class Call:
    day: str
    session: str | None  # « Footing 45 min »: today's session still to do; None: nothing to do today
    sid: int | None
    first: tuple[str, str]
    answers: tuple
    voice: bool = False  # the coach really talks with this athlete (voice_for)


async def of(db: AsyncSession, user: User, now: datetime | None = None) -> Call | None:
    """The call as it stands now for this athlete; None without a plan."""
    from app.services import coaching as co
    from app.services import coaching_view as cv
    from app.services import push_matin
    from app.services.viz import hm

    plan = await co.get_plan(db, user.id)
    if plan is None:
        return None
    today = (await co.clock(db, user, now)).today
    row = await push_matin._today(db, plan.id, today)
    if row is None:
        return Call(today.isoformat(), None, None, REST, (), voice_for(user))
    return Call(today.isoformat(), f"{cv.session_name(row)} {hm(row.minutes)}", row.id, ALLO, ANSWERS,
                voice_for(user))
