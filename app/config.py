from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Strava
    # Enable only after Strava grants this app the required athlete capacity.
    STRAVA_SHARED_APP_ENABLED: bool = False
    STRAVA_CLIENT_ID: str = ""
    STRAVA_CLIENT_SECRET: str = ""
    STRAVA_WEBHOOK_VERIFY_TOKEN: str = "paceforge-verify"
    # the shared app's webhook subscription id; optional, discovered when empty
    STRAVA_SUBSCRIPTION_ID: str = ""

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://paceforge:paceforge@localhost:5432/paceforge"
    # Connection pools, against PostgreSQL's max_connections (150 in docker-compose.prod.yml, 3 of them kept
    # for superusers): web: 4 uvicorn workers × (DB_POOL_SIZE + DB_MAX_OVERFLOW) = 40, twice while a deploy
    # runs the old and the new container side by side = 80; Celery: two workers of 2 processes, one task each,
    # every task its own engine of at most DB_TASK_POOL_SIZE + DB_TASK_MAX_OVERFLOW = 3 → 12, twice in a
    # deploy = 24; Alembic at start: 1; the nightly pg_dump: 1. 106 at worst (tests/test_config.py). Raise
    # them only with max_connections (or behind PgBouncer).
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5
    DB_TASK_POOL_SIZE: int = 1
    DB_TASK_MAX_OVERFLOW: int = 2

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"

    # SMTP
    SMTP_HOST: str = "ssl0.ovh.net"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "PaceForge <contact@paceforge.fr>"

    # App
    BASE_URL: str = "http://localhost:8000"
    # signs sessions and email links; the app refuses to start with an empty or default one unless DEBUG
    SECRET_KEY: str = "change-me-to-a-random-secret-key"
    # Fernet keys for the secrets at rest (provider tokens), comma-separated, newest first: the first encrypts,
    # all decrypt, and so does the key derived from SECRET_KEY used before them (app.crypto)
    ENCRYPTION_KEYS: str = ""
    APP_NAME: str = "PaceForge"
    # a browser session ends this long after the sign-in, however often it is used (app.services.sessions)
    SESSION_LIFETIME_DAYS: int = 90
    DEBUG: bool = False
    # Fetch each trace's road/track/trail surface from OpenStreetMap (off in tests)
    SURFACE_FETCH: bool = True
    # COROS: whether syncs may run in the background (off in tests)
    COROS_SYNC: bool = True
    # Each outdoor activity's ground altitude and its start's weather from Open-Meteo, in the syncs (off in tests)
    ACTIVITY_ENV_FETCH: bool = True
    # Bike and triathlon planning: hidden for now (code kept, routes and data untouched)
    CYCLING_ENABLED: bool = False
    # Error reporting to Bugsink (Sentry's protocol) when set; nothing is loaded or sent while empty (app/sentry.py)
    SENTRY_DSN: str = ""
    # Error alerts by e-mail (app/error_alerts.py): every new error of the app and the workers, once an hour at most
    # per kind, to this address; nothing while empty, nor while SENTRY_DSN is set: Bugsink mails (owner, 2026-12-20: « brancher les alertes d'erreur »)
    ALERT_EMAIL: str = ""

    # Official connectors (app/connectors, docs/official-connectors.md). Each one is active only when it is enabled
    # AND its client id and secret are set: until then its routes answer 404, nothing is scheduled, no page shows it
    # and nothing calls the provider. The URLs default to what public sources say; *_URLS overrides any single
    # endpoint, as a JSON object ({"token": "https://…"}), once the provider's own documentation is read.
    # COROS Partner API (support.coros.com « Partner API Access »)
    COROS_PARTNER_ENABLED: bool = False
    COROS_PARTNER_CLIENT_ID: str = ""
    COROS_PARTNER_CLIENT_SECRET: str = ""
    COROS_PARTNER_BASE_URL: str = "https://open.coros.com"
    COROS_PARTNER_URLS: str = ""
    # the hosts a workout's FIT file may be downloaded from (comma-separated; a host or any of its subdomains)
    COROS_PARTNER_FIT_HOSTS: str = "coros.com"
    # Garmin Connect Developer Program (OAuth 2.0 PKCE, push delivery)
    GARMIN_CONNECT_ENABLED: bool = False
    GARMIN_CONNECT_CLIENT_ID: str = ""
    GARMIN_CONNECT_CLIENT_SECRET: str = ""
    GARMIN_CONNECT_AUTHORIZE_URL: str = "https://connect.garmin.com/oauth2Confirm"
    GARMIN_CONNECT_TOKEN_URL: str = "https://diauth.garmin.com/di-oauth2-service/oauth/token"
    GARMIN_CONNECT_API_BASE_URL: str = "https://apis.garmin.com"
    GARMIN_CONNECT_URLS: str = ""
    # a push must carry the garmin-client-id header with this app's client id (as public integrations read it)
    GARMIN_CONNECT_REQUIRE_CLIENT_HEADER: bool = True
    # Garmin's Training API (app/services/watch_targets, docs/official-connectors.md › « Contrat Garmin »): the
    # Coaching plan's coming sessions sent to the athlete's Garmin Connect calendar, for an athlete who turned it on
    # and whose link grants WORKOUT_IMPORT. Off: no switch, no line, no task, no call
    GARMIN_TRAINING_ENABLED: bool = False
    # pace targets on the watch, only once their unit is checked on a real watch (two public integrations read them
    # as metres per second); off: the efforts keep their heart rate or an open target, the pace stays in the words
    GARMIN_TRAINING_PACE: bool = False
    # Wahoo Cloud API (cloud-api.wahooligan.com): read-only, activities only
    WAHOO_CLOUD_ENABLED: bool = False
    WAHOO_CLOUD_CLIENT_ID: str = ""
    WAHOO_CLOUD_CLIENT_SECRET: str = ""
    # the token set on the app's webhook in Wahoo's developer portal: every push carries it (webhook_token)
    WAHOO_CLOUD_WEBHOOK_TOKEN: str = ""
    WAHOO_CLOUD_BASE_URL: str = "https://api.wahooligan.com"
    WAHOO_CLOUD_URLS: str = ""
    # the hosts a workout's FIT file may be downloaded from (comma-separated; a host or any of its subdomains)
    WAHOO_CLOUD_FIT_HOSTS: str = "wahooligan.com"
    # the Coaching plan's sessions sent to Wahoo (app/connectors/wahoo_plans): only once the app's page in Wahoo's
    # developer portal lists workouts_write, plans_read and plans_write, which the consent page then asks for
    WAHOO_PLANS_ENABLED: bool = False
    # Polar AccessLink v3 (www.polar.com/accesslink-api): read-only: exercises, nights, the day's heart rate
    POLAR_ACCESSLINK_ENABLED: bool = False
    POLAR_ACCESSLINK_CLIENT_ID: str = ""
    POLAR_ACCESSLINK_CLIENT_SECRET: str = ""
    # the signature_secret_key Polar returns when the client's webhook is created (python -m
    # app.connectors.polar_accesslink create-webhook): every push is signed with it (Polar-Webhook-Signature)
    POLAR_ACCESSLINK_WEBHOOK_SECRET: str = ""
    POLAR_ACCESSLINK_AUTHORIZE_URL: str = "https://flow.polar.com/oauth2/authorization"
    POLAR_ACCESSLINK_TOKEN_URL: str = "https://polarremote.com/v2/oauth2/token"
    POLAR_ACCESSLINK_API_BASE_URL: str = "https://www.polaraccesslink.com"
    POLAR_ACCESSLINK_URLS: str = ""
    # Oura API v2 (cloud.ouraring.com/v2/docs): read-only, the ring's nights (sleep, stages, night HR, HRV,
    # respiration) and the weight and height of its profile; health data: the consent to health data first
    OURA_ENABLED: bool = False
    OURA_CLIENT_ID: str = ""
    OURA_CLIENT_SECRET: str = ""
    # the verification_token PaceForge gives Oura when its webhook subscriptions are created (python -m
    # app.connectors.oura create-webhooks): Oura's check of the callback echoes it; each push is signed with the
    # client secret (x-oura-signature)
    OURA_WEBHOOK_VERIFICATION_TOKEN: str = ""
    OURA_AUTHORIZE_URL: str = "https://cloud.ouraring.com/oauth/authorize"
    OURA_TOKEN_URL: str = "https://api.ouraring.com/oauth/token"
    OURA_API_BASE_URL: str = "https://api.ouraring.com"
    OURA_URLS: str = ""
    # WHOOP API v2 (developer.whoop.com): read-only, the strap's sleeps (stages, respiration), recoveries (HRV
    # RMSSD) and body measurement; health data: the consent to health data first. Pushes are signed with the client
    # secret (X-WHOOP-Signature)
    WHOOP_ENABLED: bool = False
    WHOOP_CLIENT_ID: str = ""
    WHOOP_CLIENT_SECRET: str = ""
    WHOOP_AUTHORIZE_URL: str = "https://api.prod.whoop.com/oauth/oauth2/auth"
    WHOOP_TOKEN_URL: str = "https://api.prod.whoop.com/oauth/oauth2/token"
    WHOOP_API_BASE_URL: str = "https://api.prod.whoop.com/developer"
    WHOOP_URLS: str = ""
    # Withings Public API (developer.withings.com, no contract): read-only, the nights of a Withings watch or Sleep
    # Analyzer (stages, night HR, HRV, respiration) and the scale's weigh-ins (weight, body fat); health data: the
    # consent to health data first. Withings' notifications carry no signature: the callback URL holds
    # WITHINGS_WEBHOOK_TOKEN (Withings' own advice), each subscription made per athlete once linked
    WITHINGS_ENABLED: bool = False
    WITHINGS_CLIENT_ID: str = ""
    WITHINGS_CLIENT_SECRET: str = ""
    WITHINGS_WEBHOOK_TOKEN: str = ""
    WITHINGS_AUTHORIZE_URL: str = "https://account.withings.com/oauth2_user/authorize2"
    WITHINGS_API_BASE_URL: str = "https://wbsapi.withings.net"
    WITHINGS_URLS: str = ""
    # MyWhoosh, through Intervals.icu (app/connectors/mywhoosh): the plan's coming rides sent to the athlete's
    # Intervals.icu calendar, which MyWhoosh reads. The application registered at intervals.icu/oauth/apply
    INTERVALS_ENABLED: bool = False
    INTERVALS_CLIENT_ID: str = ""
    INTERVALS_CLIENT_SECRET: str = ""
    INTERVALS_BASE_URL: str = "https://intervals.icu"
    INTERVALS_URLS: str = ""
    # while set (PaceForge account ids, comma-separated), only those accounts see and can start the official
    # connections: a first try in production on the owner's own account. Empty: every account.
    OFFICIAL_CONNECTORS_PILOT_USERS: str = ""
    # the connectors the public pages (/, /methode) name, comma-separated (« oura,whoop »), in plain text: a factual
    # line, no logo, no partnership suggested (Oura's agreement §4(f); WHOOP's terms §5 allow saying the app uses its
    # API); only while the connector is open to everyone. Owner's decision, 17 Dec 2026
    PUBLIC_PAGES_NAME: str = ""

    # Coaching (beta, docs/coaching.md), open to every account by default: « * » every signed-in account; emails
    # (comma-separated, case-insensitive) only those accounts; empty or « off » the feature does not exist (every
    # route answers 404, no menu entry, no card, no line in the privacy policy, no scheduled task).
    COACHING_BETA_USERS: str = "*"
    # the personal API (routers/api_v1) stays served; its option is hidden unless this is on: no « API » link in the
    # public footer, no « Accès API » in Réglages (owner, 5 Dec 2026: « c'est juste masquer l'option »)
    PERSONAL_API_VISIBLE: bool = False
    # the MCP server (routers/mcp, docs/mcp.md): Claude linked to an account reads the plan and writes sessions in it.
    # Off, its routes answer 404 and Réglages no longer names it; the links already made are kept. The production
    # compose turns it on
    MCP_ENABLED: bool = False
    # Owner, 2026-12-26 (« Si tu peux tout ouvrir car la source est paceforge »): a linked assistant reads every source,
    # Strava, Garmin, Wahoo and Oura too, as PaceForge's own values. False closes those four again (docs/mcp.md).
    MCP_ALL_SOURCES: bool = False

    # « Continuer avec Apple », « Continuer avec Google » (services/identities, docs/connexion-sans-mot-de-passe.md):
    # public ids, no secret. Empty: the button does not exist; Google waits for Apple
    SIGNIN_APPLE_CLIENT_ID: str = ""
    SIGNIN_GOOGLE_CLIENT_ID: str = ""

    # Coaching › « Mon agenda »: Google Agenda and Outlook connected by OAuth to read the athlete's busy time, nothing
    # else (app.services.coaching_accounts, docs/official-connectors.md › « Agendas »). Dark until configured, as
    # the official connectors: active only when enabled AND its client id and secret are set; until then its routes
    # answer 404, no page shows it and nothing calls the provider. *_URLS overrides an endpoint (a JSON object).
    GOOGLE_CALENDAR_ENABLED: bool = False
    GOOGLE_CALENDAR_CLIENT_ID: str = ""
    GOOGLE_CALENDAR_CLIENT_SECRET: str = ""
    GOOGLE_CALENDAR_URLS: str = ""
    MICROSOFT_CALENDAR_ENABLED: bool = False
    MICROSOFT_CALENDAR_CLIENT_ID: str = ""
    MICROSOFT_CALENDAR_CLIENT_SECRET: str = ""
    # the delegated permission read with: Calendars.ReadBasic (the least privileged) or Calendars.Read (the
    # documented fallback when personal Outlook.com accounts refuse the first); anything else reads as the first
    MICROSOFT_CALENDAR_SCOPE: str = "Calendars.ReadBasic"
    MICROSOFT_CALENDAR_URLS: str = ""

    # Coaching › the plan adjusted by an AI (docs/coaching.md › « L’ajustement par une IA »; owner, 4 Dec 2026). Dark
    # until switched on: active only when enabled AND the model id and the API key are set; until then no route, no
    # switch in Réglages, no task queued, no line in the privacy policy, nothing sent to the provider. Each athlete
    # still turns it on in « Modifier mon plan » (off by default). The model id is the owner's choice, never written in the code.
    PLAN_AI_ENABLED: bool = False
    PLAN_AI_MODEL: str = ""
    # the call's effort: low, medium, high, xhigh or max (anything else reads as high)
    PLAN_AI_EFFORT: str = "high"
    ANTHROPIC_API_KEY: str = ""
    # calls per athlete per day (UTC) and for the whole site per day: beyond, the rule-based plan stands until tomorrow
    PLAN_AI_DAILY_PER_ATHLETE: int = 2
    PLAN_AI_DAILY_TOTAL: int = 200
    # « Discuter de mon plan » (services/plan_chat): its own caps, messages per athlete and for the whole site per day
    # (UTC), and its own effort — someone is waiting for the answer
    PLAN_CHAT_DAILY_PER_ATHLETE: int = 20
    PLAN_CHAT_DAILY_TOTAL: int = 150
    PLAN_CHAT_EFFORT: str = "medium"
    # minutes a trigger waits for the others that follow it (a run synced, then its ressenti): one call for them all
    PLAN_AI_DEBOUNCE_MIN: int = 20
    # while set (PaceForge account ids, comma-separated), only those accounts are offered the switch: a pilot.
    # Empty: every account with Coaching.
    PLAN_AI_PILOT_USERS: str = ""
    # The coach's call, spoken (services/coach_call; owner, 2026-12-26: « Et je n'ai pas pu discuter avec lui »): the
    # ElevenLabs agent that answers, and the accounts it answers to (ids or e-mails, comma-separated). Either empty:
    # the recorded call only. Paid by the minute: a call ends by itself after COACH_VOICE_SECONDS, and so many a day
    # (UTC) per athlete and for the whole site.
    COACH_VOICE_AGENT: str = ""
    COACH_VOICE_USERS: str = ""
    COACH_VOICE_SECONDS: int = 120
    COACH_VOICE_DAILY_PER_ATHLETE: int = 3
    COACH_VOICE_DAILY_TOTAL: int = 10
    # whether the recovery state (Santé's index of each morning, what lowered it: nights, HRV, resting heart rate) goes
    # in the dossier, and the low-morning trigger runs: health data (GDPR art. 9). Off until the provider's data
    # processing addendum covers special categories (the one read on 4 Dec 2026 declares none)
    PLAN_AI_HEALTH_DATA: bool = False
    # Garmin-sourced activities (and what is computed from them) in what is sent, for an athlete who turned the option
    # on: Garmin's agreement art. 15.10 (an AI transparency statement in the privacy policy, explicit consent); the
    # owner updates PaceForge's declaration to Garmin (owner, 6 Dec 2026). Off: nothing from Garmin ever goes.
    PLAN_AI_GARMIN_DATA: bool = False
    # where the provider runs the model: « us » or « global » (its only values on 4 Dec 2026, no EU one); empty: the
    # API workspace's default
    PLAN_AI_INFERENCE_GEO: str = ""

    @property
    def plan_ai_ready(self) -> bool:
        return bool(self.PLAN_AI_ENABLED and self.PLAN_AI_MODEL.strip() and self.ANTHROPIC_API_KEY.strip())

    @property
    def strava_shared_ready(self) -> bool:
        return bool(self.STRAVA_SHARED_APP_ENABLED and self.STRAVA_CLIENT_ID and self.STRAVA_CLIENT_SECRET)

    @property
    def coros_partner_ready(self) -> bool:
        return bool(self.COROS_PARTNER_ENABLED and self.COROS_PARTNER_CLIENT_ID.strip()
                    and self.COROS_PARTNER_CLIENT_SECRET.strip())

    @property
    def garmin_connect_ready(self) -> bool:
        return bool(self.GARMIN_CONNECT_ENABLED and self.GARMIN_CONNECT_CLIENT_ID.strip()
                    and self.GARMIN_CONNECT_CLIENT_SECRET.strip())

    @property
    def wahoo_cloud_ready(self) -> bool:
        return bool(self.WAHOO_CLOUD_ENABLED and self.WAHOO_CLOUD_CLIENT_ID.strip()
                    and self.WAHOO_CLOUD_CLIENT_SECRET.strip())

    @property
    def polar_accesslink_ready(self) -> bool:
        return bool(self.POLAR_ACCESSLINK_ENABLED and self.POLAR_ACCESSLINK_CLIENT_ID.strip()
                    and self.POLAR_ACCESSLINK_CLIENT_SECRET.strip())

    @property
    def oura_ready(self) -> bool:
        return bool(self.OURA_ENABLED and self.OURA_CLIENT_ID.strip() and self.OURA_CLIENT_SECRET.strip())

    @property
    def whoop_ready(self) -> bool:
        return bool(self.WHOOP_ENABLED and self.WHOOP_CLIENT_ID.strip() and self.WHOOP_CLIENT_SECRET.strip())

    @property
    def withings_ready(self) -> bool:
        return bool(self.WITHINGS_ENABLED and self.WITHINGS_CLIENT_ID.strip() and self.WITHINGS_CLIENT_SECRET.strip())

    @property
    def intervals_ready(self) -> bool:
        return bool(self.INTERVALS_ENABLED and self.INTERVALS_CLIENT_ID.strip()
                    and self.INTERVALS_CLIENT_SECRET.strip())

    @property
    def google_calendar_ready(self) -> bool:
        return bool(self.GOOGLE_CALENDAR_ENABLED and self.GOOGLE_CALENDAR_CLIENT_ID.strip()
                    and self.GOOGLE_CALENDAR_CLIENT_SECRET.strip())

    @property
    def microsoft_calendar_ready(self) -> bool:
        return bool(self.MICROSOFT_CALENDAR_ENABLED and self.MICROSOFT_CALENDAR_CLIENT_ID.strip()
                    and self.MICROSOFT_CALENDAR_CLIENT_SECRET.strip())

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")


settings = Settings()


# Google Search Console's ownership tag for paceforge.fr (public by design: printed in the public pages' head)
GOOGLE_SITE_VERIFICATION = "2TUENyE5jUvbgFdkAC953TfiC41LSPmK23l1XrudDFE"
