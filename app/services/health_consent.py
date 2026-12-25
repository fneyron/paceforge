"""Explicit consent to health data (GDPR art. 9.2.a): its text, its version, and where a new health source starts.

The consent is the athlete's, dated and versioned on the account (users.health_consent_at, health_consent_version).
A new version of the text below means a new consent: bump HEALTH_CONSENT_VERSION when its meaning changes.
Withdrawing it (Réglages) disconnects the health sources and erases the health data, never the activities or plans.
Without it, no health data is written (allowed(): health.store_daily and store_samples, the phone's nights and
days), while the activities keep coming.
"""
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit, parse_qsl
from zoneinfo import ZoneInfo

from sqlalchemy import delete, exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.user import User

# the bike plans (features.cycling_enabled, off in production) use the latest weigh-in too: said only while they are
# open, and the version follows, so opening them asks everyone again (the public pages make no bike claim otherwise)
_BIKE = bool(settings.CYCLING_ENABLED)
# 2026-10-31: the list as collected (naps, sleep phases, kcal and exercise minutes; no VO2 max), the weigh-ins' other
# uses, what a withdrawal keeps
# kept when the feel left the list later that day: collecting less needs no new consent
# 2026-12-18: the muscle tests join the list (Santé › Tests musculaires): collecting more, a new consent
# 2026-12-25: the night's skin temperature joins it. It alone waits for the new consent (ADDED): what an athlete accepted
# before keeps coming, and only one whose device measures it is asked (asks_more), with a « Non merci » kept (DECLINED)
HEALTH_CONSENT_VERSION = "2026-12-25" + ("-v" if _BIKE else "")
PREVIOUS_VERSION = "2026-12-18" + ("-v" if _BIKE else "")
DECLINED = PREVIOUS_VERSION + "-no"  # the previous text accepted, what this one adds refused
ACCEPTED = (HEALTH_CONSENT_VERSION, PREVIOUS_VERSION, DECLINED)
ADDED = frozenset({"skin_temp"})  # the metrics only the current text names
ADDED_PROVIDERS = ("whoop",)  # the linked sources that send them
# asked on the common card (partials/_ask.html)
MORE_KINDS = (("thermometer", "Température de peau la nuit"),)
MORE = ("Ton bracelet mesure aussi la température de ta peau la nuit. Acceptes-tu que PaceForge l’ajoute à tes données de "
        "santé\u00a0?")

NBSP = "\u00a0"
TITLE = "Tes données de santé"
# what is collected: what the syncs write (health.store_daily: COROS, Garmin; apple_nights), the phone's days
# (mobile.Daily), the lactate and muscle tests
DATA = ("sommeil et ses phases, siestes, VFC, fréquence cardiaque de nuit et du jour, respiration, "
        "température de peau la nuit, pas, calories, "
        "minutes d’exercice, stress et altitude (Garmin), poids, masse grasse, tests de lactate et tests musculaires")
# what a withdrawal keeps (settings.withdraw_health_consent erases the health data, and COROS's activities with its
# link: the COROS contract, services/coros_data); keeping less after a withdrawal needs no new consent
KEPT = (f"Strava, tes activités avec leur fréquence cardiaque (sauf celles de COROS), tes plans, le poids et la "
        f"FC{NBSP}max saisis dans "
        "Réglages")
TEXT = (
    f"PaceForge enregistre les données de santé de tes sources et de tes saisies{NBSP}: {DATA}.",
    # the weigh-ins: athlete_weight (race_prep's carbohydrates, the bike plans' power)
    f"Elles servent à Santé et à la préparation de tes courses{NBSP}; ta dernière pesée sert aussi à tes glucides "
    f"d’avant-course{' et à ta puissance à vélo' if _BIKE else ''}. Elles ne sont ni vendues ni partagées.",
    f"Tu peux retirer ton accord à tout moment dans Réglages{NBSP}: tes sources sont déconnectées, tes téléphones "
    f"dissociés et ces données effacées. Restent {KEPT}.",
)
# The first screen, on every page that asks (partials/_ask.html): DATA by family as pictograms, one question whose
# « J’accepte » is the consent, how to take it back; TEXT folded under it. The same meaning as TEXT: a change of either
# that says more is a new version.
KINDS = (("moon", "Sommeil"), ("heart", "Cœur et stress"), ("lungs", "Respiration"), ("thermometer", "Température"),
         ("run", "Activité du jour"), ("scale", "Poids"), ("dumbbell", "Tests"))
QUESTION = (f"Acceptes-tu que PaceForge enregistre ces données de santé pour Santé et la préparation de tes "
            f"courses{NBSP}?")
