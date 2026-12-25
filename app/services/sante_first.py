"""Santé before any data (owner, 2026-12-25: « quand on se connecte pour la première fois santé est vide c'est un peu
contre intuitif non ? »): the page shows what it will look like — an example, said so — over the one thing to do, link a
source; once one is linked, the same example says the data are on their way (docs/navigation.md › « Première ouverture »)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.coros import CorosConnection
from app.models.mobile import MobileDevice
from app.models.official_connection import OfficialConnection
from app.models.user import User
from app.services import viz

# what each card of the page needs before it says something: a usual range takes 7 nights older than a week (nights.py:
# MIN_PROVISIONAL_NIGHTS, BASELINE_LAG), often there at once when the source sends its history
CARDS = (("sommeil", "Sommeil", "Dès ta première nuit"),
         ("vfc", "Récupération", "Avec deux semaines de nuits"),
         ("volume", "Entraînement", "Dès ta première sortie"))

ARRIVING = timedelta(days=1)  # a phone or an official link: past a day without a measure, nothing is on its way


# « Garde ta montre la nuit » (owner, 2026-12-25): said while the first nights are missing, then never again
FIRST_NIGHTS = 14  # two weeks of nights, as the Récupération card says above
NEW_DAYS = 30  # no night at all: said to a new account or a new link only, never to one who sleeps without a watch
STILL_WORN = timedelta(days=7)  # the first nights begun, then none for a week: a choice, not said again


def example_rings() -> list[dict]:
    """A morning as Santé draws it, an example wherever it is shown (the public page, Santé before any data)."""
    return [viz.ring("sommeil", .96, "96", "Sommeil", "suffisant", unit="%", tone="sleep",
                     aria="Exemple : sommeil à 96 % du repère de 8 heures"),
            viz.ring("recup", .72, "72", "Récupération", "habituelle", unit="%", tone="ok",
                     aria="Exemple : récupération 72 sur 100"),
            viz.ring("entrainement", .82, "82", "Entraînement", "comme d’habitude", unit="%",
                     aria="Exemple : entraînement à 82 % de ta semaine habituelle")]


async def link(db: AsyncSession, user: User, coros: dict) -> str | None:
    """« arriving »: a source just linked, its first data on their way; « quiet »: one linked that brought nothing (a
    permission refused, an account without activities); None: nothing linked. `coros`: its link, as Santé read it."""
    since = datetime.now(timezone.utc) - ARRIVING
    states = []
    if user.has_strava_linked:
        states.append(not user.initial_sync_done)
    if coros.get("connected") and not coros.get("needs_reauth"):
        states.append(bool(coros.get("syncing")) or not (coros.get("last_sync_at") or coros.get("last_error")))
    for row, live in ((OfficialConnection, OfficialConnection.status == "active"),
                      (MobileDevice, MobileDevice.token_hash.is_not(None))):
        count, fresh = (await db.execute(select(func.count(), func.count().filter(row.created_at > since)).where(
            row.user_id == user.id, live))).one()
        if count:
            states.append(bool(fresh))
    return ("arriving" if any(states) else "quiet") if states else None


async def first_view(db: AsyncSession, user: User, coros: dict) -> dict:
    return {"rings": example_rings(), "cards": CARDS, "link": await link(db, user, coros)}


async def nights_tip(db: AsyncSession, user: User, page: dict) -> dict | None:
    """{n, of}: the first nights measured so far, while Récupération still waits for them; None once it speaks, without
    a device linked (the page then offers to link one), and for who does not wear theirs at night."""
    worn = page.get("nights_worn")
    if not worn or page.get("state") or page.get("connect") or worn["n"] >= FIRST_NIGHTS:
        return None
    if worn["n"]:
        return {"n": worn["n"], "of": FIRST_NIGHTS} if page["today"] - worn["last"] <= STILL_WORN else None
    since = datetime.now(timezone.utc) - timedelta(days=NEW_DAYS)
    for owner, start in ((User.id, User.created_at), (CorosConnection.user_id, CorosConnection.connected_at),
                         (OfficialConnection.user_id, OfficialConnection.created_at),
                         (MobileDevice.user_id, MobileDevice.created_at)):
        if await db.scalar(select(func.count()).where(owner == user.id, start > since)):
            return {"n": 0, "of": FIRST_NIGHTS}
    return None
