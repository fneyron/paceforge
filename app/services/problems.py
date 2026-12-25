"""What went wrong on an athlete's screen, told by itself (docs/problemes.md; owner, 25 Dec 2026: « Il faut remonter
automatiquement les erreurs », then « Ça ne devrait pas rester inaperçu »).

Three sources, one table (app_problems): the app and the pages (routers/problems), the server's own error pages
(app.exceptions), and the brands' connections, each followed from the tap to the return (`began`, `finished`,
`failed`): one that never comes back is a problem too, found by the sweep.

A new problem goes out by mail with the other alerts (app.error_alerts), except the QUIET kinds: a deploy's minute of
502s, a refused address. The owner's page lists them all (`listing`).

Never health data: a message keeps no figure nor quoted text, a stack only its places in the code, an address only
its path without its identifiers.
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.log_redaction import redact
from app.models.problem import AppProblem, ConnectAttempt
from app.models.user import User

logger = logging.getLogger(__name__)

# kind: what it is called on the page and in the mail
KINDS = {"plantage": "L’app s’est fermée toute seule", "connexion": "Connexion refusée ou ratée",
         "inacheve": "Connexion jamais terminée", "ecran": "Message d’erreur affiché",
         "serveur": "Page en erreur", "script": "Bouton ou page qui ne répond plus",
         "reseau": "Serveur injoignable", "refus": "Demande refusée"}
QUIET = ("reseau", "refus")  # on the page, never by mail
SOURCES = {"android": "Android", "iphone": "iPhone", "site": "Site"}
BRANDS = {"strava": "Strava", "coros": "COROS", "garmin": "Garmin", "polar": "Polar", "oura": "Oura", "whoop": "WHOOP",
          "withings": "Withings", "wahoo": "Wahoo", "google": "Google Agenda", "microsoft": "Outlook"}
# a connection's way: how far it went
TAPPED, ASKED, CONFIRM, PROVIDER = 1, 2, 3, 4
STEPS = {TAPPED: "Bouton touché", ASKED: "Fenêtre de connexion demandée", CONFIRM: "Fenêtre de connexion ouverte",
         PROVIDER: "Page de la marque ouverte"}
STEP_WORDS = {TAPPED: "Bouton", ASKED: "Demande", CONFIRM: "Fenêtre", PROVIDER: "Marque"}  # the same, under the drawing
LEFT_AFTER = timedelta(minutes=15)  # an attempt without news for that long will not come back
KEPT = timedelta(days=90)
SHOWN = timedelta(days=30)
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


async def record(db: AsyncSession, *, user_id: int | None, kind: str, message: str,
                 client: dict[str, str] | None = None, brand: str = "", screen: str = "", detail: str = "",
                 step: int | None = None, at: datetime | None = None, alert: bool = True) -> None:
    """One problem kept (counted when already known) and, new or not, handed to the alerts, which hold back what they
    said within the hour. `client`: client_of's. Never raises: what went wrong already did. The caller's transaction commits it."""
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
    # a visitor's report is kept, never mailed: anyone can write one
    if count and alert and kind not in QUIET and user_id is not None:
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
    lines += [f"Compte n° {user_id}, vu {count} fois", f"{settings.BASE_URL.rstrip('/')}/settings/problemes"]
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
    """The attempts left on the way become problems; the old problems go. How many were left."""
    limit = _now() - LEFT_AFTER
    rows = (await db.scalars(select(ConnectAttempt).where(ConnectAttempt.updated_at < limit)
                             .with_for_update(skip_locked=True))).all()
    for row in rows:
        await record(db, user_id=row.user_id, kind="inacheve", brand=row.brand, step=row.step,
                     client={"source": row.source, "version": row.version, "device": row.device}, at=_aware(row.updated_at),
                     message="Commencée, puis plus rien : ni retour, ni annulation.")
        await db.delete(row)
    await db.execute(delete(AppProblem).where(AppProblem.last_at < _now() - KEPT)
                     .execution_options(synchronize_session=False))
    await db.commit()
    return len(rows)


# ── the owner's page ─────────────────────────────────────────────────────────────────────────────────────────────

def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def ago(moment: datetime) -> str:
    s = max(0, (_now() - _aware(moment)).total_seconds())
    if s < 3600:
        return f"il y a {max(1, int(s // 60))} min"
    if s < 86400:
        return f"il y a {int(s // 3600)} h"
    days = int(s // 86400)
    return "hier" if days == 1 else f"il y a {days} j"


async def open_count(db: AsyncSession) -> int:
    """The problems of the last 7 days, neither quiet nor solved: the figure on Réglages' row."""
    return await db.scalar(select(func.count(AppProblem.id)).where(
        AppProblem.last_at >= _now() - timedelta(days=7), AppProblem.solved_at.is_(None),
        AppProblem.kind.not_in(QUIET))) or 0


async def listing(db: AsyncSession) -> dict:
    """The page: who met something these 30 days, then each problem, the newest first, the solved ones last."""
    rows = (await db.execute(select(AppProblem, User.firstname, User.lastname).outerjoin(User, User.id == AppProblem.user_id)
                             .where(AppProblem.last_at >= _now() - SHOWN)
                             .order_by(AppProblem.last_at.desc()).limit(200))).all()
    items: list[dict[str, Any]] = []
    people: dict[int, dict[str, Any]] = {}
    for p, first, last in rows:
        name = " ".join(x for x in (first, f"{last[0]}." if last else "") if x) or (
            f"Compte {p.user_id}" if p.user_id else "Visiteur")
        tone = "ok" if p.solved_at else "muted" if p.kind in QUIET else "warn" if p.kind == "inacheve" else "bad"
        items.append({
            "title": KINDS[p.kind], "brand": BRANDS.get(p.brand, ""), "kind": p.kind, "tone": tone, "name": name,
            "source": p.source, "app": " ".join(x for x in (SOURCES.get(p.source, p.source), p.version) if x),
            "device": p.device, "screen": p.screen, "message": p.message, "detail": p.detail, "count": p.count,
            "ago": ago(p.last_at), "step": p.step or 0, "step_label": STEPS.get(p.step or 0, "")})
        if tone in ("bad", "warn"):
            who = people.setdefault(p.user_id or 0, {"name": name, "count": 0, "tone": "warn"})
            who["count"] += 1
            who["tone"] = "bad" if tone == "bad" else who["tone"]
    order = {"bad": 0, "warn": 0, "muted": 1, "ok": 2}
    items.sort(key=lambda i: order[i["tone"]])  # stable: the newest first within each
    return {"open": [i for i in items if order[i["tone"]] == 0], "quiet": [i for i in items if order[i["tone"]] == 1],
            "solved": [i for i in items if order[i["tone"]] == 2],
            "people": sorted(people.values(), key=lambda w: -w["count"])}
