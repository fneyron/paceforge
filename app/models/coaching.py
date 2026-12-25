"""Coaching (beta, docs/coaching.md): an athlete's plan, its sessions, and who follows it as a coach.

- coaching_plans: one per athlete. The goal (a Route with a race date, a race without a course — its name, day,
  distance and optional time aimed at, `race_*` — or none: « Progresser »), the weekdays
  available, the long run's weekday, the starting weekly minutes, the Monday the progression counts from, what the
  ressenti changed week by week (`adaptations`: {Monday ISO: {"factor", "reason", …}}, kept so that a past week
  still says why it was lighter), what the plan last read of its race (`goal_state`: the race page's objective and
  estimate, kept for the day; or, once the race is deleted or behind, why the plan went on without it and from
  which Monday) and the calendar feed's token (encrypted, so its owner can read the link again; looked up by its
  SHA-256).
- coaching_sessions: one session on one local day. `auto_day` is the day the generator gave it (None for a session a
  person added): a moved session keeps it, so a regeneration never fills the day it left. `pinned`: a person edited
  it, a regeneration never rewrites it. `seq` counts its changes (the calendar feed's SEQUENCE).
- coaching_links: athlete → coach, made by a single-use code (coaching_invites, stored hashed, 7 days); `can_edit`:
  the person may change the plan, or only look at it.
- the form (docs/coaching.md › « La forme »), only for an athlete who turned the option on (`form_on_at`: when):
  `form_state` keeps the mornings Santé's index read low (their dates, 14 days; never the index, a measurement or a
  reason) and the day last read; a session lightened on such a morning carries `form`. All of it is cleared when
  the option is turned off, the health consent withdrawn or the plan deleted.
- the agenda (docs/coaching.md › « Mon agenda »): coaching_calendars holds the Google Agenda / Outlook accounts
  connected (one each, their tokens encrypted), the iPhone's calendar read on the phone (one), and the private
  iCalendar addresses pasted before 24 Nov 2026 (encrypted; none can be added since), coaching_busy the busy time read from them — a start, an end, « away » or
  not, for the next 21 days; never a title, a description, a place or an attendee. `moments` on the plan: when the
  athlete can run (matin, midi, soir). A session's `slot_min` is the time it was given (minutes after midnight on
  the athlete's clock), `slot_chosen` that the athlete picked it, `slot_flag` that its day has no room.
- the sport (docs/coaching.md › « Le vélo »): `sport` on the plan, « velo » for a cycling plan, None for running; a
  session of the other sport (a ride in a running plan, a run in a cycling one) carries its own in its structure
  (`structure["sport"]`, coaching_plan.sport_of).
- the weekly sessions (docs/coaching.md › « Les séances de chaque semaine »): `fixed` on the plan, the one or two hard
  sessions the athlete brings every week (a club's), each its weekday, duration and name. Their sessions are ordinary rows.
No pain, injury or illness field anywhere: the ressenti is how hard the session felt (1–5), nothing else.
"""
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, UniqueConstraint, exists, func, true
from sqlalchemy.orm import Mapped, column_property, mapped_column

from app.crypto import EncryptedString
from app.database import Base
from app.models.activity import JSONType
from app.models.user import User


