"""What went wrong on an athlete's screen, told by itself (docs/problemes.md; owner, 25 Dec 2026: « Il faut remonter
automatiquement les erreurs », then « Ça ne devrait pas rester inaperçu »).

Three sources, one table (app_problems): the app and the pages (routers/problems), the server's own error pages
(app.exceptions), and the brands' connections, each followed from the tap to the return (`began`, `finished`,
`failed`): one that never comes back is a problem too, found by the sweep.

Each one goes to the error tracker (Bugsink, app.sentry.tell), which groups them, keeps the trace, the version and the
device, and mails the owner when a new one appears (owner, 25 Dec 2026: « il faut juste mettre sur bugsink non ? »,
« ca ne doit pas etre visible des user »): no page of the app shows them. Without a tracker (SENTRY_DSN empty), a new
problem leaves by mail with the other alerts (app.error_alerts), except the QUIET kinds: a deploy's minute of 502s, a
refused address.

Never health data: a message keeps no figure nor quoted text, a stack only its places in the code, an address only
its path without its identifiers.
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import sentry
from app.log_redaction import redact
from app.models.problem import AppProblem, ConnectAttempt

logger = logging.getLogger(__name__)

# kind: what it is called in the tracker and in the mail
KINDS = {"plantage": "L’app s’est fermée toute seule", "connexion": "Connexion refusée ou ratée",
         "inacheve": "Connexion jamais terminée", "ecran": "Message d’erreur affiché",
         "serveur": "Page en erreur", "script": "Bouton ou page qui ne répond plus",
         "reseau": "Serveur injoignable", "refus": "Demande refusée"}
QUIET = ("reseau", "refus")  # a warning in the tracker, never a mail of ours
SOURCES = {"android": "Android", "iphone": "iPhone", "site": "Site"}
BRANDS = {"strava": "Strava", "coros": "COROS", "garmin": "Garmin", "polar": "Polar", "oura": "Oura", "whoop": "WHOOP",
          "withings": "Withings", "wahoo": "Wahoo", "google": "Google Agenda", "microsoft": "Outlook"}
# a connection's way: how far it went
TAPPED, ASKED, CONFIRM, PROVIDER = 1, 2, 3, 4
STEPS = {TAPPED: "Bouton touché", ASKED: "Fenêtre de connexion demandée", CONFIRM: "Fenêtre de connexion ouverte",
         PROVIDER: "Page de la marque ouverte"}
LEFT_AFTER = timedelta(minutes=15)  # an attempt without news for that long will not come back
KEPT = timedelta(days=90)
STARTED = datetime.now(timezone.utc)  # this process's: the site has just been replaced by its next version
MAX_VISITOR_ROWS = 500  # what visitors (no account) may fill, at most

_QUOTED = re.compile(r"\"[^\"]*\"|«[^»]*»|“[^”]*”|`[^`]*`")
_JSON = re.compile(r"[\"'“«]?(?:\{|\[(?=[\[{\"'\d-])).*", re.S)  # an answer the browser quotes (« Unexpected token »)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_URL = re.compile(r"\b(?:https?|paceforge)://\S+")
_STATUS = re.compile(r"\(([1-5]\d\d)\b")  # « (502) »: an HTTP status, kept
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_FRAME = re.compile(r"^\s*(?:at\s+)?(?P<fn>[\w$.<>\[\] ]{0,60}?)\s*[@(]?\s*(?:address at\s+)?"
                    r"(?P<file>[^\s()@?]+?)(?:\?[^\s:)]*)?:(?P<line>\d+):(?P<col>\d+)\)?\s*$")


def clean_message(text: str) -> str:
    """The message without what could be personal: quoted text, JSON, addresses, figures (an HTTP status stays)."""
    text = _URL.sub("[lien]", _EMAIL.sub("[e-mail]", _JSON.sub("[…]", redact(str(text)))))
    kept = _STATUS.sub(lambda m: "(" + "".join(chr(0xE000 + int(c)) for c in m.group(1)), _QUOTED.sub("[…]", text))
    kept = _NUMBER.sub("#", kept)
    kept = "".join(str(ord(c) - 0xE000) if 0xE000 <= ord(c) <= 0xE009 else c for c in kept)
    return " ".join(kept.split())[:300]


def clean_stack(text: str) -> str:
    """The places in the code, one a line, nothing else of what was sent."""
    out = []
    for line in str(text).splitlines()[:60]:
        if m := _FRAME.match(line):
            file = "/".join(re.sub(r"^\w+://[^/]+", "", m["file"]).split("/")[-2:])
            out.append(f"{m['fn'].strip()} {file}:{m['line']}:{m['col']}".strip()[:160])
        if len(out) == 12:
            break
    return "\n".join(out)


def clean_screen(path: str) -> str:
    """The address's path, without its query nor its identifiers (a number, a token)."""
    path = re.sub(r"^\w+://[^/]*", "", str(path)).split("?")[0].split("#")[0]
    parts = ["…" if part.isdigit() or len(part) > 24 else re.sub(r"[^\w.\-…]", "", part) for part in path.split("/")]
    return "/".join(parts)[:120]