NOTE = "Ni vendues, ni partagées. Tu peux retirer ton accord à tout moment dans Réglages."
MISSING = "Touche «\u00a0J’accepte\u00a0» pour continuer."
# a phone's push refused without the consent (403): the app keeps its measurements and sends them again later
PHONE_REFUSED = {"detail": "Accepte le suivi de tes données de santé dans PaceForge pour envoyer tes mesures.",
                 "code": "health_consent_required"}

# Where the consent page may send the athlete back (anything else: Santé). Only these paths, and for each only
# these query values: the page never redirects to a place its link chose.
_NEXT_QUERY: dict[str, dict[str, tuple[str, ...]]] = {
    "/coros/connect": {"region": ("monde", "europe", "chine"), "next": ("devices", "app")},
    "/sante": {}, "/settings": {}, "/sante/lactate": {}, "/sante/muscles": {}, "/connections/coros": {}, "/connections/garmin": {},
    # the official connectors (app.connectors), while one is active
    "/connect/coros": {"next": ("devices", "app")}, "/connect/garmin": {"next": ("devices", "app")},
    **{f"/connect/{p}": {"next": ("devices", "app")} for p in ("polar", "oura", "whoop", "withings")},
}
_FRAGMENTS = ("coros", "garmin", "connections", "donnees", "nouveau-test", "official-coros", "official-garmin",
              "official-polar", "official-oura", "official-whoop", "official-withings")
# asked by a source connection: « Pas maintenant » goes back to the connections, never to the page that asks again
_SOURCES = ("/coros/connect", "/connections/coros", "/connections/garmin", "/connect/coros", "/connect/garmin",
            "/connect/polar", "/connect/oura", "/connect/whoop", "/connect/withings")
DEFAULT_NEXT = "/sante"
# the ones that send on to the provider's own site: never by a redirect of the consent's form (leaves_site)
_STARTS = tuple(p for p in _SOURCES if p == "/coros/connect" or p.startswith("/connect/"))


def texts() -> dict:
    """What a page shows of the consent: its title, its question, its detail, its error."""
    return {"consent_title": TITLE, "consent_kinds": KINDS, "consent_question": QUESTION, "consent_note": NOTE,
            "consent_text": TEXT, "consent_missing": MISSING}


def more() -> dict:
    """What Santé's card shows of ADDED (asks_more)."""
    return {"title": "Une nouvelle mesure", "kinds": MORE_KINDS, "question": MORE, "text": TEXT}


def given(user: User | None) -> bool:
    """Whether the athlete consented to the current text, or to the one before (all but ADDED)."""
    return bool(user and user.health_consent_at and user.health_consent_version in ACCEPTED)


def current(user: User | None) -> bool:
    """Whether the consent names everything collected today (ADDED too)."""
    return given(user) and user is not None and user.health_consent_version == HEALTH_CONSENT_VERSION


async def asks_more(db: AsyncSession, user: User) -> bool:
    """Whether to ask for what the current text adds: consented to the previous one, never answered, and a linked
    source sends it."""
    return given(user) and user.health_consent_version == PREVIOUS_VERSION and bool(await added_links(db, user.id))


async def added_links(db: AsyncSession, user_id: int) -> list[tuple[str, int]]:
    """[(provider, link id)] of the linked sources that send what the current text adds."""
    from app.models.official_connection import OfficialConnection

    return [(p, i) for p, i in await db.execute(select(OfficialConnection.provider, OfficialConnection.id).where(
        OfficialConnection.user_id == user_id, OfficialConnection.provider.in_(ADDED_PROVIDERS)))]


async def allowed(db: AsyncSession, user_id: int, added: bool = False) -> bool:
    """given() for an account known by its id (a sync, a phone): asked before any health data is written; `added`:
    current(), before a metric of ADDED is."""
    row = (await db.execute(select(User.health_consent_at, User.health_consent_version).where(
        User.id == user_id))).one_or_none()
    return bool(row and row[0] and (row[1] == HEALTH_CONSENT_VERSION if added else row[1] in ACCEPTED))


def record(user: User) -> None:
    user.health_consent_at = datetime.now(timezone.utc)
    user.health_consent_version = HEALTH_CONSENT_VERSION


def decline_added(user: User) -> None:
    """« Non merci » to what the current text adds: the previous consent stands, the question does not come back."""
    if user.health_consent_version == PREVIOUS_VERSION:
        user.health_consent_version = DECLINED


