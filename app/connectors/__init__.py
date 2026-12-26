"""Official connectors: the COROS Partner API, the Garmin Connect Developer Program, the Wahoo Cloud API, Polar
AccessLink v3, the Oura API v2, the WHOOP API v2, the Withings Public API, and MyWhoosh through Intervals.icu
(docs/official-connectors.md).

Off until the provider's credentials arrive. A connector is ACTIVE only when its *_ENABLED flag is on and its client
id and secret are set (config.Settings.coros_partner_ready, garmin_connect_ready, wahoo_cloud_ready,
polar_accesslink_ready, oura_ready, whoop_ready, withings_ready); until then its routes answer 404,
no page shows it, nothing is scheduled and nothing calls the provider. OFFICIAL_CONNECTORS_PILOT_USERS (account ids or e-mails) limits who
sees and can start them (a first try on the owner's own account); links already made keep receiving their data.

- base: OAuth (state, PKCE where the provider wants it), encrypted tokens and their refresh (rotation safe),
  disconnecting (the provider's deregistration too), the link's status, activities into Activity (one row per outing).
- coros_partner, garmin_connect, wahoo_cloud, polar_accesslink, oura, whoop, withings: what each provider says and how
  it maps into PaceForge. Wahoo brings activities only (no health data: no consent to health data asked for it);
  Polar brings activities, nights and the day's heart rate (the consent first; its data stays when the link goes);
  Oura and WHOOP bring nights only (health data: the consent first, their data erased when the link goes); Withings
  brings nights and weigh-ins (health data: the consent first; its data stays when the link goes, as Garmin's).
- mywhoosh: brings nothing, sends the plan's coming rides to Intervals.icu, which Zwift and MyWhoosh both read (a target
  of services/watch_targets; the key is the first of the two that was asked for).
- fit: the laps and session of a FIT file (a COROS, Wahoo or Polar workout's detail).
This module stays light (no database, no HTTP): config, the schedule and the templates read it.
"""
from celery.schedules import crontab

from app.config import settings

PROVIDERS = ("coros", "garmin", "wahoo", "polar", "oura", "whoop", "withings", "mywhoosh")
# the connection's name on screen: Garmin's is its app's full name (its brand guidelines, « Authenticating
# applications »: « Garmin Connect », never abbreviated); the data stays « Garmin »'s (garmin_connect.SOURCE)
NAMES = {"coros": "COROS", "garmin": "Garmin Connect", "wahoo": "Wahoo", "polar": "Polar", "oura": "Oura",
         "whoop": "WHOOP", "withings": "Withings", "mywhoosh": "Zwift et MyWhoosh"}
# the ones that bring health data (nights, HRV, daily data): the consent to health data before connecting, and
# withdrawing it lets them go; Wahoo brings activities only, as Strava; Oura and WHOOP bring nights only;
# Withings nights and weigh-ins
HEALTH_PROVIDERS = ("coros", "garmin", "polar", "oura", "whoop", "withings")
# the ones whose data goes with the link (their terms: services/wearable_data; COROS has its own, services/coros_data)
ERASED_WITH_LINK = ("oura", "whoop")


def ready(provider: str) -> bool:
    """Enabled, with its client id and secret."""
    if provider == "coros":
        return settings.coros_partner_ready
    if provider == "garmin":
        return settings.garmin_connect_ready
    if provider == "wahoo":
        return settings.wahoo_cloud_ready
    if provider == "polar":
        return settings.polar_accesslink_ready
    if provider == "oura":
        return settings.oura_ready
    if provider == "whoop":
        return settings.whoop_ready
    if provider == "withings":
        return settings.withings_ready
    if provider == "mywhoosh":
        return settings.intervals_ready
    return False


# the pilot's accounts named by their e-mail, as account ids: read from the database once per process, when the web
# app starts (base.load_pilot_emails). Until then, and if that read fails, a listed e-mail opens nothing.
_PILOT_FROM_EMAILS: set[int] = set()


def pilot_emails() -> set[str]:
    """The pilot's accounts named by their e-mail (as COACHING_BETA_USERS does), lower-cased."""
    words = (x.strip().strip("'\"").lower() for x in (settings.OFFICIAL_CONNECTORS_PILOT_USERS or "").split(","))
    return {w for w in words if "@" in w}


def pilot_ids() -> set[int]:
    listed = {int(x) for x in settings.OFFICIAL_CONNECTORS_PILOT_USERS.replace(" ", "").split(",") if x.isdigit()}
    return listed | _PILOT_FROM_EMAILS if pilot_emails() else listed


def set_pilot_from_emails(ids: set[int]) -> None:
    _PILOT_FROM_EMAILS.clear()
    _PILOT_FROM_EMAILS.update(ids)


def visible_to(provider: str, user_id: int | None) -> bool:
    """Whether this account may see and start the official connection (active, and in the pilot when there is one:
    a pilot that names accounts nobody could resolve yet is still a pilot, closed to everyone else)."""
    if not ready(provider):
        return False
    pilot = pilot_ids()
    if not pilot and not pilot_emails():
        return True
    return user_id in pilot


def named_publicly(provider: str) -> bool:
    """Whether the public pages (/, /methode) may name this connector: listed in PUBLIC_PAGES_NAME (the owner's
    choice: a factual line, no logo) and open to everyone (active, no pilot)."""
    listed = {x.strip().lower() for x in (settings.PUBLIC_PAGES_NAME or "").split(",")}
    return provider in listed and visible_to(provider, None)


def active_providers() -> list[str]:
    return [p for p in PROVIDERS if ready(p)]


def beat_schedule() -> dict:
    """What celery beat runs for the official connectors: nothing while none is active (read once, when the worker
    starts: switching a connector on or off takes a redeploy, as any setting)."""
    if not active_providers():
        return {}
    # one hourly round, off the other rounds' minutes (the poll's :07, :17… :57, COROS :12, purge :37, Garmin :42):
    # the COROS, Wahoo, Polar, Oura, WHOOP and Withings pulls that are due and the tokens to refresh before they lapse
    return {"official-connectors": {"task": "paceforge.official_round", "schedule": crontab(minute=22)}}