def client_of(user_agent: str | None) -> dict[str, str]:
    """Which app or browser a request comes from: source, version (the app's, said since the build after 1.1.0 (4)),
    device."""
    ua = user_agent or ""
    app = re.search(r"\bPaceForge/([\d.]+(?: \(\d+\))?)", ua)
    android = re.search(r"Android (\d+)[^;)]*(?:; ([^;)]+?)(?: Build/[^;)]*)?(?=[;)]))?", ua)
    apple = re.search(r"\b(iPhone|iPad)\b.*? OS (\d+(?:_\d+)?)", ua)
    source, device = "site", ""
    if android:
        model = android[2] if android[2] and android[2] not in ("K", "wv") else ""
        device = " · ".join(x for x in (f"Android {android[1]}", model) if x)
        source = "android" if app or "; wv)" in ua else "site"
    elif apple:
        device = f"iOS {apple[2].replace('_', '.')}"
        source = "iphone" if app or "Safari/" not in ua else "site"
    else:
        device = next((name for word, name in (("Windows", "Windows"), ("Macintosh", "Mac"), ("Linux", "Linux"))
                       if word in ua), "")
    return {"source": source, "version": app[1] if app else "", "device": device[:60]}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _fingerprint(*parts: object) -> str:
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode()).hexdigest()


def of_a_deploy(kind: str, message: str, at: datetime) -> bool:
    """A 502 to 504 of the seconds a new version takes to start (some 20 s without a server at each one): nobody's
    problem to solve. A longer outage began before them, and is told."""
    return (kind == "reseau" and re.search(r"\(50[234]\)", message) is not None
            and timedelta(seconds=-60) <= at - STARTED <= timedelta(seconds=30))


async def record(db: AsyncSession, *, user_id: int | None, kind: str, message: str,
                 client: dict[str, str] | None = None, brand: str = "", screen: str = "", detail: str = "",
                 step: int | None = None, at: datetime | None = None, alert: bool = True) -> None:
    """One problem kept (counted when already known) and, new or not, handed to the tracker, or to the mails, which
    hold back what they said within the hour. `alert`: False where the caller logs an ERROR itself. `client`: client_of's. Never raises: what went wrong already did. The caller's transaction commits it."""
    said = client or {}
    source, version, device = said.get("source", "site"), said.get("version", "")[:40], said.get("device", "")[:60]
    try:
        async with db.begin_nested():
            count = await _keep(db, user_id=user_id, kind=kind, message=clean_message(message) or KINDS[kind],
                                source=source, version=version, device=device, brand=brand,
                                screen=clean_screen(screen), detail=clean_stack(detail), step=step, at=at or _now())
    except Exception:
        logger.warning("A problem could not be kept (%s, %s)", kind, source, exc_info=True)
        return
    if not count or not alert:
        return
    if sentry.on():
        # anyone can write a visitor's report: sent once, all of a kind in one issue
        if user_id is not None or count == 1:
            _track(user_id=user_id, kind=kind, message=clean_message(message), source=source, version=version,
                   device=device, brand=brand, screen=clean_screen(screen), detail=clean_stack(detail), step=step, at=at)
    elif kind not in QUIET and user_id is not None:
        _alert(user_id=user_id, kind=kind, message=clean_message(message), source=source, version=version, device=device,
               brand=brand, screen=clean_screen(screen), step=step, count=count)