class CoachingPlan(Base):
    __tablename__ = "coaching_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                                         unique=True, index=True)
    # the race aimed at; None: « Progresser, sans course » (the race deleted: the same)
    route_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("routes.id", ondelete="SET NULL"), nullable=True)
    # unused since 25 Dec 2026: « Ajouter une course » makes a Route, as « Mes courses » does; the races kept here were
    # moved there (alembic f8b0c2d4e6a7). The columns stay, empty, for the version still running during a deployment
    race_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    race_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    race_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    race_target_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # the intent chosen on the start screen (docs/coaching.md › « Les profils »): « entretien » (Garder la forme),
    # « progresser », « course »; None: a plan made before the profiles, which keeps the rules it was made with
    intent: Mapped[str | None] = mapped_column(String(12), nullable=True)
    # the sport the plan trains (docs/coaching.md › « Le vélo »): « velo » for a cycling plan — its sessions are
    # rides, its race a cycling one, its history the athlete's rides —; None (every plan made before): running
    sport: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # the level read from the athlete's history when the plan was made or made again (« debutant », « regulier »,
    # « entraine »; never asked) and what it read: {"weeks", "busy", "median", "longest", "history", "base", "day"}
    level: Mapped[str | None] = mapped_column(String(12), nullable=True)
    level_read: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    days: Mapped[str] = mapped_column(String(16), nullable=False)  # weekdays available, « 1,3,5,6 » (0 = Monday)
    long_day: Mapped[int] = mapped_column(Integer, nullable=False)
    base_minutes: Mapped[int] = mapped_column(Integer, nullable=False)  # the starting weekly minutes
    # « Semaines de pic »: the peak weeks' minutes the athlete chose; None: the plan's own, scaled to the race
    peak_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # « En semaine, par jour »: the most a session from Monday to Friday may last (minutes); None: « Auto »
    weekday_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_monday: Mapped[date] = mapped_column(Date, nullable=False)  # week 0 of the progression
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    adaptations: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    # what each block of the plan changed (services/block_response): {the Monday after it: {"verdict": progres | stable |
    # hausse | flou, "dose": the plan adds from that week, "why": else}}; never a heart rate
    block_responses: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    # the race's times as its page reads them, kept for the day: {"route", "sig", "day", "objective_s", "estimate_s"};
    # or, the race deleted or behind: {"ended": "passee" | "supprimee", "name", "from": Monday ISO}
    goal_state: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    # « Adapter mes séances à ma forme »: when the athlete turned it on (None: off, nothing reads health data)
    form_on_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # {"low": [day ISO, …], "day": the day last read, "seen": an index was read that day, "checked": when}
    form_state: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    # the athlete's day « Séance du jour » was last sent by push (services/push_matin): never twice the same morning
    morning_push_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # {"weekly": [{"day": 0–6, "minutes", "name"}, …], "declined": […], "off": […]}: the hard sessions of the athlete's
    # own every week (without a name of theirs, the plan writes the content), around which the plan is written, and the
    # days refused; read by coaching.fixed_of
    # (before 23 Dec 2026 a single one, at the root)
    fixed: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    # when the athlete can run: « matin,midi,soir » (None: all three)
    moments: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # the AI adjustment's queue (services/plan_ai, only for an athlete who turned it on): {"seen": what the last
    # reading saw (hashes), "since": when the first trigger waiting arrived, "triggers": [...], "undone": [{"day",
    # "kind"} the athlete took back, never changed again for 14 days]}; None: nothing
    ai_state: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    feed_token: Mapped[str | None] = mapped_column(EncryptedString(255), nullable=True)
    feed_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    @property
    def weekdays(self) -> tuple[int, ...]:
        return tuple(sorted({int(x) for x in (self.days or "").split(",") if x.strip().isdigit() and int(x) < 7}))


