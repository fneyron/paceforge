"""Garmin data in PaceForge under the « Garmin Connect Developer Program Agreement » (accepted 4 Dec 2026): where it
is said that data came from Garmin, and from which device (art. 6.2, 6.4, 6.5: the « Garmin API Brand Guidelines »,
developer.garmin.com/brand-guidelines/api-brand-guidelines/, their PDF « V 6.30.2025 », read 2026-12-04).

What the guidelines require, and how this module answers them (docs/official-connectors.md › « Contrat Garmin »):
- the wording « Garmin [device model] », or « Garmin » alone when the API gives no model: `name`; never another
  form, never the tag logo (the guidelines allow text alone: « or simply be listed in appropriately sized text »);
- title-level and secondary views: the line right under the view's heading, above the fold, never in a tooltip, a
  footnote or a fold; a multi-entry view (a list, the calendar) may carry it once in its header, or per entry;
- combined or derived data (Santé's indices, the recovery line, the load): Garmin listed as a data source, never
  as the author of a model (« Calculé à partir de données d’appareils Garmin », the guidelines' « Insights derived
  in part from Garmin device-sourced data »);
- exports: the attribution beside the data (data_export).

Only data that came through the official connector (connectors/garmin_connect.py) is attributed: its activities
carry raw_data.via = VIA, its health rows details.via = VIA. The former link's history (source « Garmin » without
that mark) is not covered by this agreement and shows as before. A Garmin session another service took over later
(Strava's twin: activity_sources.adopt_watch_twin, merge_twins) keeps the mark under CARRY_VIA, since the row may
still hold Garmin's values (the heart rate or the laps Strava lacked).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import Activity
from app.models.health import HealthMetric

VIA = "garmin_connect_api"  # connectors.garmin_connect.VIA (not imported: the connector imports activity_sources)
SOURCE = "Garmin"
BRAND = "Garmin"
# the device's name in an activity summary (the Activity API's « deviceName », as public integrations read it:
# assumed until Garmin's own documentation is read, connectors/garmin_connect.py)
DEVICE_KEY = "deviceName"
# a Garmin row another service took over keeps these (activity_sources)
CARRY_VIA, CARRY_DEVICE = "garmin_via", "garmin_device"
RAW_KEYS = ("via", DEVICE_KEY, CARRY_VIA, CARRY_DEVICE)

LINE = "Données fournies par"
DERIVED = "Calculé à partir de données d’appareils Garmin"
BODY_METRICS = ("weight", "body_fat")


# ── the words ───────────────────────────────────────────────────────────────

def _model(value) -> str | None:
    """A device name as the data gives it, without a leading « Garmin » (the brand is written once, by `name`)."""
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())[:60]
    if text.lower().startswith(BRAND.lower()):
        text = text[len(BRAND):].strip(" -·")
    return text or None


def name(model: str | None = None) -> str:
    """« Garmin [device model] », or « Garmin » when the model is unknown (the guidelines' two forms)."""
    return f"{BRAND} {model}" if model else BRAND


def line(model: str | None = None) -> str:
    return f"{LINE} {name(model)}"


def header_line(models) -> str:
    """One line for a view holding several Garmin entries: each device named once (« Données fournies par Garmin
    Forerunner 965, Garmin Edge 840 »), « Garmin » alone when none is known."""
    names = sorted({name(m) for m in models if m}) or [name()]
    return f"{LINE} {', '.join(names)}"


def source(model: str | None = None, *, header: str | None = None) -> dict:
    """What a template prints (partials/data_source.html)."""
    return {"source": "garmin", "line": header or line(model), "model": model, "name": name(model)}


def derived() -> dict:
    return {"source": "garmin", "line": DERIVED, "model": None, "name": name()}


# ── which data is Garmin's ──────────────────────────────────────────────────

def official(raw: dict | None) -> bool:
    """Whether a session's values came through the official connector (its own row, or a row that took it over)."""
    raw = raw or {}
    return raw.get("via") == VIA or raw.get(CARRY_VIA) == VIA


def device_model(raw: dict | None) -> str | None:
    raw = raw or {}
    if raw.get("via") == VIA:
        return _model(raw.get(DEVICE_KEY))
    return _model(raw.get(CARRY_DEVICE)) if raw.get(CARRY_VIA) == VIA else None


def activity_source(raw: dict | None) -> dict | None:
    """{"source", "line", "model", "name"} for a session the official connector brought, else None."""
    return source(device_model(raw)) if official(raw) else None


def carry(old: dict | None, new: dict | None) -> dict:
    """`new` (the raw_data of the service taking a row over) with the Garmin mark of `old` kept (activity_sources)."""
    out = dict(new or {})
    if official(old) and not official(out):
        out[CARRY_VIA] = VIA
        model = device_model(old)
        if model:
            out[CARRY_DEVICE] = model
    return out


def raw_columns():
    return [Activity.raw_data[k].as_string() for k in RAW_KEYS]


def raw_of(values) -> dict:
    return {k: v for k, v in zip(RAW_KEYS, values, strict=True) if v is not None}


async def sources_of(db: AsyncSession, ids) -> dict[int, dict]:
    """{activity id: source} for the sessions among `ids` that came through the official connector, in one query
    reading four keys of the rows Garmin ever linked (never a whole payload)."""
    ids = sorted({i for i in ids if i is not None})
    if not ids:
        return {}
    rows = (await db.execute(select(Activity.id, *raw_columns()).where(
        Activity.id.in_(ids), Activity.garmin_activity_id.is_not(None)))).all()
    out = {}
    for row in rows:
        src = activity_source(raw_of(row[1:]))
        if src is not None:
            out[row[0]] = src
    return out


async def uses_garmin(db: AsyncSession, user_id: int, *, since_days: int = 120) -> dict:
    """What of Garmin a page built from the athlete's recent data may show, within `since_days`: nights and day
    values (health rows the official connector wrote), weigh-ins, sessions; with the two lines a template prints
    (« Données fournies par Garmin »: health rows name no device; the derived one)."""
    return uses_dict(*(await db.execute(select(*uses_clauses(user_id, since_days)))).one())


async def uses_sources(db: AsyncSession, user_id: int, *, since_days: int = 120) -> tuple[dict, dict, dict]:
    """(COROS's `uses_coros`, Garmin's `uses_garmin`, WHOOP's nights: wearable_data) in one statement (Santé's
    budget)."""
    from app.services import coros_data, wearable_data

    row = (await db.execute(select(*coros_data.uses_clauses(user_id, since_days),
                                   *uses_clauses(user_id, since_days),
                                   wearable_data.whoop_clause(user_id, since_days)))).one()
    return coros_data.uses_dict(*row[:2]), uses_dict(*row[2:5]), wearable_data.whoop_dict(row[5])


def uses_clauses(user_id: int, since_days: int = 120) -> tuple:
    since = datetime.now(timezone.utc) - timedelta(days=since_days)
    official_health = (HealthMetric.user_id == user_id, HealthMetric.source == SOURCE,
                       HealthMetric.details["via"].as_string() == VIA, HealthMetric.date >= since.date())
    nights_q = exists().where(*official_health, HealthMetric.metric.not_in(BODY_METRICS))
    body_q = exists().where(*official_health, HealthMetric.metric.in_(BODY_METRICS))
    sessions_q = exists().where(Activity.user_id == user_id, Activity.garmin_activity_id.is_not(None),
                                Activity.start_date >= since,
                                (Activity.raw_data["via"].as_string() == VIA)
                                | (Activity.raw_data[CARRY_VIA].as_string() == VIA))
    return nights_q, body_q, sessions_q


def uses_dict(nights, body, sessions) -> dict:
    return {"nights": bool(nights), "body": bool(body), "sessions": bool(sessions),
            "any": bool(nights or body or sessions), "line": source(), "derived": derived()}