async def _keep(db: AsyncSession, **row) -> int:
    """How many times it has been seen with this one; 0 when it is not kept."""
    key = _fingerprint(*(row[k] for k in ("user_id", "kind", "source", "brand", "screen", "message", "step")))
    at = row.pop("at")
    again = (update(AppProblem).where(AppProblem.fingerprint == key)
             .values(count=AppProblem.count + 1, last_at=at, version=row["version"], device=row["device"],
                     detail=row["detail"], solved_at=None).returning(AppProblem.count)
             .execution_options(synchronize_session=False))
    if (count := (await db.execute(again)).scalar()) is not None:
        return count
    if row["user_id"] is None:
        visitors = await db.scalar(select(func.count(AppProblem.id)).where(AppProblem.user_id.is_(None)))
        if (visitors or 0) >= MAX_VISITOR_ROWS:
            return 0
    try:
        async with db.begin_nested():
            db.add(AppProblem(fingerprint=key, first_at=at, last_at=at, count=1, **row))
        return 1
    except IntegrityError:  # the same one, from another worker, just now
        return (await db.execute(again)).scalar() or 0


def _track(*, user_id: int | None, kind: str, message: str, source: str, version: str, device: str, brand: str,
           screen: str, detail: str, step: int | None, at: datetime | None) -> None:
    """The problem as an event of the tracker. One issue per problem, whoever met it and on whatever phone: these are
    its tags. A cut network is one issue for every page."""
    title = " : ".join(x for x in (BRANDS.get(brand, ""), KINDS[kind].lower() if brand else KINDS[kind]) if x)
    if step:
        message = f"{message} Arrêtée après : {STEPS[step].lower()}"
    group = ([kind] if kind == "reseau" else [kind, brand, screen, message])
    frames = []
    for line in reversed(detail.splitlines()):  # the tracker reads the innermost place last
        place, row, col = line.rsplit(":", 2)
        fn, _, file = place.rpartition(" ")
        frames.append({"function": fn or "?", "filename": file, "lineno": int(row), "colno": int(col), "in_app": True})
    tags = {"appareil": SOURCES[source], "version": version, "système": device, "marque": BRANDS.get(brand, "")}
    sentry.tell(title=title, message=message, level="fatal" if kind == "plantage" else "warning" if kind in QUIET
                else "error", group=group if user_id is not None else ["visiteur", kind], where=screen, frames=frames,
                tags={k: v for k, v in tags.items() if v}, user_id=user_id, at=at)


def _alert(*, user_id: int, kind: str, message: str, source: str, version: str, device: str, brand: str, screen: str,
           step: int | None, count: int) -> None:
    where = " ".join(x for x in (SOURCES[source], version) if x)
    title = " : ".join(x for x in (BRANDS.get(brand, ""), KINDS[kind].lower() if brand else KINDS[kind]) if x)
    lines = [f"{title} ({where})", f"Message : {message}"]
    if step:
        lines.append(f"Arrêtée après : {STEPS[step].lower()}")
    if screen:
        lines.append(f"Écran : {screen}")
    if device:
        lines.append(f"Appareil : {device}")
    lines += [f"Compte n° {user_id}, vu {count} fois"]
    logger.error("%s", "\n".join(lines), extra={"alert_kind": "|".join((kind, source, brand, screen, message))})


# ── a brand's connection, from the tap to the return ─────────────────────────────────────────────────────────────