class CoachingSession(Base):
    __tablename__ = "coaching_sessions"
    __table_args__ = (Index("ix_coaching_sessions_user_day", "user_id", "day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, ForeignKey("coaching_plans.id", ondelete="CASCADE"),
                                         nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)  # the athlete's local day
    auto_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    structure: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    # planned | done | missed | cancelled (a coach removed a generated session: kept so that it is not made again)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="planned", server_default="planned")
    # the status was set by hand (« Fait », « Pas faite »): the matching never undoes it
    manual: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    # the activity goes (a Strava delete): the link goes with it
    activity_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("activities.id", ondelete="SET NULL"),
                                                    nullable=True)
    done_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ressenti: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1 très facile … 5 très dur
    # the push « C'était comment ? » was sent for this session (services/push_ressenti): never twice
    ressenti_asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str | None] = mapped_column(String(280), nullable=True)
    coach_comment: Mapped[str | None] = mapped_column(String(280), nullable=True)
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    origin: Mapped[str] = mapped_column(String(8), nullable=False, default="auto", server_default="auto")
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # the form's doing: « allegee » (a hard session turned into a footing on a low morning), « reportee » (the hard
    # session moved here from that morning); a regeneration leaves both as they are
    form: Mapped[str | None] = mapped_column(String(12), nullable=True)
    # the agenda's doing: the time the session was given (minutes after midnight on the athlete's clock; None: no
    # time), whether the athlete chose it (« Autre créneau »: kept whatever the calendar says), and « chargee » when
    # its day has no room and no other day would take it
    slot_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    slot_chosen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    slot_flag: Mapped[str | None] = mapped_column(String(12), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # the last change a calendar must see (its day, kind, duration or structure: services/coaching.touch), never a
    # status or a ressenti: the feed's LAST-MODIFIED, written by hand with `seq`
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CoachingLink(Base):
    __tablename__ = "coaching_links"
    __table_args__ = (UniqueConstraint("athlete_id", "coach_id", name="uq_coaching_links_athlete_coach"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    athlete_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                                            index=True)
    coach_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                                          index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # the athlete showed this person their heart rate and recovery (« Montrer aussi mon cardio et ma récupération à
    # <Prénom> », owner, 8 Dec 2026): when; None (the default, every link made before) is off. Read only while the
    # athlete's own health consent holds (services/coaching.health_shared); withdrawing it clears it
    health_shared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # what this person may do with the plan (owner, 20 Dec 2026: a coach and a relative): True, change it — its
    # sessions (add, edit, move, delete, comment) and its settings (goal, days, volume, peak weeks); False, look only.
    # The athlete chooses it with the code and can switch it at any time; every link made before can change it
    can_edit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())


class CoachingInvite(Base):
    """The code an athlete gives a coach: short, shown once, used once, 7 days; only its SHA-256 is stored."""

    __tablename__ = "coaching_invites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    athlete_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                                            index=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # what the person who types it may do: the link's can_edit
    can_edit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())


class CoachingCalendar(Base):
    """A source of busy time in « Mon agenda »: `provider` « google » / « microsoft », an account connected by OAuth to
    read its busy time only (services/coaching_accounts): its tokens, encrypted, and when the access token lapses; no
    address, no e-mail, no calendar name; « iphone », the iPhone's calendar read by the app on the phone, which sends
    busy intervals alone (nothing else stored on the row); or « ical », a private iCalendar address the athlete pasted
    before 24 Nov 2026 (none can be added since) — `url`, encrypted, shown masked —. Removable.
    `status`: None (not read yet), « ok », or why the last reading was refused (safe_fetch.Refused.code, « format »,
    « own », « rate »; « reauth »: the account's access expired or was withdrawn; « phone »: the iPhone refused access
    to its calendar)."""

    __tablename__ = "coaching_calendars"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                                         index=True)
    provider: Mapped[str] = mapped_column(String(12), nullable=False, default="ical", server_default="ical")
    url: Mapped[str | None] = mapped_column(EncryptedString(4096), nullable=True)  # « ical » only
    access_token: Mapped[str | None] = mapped_column(EncryptedString(8192), nullable=True)
    refresh_token: Mapped[str | None] = mapped_column(EncryptedString(8192), nullable=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # last good reading
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # last attempt
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CoachingBusy(Base):
    """One busy interval read from a calendar: when, and nothing else. `away`: an all-day absence of several days."""

    __tablename__ = "coaching_busy"
    __table_args__ = (Index("ix_coaching_busy_user_start", "user_id", "start_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    calendar_id: Mapped[int] = mapped_column(Integer, ForeignKey("coaching_calendars.id", ondelete="CASCADE"),
                                             nullable=False, index=True)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    away: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")


# Whether the athlete has a plan, read with the account: the floating chat button stands on every page (base.html), and a
# page of Santé or of Courses reads no plan. Never expired by a flush: a template cannot go back to the database.
User.has_plan = column_property(
    exists().where(CoachingPlan.user_id == User.id).correlate_except(CoachingPlan), expire_on_flush=False)
