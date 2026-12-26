"""The owner's own message to everyone who has the app (owner, 2026-12-25: « non mais juste d'ici pour envoyer une notif
à tout les users »): no page for it, a command run in the app's container (docs/notifications.md).

    python -m app.announce compte
    python -m app.announce essai MAIL TITLE BODY [PAGE]
    python -m app.announce tous TITLE BODY [PAGE]

Rows of `notifications`, like the rest: sent by the worker within the minute, never at night. `tous` refuses words that
were not tried first (`essai`), and never tells anyone the same words twice, however often it is run: whoever had the
trial is not told again.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import func, select

from app.models.notification import Notification
from app.models.push import PushToken
from app.models.user import User
from app.services import notifications as nt
from app.services import push_ressenti

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

PAGE = "/coaching"
TITLE_MAX, BODY_MAX = 50, 178  # choix pratique: past it, a locked phone cuts the words


class Refused(ValueError):  # noqa: N818
    """Nothing was sent; why."""


def _check(title: str, body: str, page: str) -> str:
    """The words' own key; Refused when they cannot leave as they are."""
    if not title.strip() or not body.strip():
        raise Refused("titre ou texte vide")
    if len(title) > TITLE_MAX or len(body) > BODY_MAX:
        raise Refused(f"trop long : titre {len(title)}/{TITLE_MAX}, texte {len(body)}/{BODY_MAX}")
    if page.split("#")[0].split("?")[0] != PAGE and push_ressenti.opened(page) is None:
        raise Refused(f"une notification ne peut pas ouvrir {page}")
    return hashlib.sha256("\0".join((title, body, page)).encode()).hexdigest()[:24]


async def _reached(db: AsyncSession) -> list[User]:
    """Who has a phone to tell, and did not turn every notification off."""
    users = await db.scalars(select(User).where(User.id.in_(select(PushToken.user_id))).order_by(User.id))
    return [u for u in users if nt.wants(u, nt.ANNOUNCE)]


async def count(db: AsyncSession) -> str:
    ids = [u.id for u in await _reached(db)]
    phones = dict((await db.execute(select(PushToken.platform, func.count()).where(PushToken.user_id.in_(ids))
                                    .group_by(PushToken.platform))).all())
    return (f"{len(ids)} personnes, {sum(phones.values())} téléphones "
            f"({phones.get('ios', 0)} iPhone, {phones.get('android', 0)} Android)")


async def trial(db: AsyncSession, mail: str, title: str, body: str, page: str = PAGE,
                now: datetime | None = None) -> str:
    key = _check(title, body, page)
    user = await db.scalar(select(User).where(func.lower(User.email) == mail.strip().lower()))
    if user is None:
        raise Refused("aucun compte à cette adresse")
    phones = await db.scalar(select(func.count()).select_from(PushToken).where(PushToken.user_id == user.id))
    if not phones:
        raise Refused("ce compte n’a aucun téléphone à prévenir")
    if not nt.wants(user, nt.ANNOUNCE):
        raise Refused("ce compte a coupé toutes les notifications")
    await nt.add(db, user, nt.ANNOUNCE, f"essai:{key}", title, body, page, every=timedelta(0), urgent=True, now=now)
    await db.commit()
    return f"essai en route vers {phones} téléphone(s)"


async def everyone(db: AsyncSession, title: str, body: str, page: str = PAGE, now: datetime | None = None) -> str:
    key = _check(title, body, page)
    tried = await db.scalar(select(Notification.id).where(Notification.key == f"essai:{key}",
                                                          Notification.sent_at.is_not(None)).limit(1))
    if tried is None:
        raise Refused("ce message n’a pas été essayé")
    had = set(await db.scalars(select(Notification.user_id).where(Notification.key == f"essai:{key}")))
    told = 0
    for user in await _reached(db):
        if user.id in had:
            continue
        told += await nt.add(db, user, nt.ANNOUNCE, f"annonce:{key}", title, body, page, now=now)
    await db.commit()
    return f"en route vers {told} personnes"


async def _main(args: argparse.Namespace) -> str:
    from app.database import get_task_session

    async with get_task_session() as db:
        if args.what == "compte":
            return await count(db)
        if args.what == "essai":
            return await trial(db, args.mail, args.title, args.body, args.page)
        return await everyone(db, args.title, args.body, args.page)


def _args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.announce")
    what = parser.add_subparsers(dest="what", required=True)
    what.add_parser("compte")
    one, everybody = what.add_parser("essai"), what.add_parser("tous")
    one.add_argument("mail")
    for command in (one, everybody):
        command.add_argument("title")
        command.add_argument("body")
        command.add_argument("page", nargs="?", default=PAGE)
    return parser.parse_args(argv)


if __name__ == "__main__":
    try:
        print(asyncio.run(_main(_args())))  # noqa: T201
    except Refused as why:
        raise SystemExit(f"Rien n’est parti : {why}") from None
