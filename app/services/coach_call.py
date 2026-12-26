"""The coach's call (owner, 2026-12-26: « déclenche peut être même un appel comme Duolingo », « Il faut appeller la
personne chat ia et appel coach », then « Comment fait Duolingo ? Tu calque sur lui »).

The principle is Duolingo's, the character and the words are ours: the screen rings until one picks up, the coach
speaks first, one answers, and the coach is the one who hangs up. Neither Apple nor Google lets an app that is not a
phone ring like one (the call screen and the full-screen permission are for calls and alarms): the first reminder of
the day (services/rappels) is a notification, « Ton coach t'appelle », and the call is a screen of Coaching
(static/js/coach-call.js, partials/coach_call.html), at /coaching?appel=1.

The coach's lines are recorded once (static/audio/coach, an original voice, nobody's imitation) and said again to
everyone: no cost per call. The session is written on the screen, never spoken. Nothing about health.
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


@dataclass(frozen=True)
class Call:
    day: str
    session: str | None  # « Footing 45 min »: today's session still to do; None: nothing to do today
    sid: int | None
    first: tuple[str, str]
    answers: tuple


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
        return Call(today.isoformat(), None, None, REST, ())
    return Call(today.isoformat(), f"{cv.session_name(row)} {hm(row.minutes)}", row.id, ALLO, ANSWERS)