async def began(db: AsyncSession, user_id: int, brand: str, step: int, user_agent: str | None = None) -> None:
    """The connection reached `step`. The app's sign-in sheet is a browser of its own: once an app began it, it keeps
    that app's name. Never raises; the caller's transaction commits it."""
    if brand not in BRANDS:
        return
    client = client_of(user_agent)
    try:
        async with db.begin_nested():
            row = await db.scalar(select(ConnectAttempt).where(ConnectAttempt.user_id == user_id,
                                                               ConnectAttempt.brand == brand).with_for_update())
            if row is None:
                db.add(ConnectAttempt(user_id=user_id, brand=brand, step=step, updated_at=_now(), **client))
                return
            since = _now() - _aware(row.updated_at)
            if step == TAPPED and since < timedelta(seconds=10):
                return  # the tap's own report, come after the page it opened
            fresh = since < LEFT_AFTER
            if step <= ASKED or not fresh:
                row.source, row.version, row.device = client["source"], client["version"], client["device"]
            row.step, row.updated_at = step, _now()
    except Exception:
        logger.warning("Connection attempt of user %d with %s not followed", user_id, brand, exc_info=True)


async def finished(db: AsyncSession, user_id: int, brand: str, *, connected: bool) -> None:
    """The way back came: connected (its earlier problems are solved) or given up by the athlete."""
    try:
        async with db.begin_nested():
            await db.execute(delete(ConnectAttempt).where(ConnectAttempt.user_id == user_id,
                                                          ConnectAttempt.brand == brand))
            if connected:
                await db.execute(update(AppProblem).where(
                    AppProblem.user_id == user_id, AppProblem.brand == brand, AppProblem.solved_at.is_(None),
                    AppProblem.kind.in_(("connexion", "inacheve"))).values(solved_at=_now())
                    .execution_options(synchronize_session=False))
    except Exception:
        logger.warning("Connection attempt of user %d with %s not closed", user_id, brand, exc_info=True)


async def failed(db: AsyncSession, user_id: int, brand: str, message: str, user_agent: str | None = None, *,
                 alert: bool = True) -> None:
    """The connection came back without a link. `alert`: False where the route already logs an ERROR, mailed."""
    client = client_of(user_agent)
    try:
        async with db.begin_nested():
            row = await db.scalar(select(ConnectAttempt).where(ConnectAttempt.user_id == user_id,
                                                               ConnectAttempt.brand == brand))
            if row is not None:
                client = {"source": row.source, "version": row.version, "device": row.device}
                await db.delete(row)
    except Exception:
        logger.warning("Connection attempt of user %d with %s not closed", user_id, brand, exc_info=True)
    await record(db, user_id=user_id, kind="connexion", brand=brand, message=message, alert=alert, client=client)


async def sweep(db: AsyncSession) -> int:
    """The attempts left on the way become problems; the old problems go. How many were left. Stopped at our own page
    (« Continuer avec Garmin ») in an app before 1.1.0 (14): not told, those do not say that their sheet was closed
    (four false alerts, 25 Dec 2026). Since (14) a closed sheet is said at once: a stop there is somebody held on that
    page, and it is told (a tester had no brand connected after six tries that this rule kept silent, 26 Dec 2026)."""
    limit = _now() - LEFT_AFTER
    rows = (await db.scalars(select(ConnectAttempt).where(ConnectAttempt.updated_at < limit)
                             .with_for_update(skip_locked=True))).all()
    left = [row for row in rows if row.step != CONFIRM or _says_closed(row.version)]
    for row in left:
        await record(db, user_id=row.user_id, kind="inacheve", brand=row.brand, step=row.step,
                     client={"source": row.source, "version": row.version, "device": row.device}, at=_aware(row.updated_at),
                     message="Commencée, puis plus rien : ni retour, ni annulation.")
    for row in rows:
        await db.delete(row)
    await db.execute(delete(AppProblem).where(AppProblem.last_at < _now() - KEPT)
                     .execution_options(synchronize_session=False))
    await db.commit()
    return len(left)


def _says_closed(version: str) -> bool:
    """An app's « 1.1.0 (14) » and later: it reports the sheet its athlete closed."""
    build = re.search(r"\((\d+)\)", version or "")
    return build is not None and int(build.group(1)) >= 14


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