def safe_next(raw: str | None) -> str:
    """`raw` when it is one of this site's allowed targets (rebuilt from its parts), else Santé."""
    try:
        parts = urlsplit((raw or "").strip())
    except ValueError:
        return DEFAULT_NEXT
    allowed = _NEXT_QUERY.get(parts.path)
    if parts.scheme or parts.netloc or allowed is None:
        return DEFAULT_NEXT
    query = [(k, v) for k, v in parse_qsl(parts.query) if v in allowed.get(k, ())]
    url = parts.path + (f"?{urlencode(query)}" if query else "")
    return url + (f"#{parts.fragment}" if parts.fragment in _FRAGMENTS else "")


def leaves_site(target: str) -> bool:
    """Whether `target` starts a provider's sign-in. Chrome (so Android's sign-in sheet too) holds every redirect that
    follows a form to the page's form-action, which is this site: sent on by a redirect, « Continuer » did nothing.
    The page answered to the form then goes there by itself (health_consent_next.html), as a link would."""
    return urlsplit(target).path in _STARTS


def consent_url(next_url: str) -> str:
    return "/sante/consentement?" + urlencode({"next": safe_next(next_url)})


def not_now_url(next_url: str) -> str:
    """« Pas maintenant »: back to `next` (Santé, a lactate test, Réglages), or to Réglages › Connexions when a
    source connection asked (its page would ask again; the phone app opens its own connections screen there)."""
    target = safe_next(next_url)
    parts = urlsplit(target)
    if parts.path in _SOURCES or (parts.path == "/settings" and parts.fragment in (
            "coros", "garmin", "official-coros", "official-garmin", "official-polar", "official-oura",
            "official-whoop", "official-withings")):
        return "/settings#connections"
    return target


def given_on(user: User) -> str:
    """The day of the consent, in the athlete's zone: « 25 octobre 2026 »."""
    from app.services.model_stats import fmt_date

    at = user.health_consent_at
    if at is None:
        return ""
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    try:
        at = at.astimezone(ZoneInfo(user.timezone or "Europe/Paris"))
    except (ValueError, KeyError):
        pass
    return fmt_date(at.date().isoformat())


async def holds_health_data(db: AsyncSession, user_id: int) -> bool:
    """A health source linked (COROS, Garmin, their official links, a paired phone) or health data stored (measurements, phone days,
    lactate or muscle tests): the Santé page then asks for the consent the athlete has not given yet."""
    from app.models.coros import CorosConnection
    from app.models.garmin import GarminConnection
    from app.models.health import HealthMetric, HealthSample
    from app.models.lactate import LactateTest
    from app.models.mobile import MobileDaily, MobileDevice
    from app.models.muscles import MuscleTest
    from app.models.official_connection import OfficialConnection

    held = or_(*(exists().where(model.user_id == user_id) for model in (
        CorosConnection, GarminConnection, OfficialConnection, MobileDevice, HealthMetric, HealthSample, MobileDaily,
        LactateTest, MuscleTest)))
    return bool(await db.scalar(select(held)))


async def erase_health_data(db: AsyncSession, user_id: int) -> None:
    """The health data of the account, its phones' access and its API keys' health scope: measurements (watches,
    phones, the former feel's answers), raw samples, phone days, lactate and muscle tests, and what Coaching kept of the form
    (its option, the low mornings), and the heart rate and recovery shown to the people following the plan (each
switch cleared). Activities, plans, the profile and the keys themselves (their reading of plans
    and activities) stay."""
    from app.models.health import HealthMetric, HealthSample
    from app.models.lactate import LactateTest
    from app.models.mobile import MobileDaily, MobileDevice
    from app.models.muscles import MuscleTest
    from app.services import api_tokens, mcp_grants

    for model in (HealthMetric, HealthSample, MobileDaily, LactateTest, MuscleTest, MobileDevice):
        await db.execute(delete(model).where(model.user_id == user_id))
    # COROS's estimate of the threshold and the race times (read with this consent only)
    from app.models.coros import CorosConnection

    await db.execute(update(CorosConnection).where(CorosConnection.user_id == user_id).values(fitness_json=None))
    await api_tokens.drop_health_scope(db, user_id)
    await mcp_grants.drop_health(db, user_id)  # nor the assistants linked (docs/mcp.md)
    # Coaching's « Adapter mes séances à ma forme »: the option and what it kept (the low mornings' dates) go too
    from app.services import coaching

    await coaching.clear_form(db, user_id)
    # « Montrer aussi mon cardio et ma récupération à … »: every follower's switch goes with the consent
    await coaching.clear_health_shares(db, user_id)
    await db.execute(update(User).where(User.id == user_id).values(
        health_consent_at=None, health_consent_version=None, health_key_hash=None, health_key_prefix=None,
        health_key_created_at=None, health_last_push_at=None, health_last_push_count=None))
