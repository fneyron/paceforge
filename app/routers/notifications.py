"""« Ne plus recevoir ces mails »: the link at the foot of a notification's mail (services/notifications), without
signing in. Its signed token names the account and can do nothing else. A GET changes nothing (a mailbox's scanner
opens every link): the page's button does, and so does the mailbox's own « Se désabonner » (RFC 8058: a POST)."""
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app.dependencies import get_db
from app.models.user import User
from app.services import notifications, problems

logger = logging.getLogger(__name__)
router = APIRouter(tags=["notifications"])
templates = Jinja2Templates(directory="app/templates")

# where a new version is taken: TestFlight while the iPhone app is not on the App Store (docs/notifications.md)
STORES = {"iOS": ("TestFlight", "https://testflight.apple.com/v1/app/6821579538"),
          "Android": ("Google Play", "https://play.google.com/store/apps/details?id=fr.paceforge.mobile")}


def _page(request: Request, token: str, state: str, status_code: int = 200) -> HTMLResponse:
    return templates.TemplateResponse(request, "mail_off.html", status_code=status_code, context={
        "token": token, "state": state}, headers={"Cache-Control": "no-store", "Referrer-Policy": "same-origin"})


async def _account(db: AsyncSession, token: str) -> User | None:
    user_id = notifications.mail_off_user(token)
    return await db.get(User, user_id) if user_id is not None else None


@router.get("/notifications/mail", response_class=HTMLResponse, include_in_schema=False)
async def ask(request: Request, token: str = "", db: AsyncSession = Depends(get_db)):
    user = await _account(db, token)
    if user is None:
        return _page(request, "", "inconnu", 404)
    return _page(request, token, "demande" if notifications.wants(user, notifications.MAIL) else "fait")


@router.post("/notifications/mail", response_class=HTMLResponse, include_in_schema=False)
async def stop(request: Request, token: str = "", db: AsyncSession = Depends(get_db)):
    user = await _account(db, token)
    if user is None:
        return _page(request, "", "inconnu", 404)
    notifications.choose(user, notifications.MAIL, "off")
    await db.commit()
    logger.info("User %d turned the notifications' mails off from a mail", user.id)
    return _page(request, token, "fait")


@router.get("/mise-a-jour", response_class=HTMLResponse, include_in_schema=False)
async def update_app(request: Request):
    """Where the notification of a new version leads: this phone's store."""
    client = problems.client_of(request.headers.get("user-agent"))
    store, url = STORES.get(client["device"].split(" ")[0], ("", ""))
    return templates.TemplateResponse(request, "update_app.html", headers={"Cache-Control": "no-store"}, context={
        "store": store, "url": url, "in_app": client["source"] != "site"})
