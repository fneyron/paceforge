"""Oura's and WHOOP's data in PaceForge under their terms (docs/official-connectors.md › « Oura », « WHOOP »): what
goes when the athlete lets the ring or the strap go, and where it is said that data came from WHOOP.

Deletion, as soon as no link to that provider remains for the athlete (`erase`): its health rows (HealthMetric) and
its stage intervals (HealthSample) of source « Oura » / « WHOOP ». Oura's « API and MCP Agreement » (8 June 2026):
§5(f) « delete all User Data relating to such User within seventy-two (72) hours » of a deletion request, and « upon
such User's termination or cancellation »; §3(m) never kept « beyond the duration strictly necessary ». WHOOP's « API
Terms of Use » (6 Oct 2026), §4: no « permanent copies of WHOOP Data ». Neither brings activities: nothing else goes.
Callers: « Déconnecter » (routers.official_connectors), the withdrawal of the health consent and the account's
deletion (every health row goes there anyway), and `sweep` (the official connectors' hourly round): rows a sync wrote
after the link went (a pull that finished late), and a link left « à reconnecter » for STALE_LINK_DAYS (a revocation
made on the provider's side looks like that), go within the hour.

Attribution: WHOOP's « Brand & Design Guidelines » (the PDF linked from developer.whoop.com/docs/developing/
design-guidelines, page « Attribution »): « Ensure that any data from WHOOP communicates it as such » (« Data by »,
« Imported from », « Powered by »): Santé says « Données fournies par WHOOP » under its heading while WHOOP's nights
are among what it reads. Text only: no logo (§5 « WHOOP Brand »: no brand element without written approval). Oura's
API brand guidelines ask for no attribution line: its nights say their source as every other's (the source name).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.health import HealthMetric, HealthSample
from app.models.official_connection import OfficialConnection

logger = logging.getLogger(__name__)

SOURCES = {"oura": "Oura", "whoop": "WHOOP"}  # the provider → the health rows' source (connectors.oura, whoop)
STALE_LINK_DAYS = 30  # a link « à reconnecter » with nothing received for this long is let go, its data with it
LINE = "Données fournies par WHOOP"


async def linked(db: AsyncSession, user_id: int, provider: str) -> bool:
    return bool(await db.scalar(select(exists().where(OfficialConnection.user_id == user_id,
                                                      OfficialConnection.provider == provider))))


async def erase(db: AsyncSession, user_id: int, provider: str, *, force: bool = False) -> int | None:
    """Delete this athlete's rows of that provider (module docstring). None, and nothing touched, while a link to it
    remains (unless `force`). Flushes, never commits. How many rows went."""
    if not force and await linked(db, user_id, provider):
        return None
    source = SOURCES[provider]
    n = 0
    for model in (HealthMetric, HealthSample):
        result = await db.execute(delete(model).where(model.user_id == user_id, model.source == source))
        n += getattr(result, "rowcount", 0) or 0
    await db.flush()
    if n:
        logger.info("%s data of user %d erased: %d rows", source, user_id, n)
    return n


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


async def sweep(db: AsyncSession, providers, now: datetime | None = None) -> dict:
    """The hourly safety net for these providers: rows of athletes with no link to them, and stale links with their
    rows. Commits per athlete (one failure never holds the others back)."""
    now = now or datetime.now(timezone.utc)
    limit = now - timedelta(days=STALE_LINK_DAYS)
    erased = released = 0
    for provider in providers:
        source = SOURCES[provider]
        holders = set((await db.execute(select(HealthMetric.user_id).distinct().where(
            HealthMetric.source == source))).scalars())
        holders |= set((await db.execute(select(HealthSample.user_id).distinct().where(
            HealthSample.source == source))).scalars())
        links = (await db.execute(select(OfficialConnection).where(
            OfficialConnection.provider == provider))).scalars().all()
        stale = set()
        for o in links:
            stamps = [t for t in (_aware(o.last_push_at), _aware(o.last_sync_at)) if t is not None]
            if o.status != "active" and (max(stamps) if stamps else _aware(o.created_at) or now) < limit:
                stale.add(o.user_id)
        orphans = holders - {o.user_id for o in links}
        for user_id in sorted(orphans | stale):
            try:
                if user_id in stale:
                    await db.execute(delete(OfficialConnection).where(
                        OfficialConnection.user_id == user_id, OfficialConnection.provider == provider))
                    released += 1
                await erase(db, user_id, provider, force=True)
                await db.commit()
                erased += 1
            except Exception:
                await db.rollback()
                logger.exception("%s data of user %d not erased (the next round tries again)", source, user_id)
    return {"erased": erased, "released": released}


# ── the profile's weight ────────────────────────────────────────────────────

async def profile_weight(db: AsyncSession, user_id: int, source: str, kg: float | None, via: str) -> dict:
    """The weight of the athlete's Oura or WHOOP profile (what they entered there): written when it differs from the
    last one of that source, dated the day it is read, WITHOUT a measurement time (neither API gives one: never
    ranked above a dated weigh-in, athlete_weight and sante_daily read only details.measured_at as one)."""
    from app.services.health import Daily, store_daily

    if kg is None or not 25 <= kg <= 300:
        return {}
    last = (await db.execute(select(HealthMetric.value).where(
        HealthMetric.user_id == user_id, HealthMetric.source == source, HealthMetric.metric == "weight")
        .order_by(HealthMetric.date.desc()).limit(1))).scalar()
    if last is not None and abs(float(last) - kg) < 0.05:
        return {"unchanged": 1}
    now = datetime.now(timezone.utc)
    return await store_daily(db, user_id, [Daily("weight", now.date(), round(kg, 2),
                                                 {"profile": True, "read_at": now.isoformat(), "via": via})], source)


# ── attribution (WHOOP) ─────────────────────────────────────────────────────

def whoop_line() -> dict:
    """What partials/data_source.html prints."""
    return {"source": "whoop", "line": LINE, "model": None, "name": "WHOOP"}


def whoop_clause(user_id: int, since_days: int = 120):
    """The EXISTS of « WHOOP's nights are among what this page reads » (Santé asks it with the others, one statement)."""
    since = datetime.now(timezone.utc) - timedelta(days=since_days)
    return exists().where(HealthMetric.user_id == user_id, HealthMetric.source == SOURCES["whoop"],
                          HealthMetric.date >= since.date())


def whoop_dict(nights) -> dict:
    return {"nights": bool(nights), "any": bool(nights), "line": whoop_line()}
