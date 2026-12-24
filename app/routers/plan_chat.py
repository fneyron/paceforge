"""Coaching › « Discuter de mon plan » (services/plan_chat): the athlete's own, never a follower's. 404 while the AI is
not configured for the account; without a plan, back to Coaching."""
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response
from starlette.templating import Jinja2Templates

from app.dependencies import get_db
from app.models.user import User
from app.routers.coaching import coaching_user
from app.services import coaching as co
from app.services import chat_files, plan_chat

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/coaching/discussion", tags=["coaching"])
templates = Jinja2Templates(directory="app/templates")
NO_STORE = {"Cache-Control": "no-store"}


async def chat_user(user: User = Depends(coaching_user)) -> User:
    if not plan_chat.offered(user):
        raise HTTPException(status_code=404)
    return user


async def _context(db: AsyncSession, user: User, error: str | None = None, draft: str = "") -> dict:
    c = await co.clock(db, user)
    on = plan_chat.active(user)
    rows = await plan_chat.messages(db, user.id, c.now) if on else []
    items = plan_chat.view(rows, c.now, c.zone)
    waiting = bool(items and items[-1]["waiting"])
    if not waiting:
        await plan_chat.draw(db, user, rows, items, c.now)
    return {"user": user, "on": on, "items": items, "waiting": waiting, "error": error,
            "draft": draft, "chat": plan_chat}


async def _thread(request: Request, db: AsyncSession, user: User, error: str | None = None, draft: str = "") -> Response:
    """The conversation swapped in place, or the page for a browser without JavaScript."""
    context = await _context(db, user, error, draft)
    name = "partials/plan_chat.html" if request.headers.get("HX-Request") == "true" else "plan_chat.html"
    return templates.TemplateResponse(request, name, context=context, headers=NO_STORE)


@router.get("", response_class=HTMLResponse)
async def page(request: Request, seance: int | None = None, sortie: int | None = None,
               course: int | None = None, user: User = Depends(chat_user),
               db: AsyncSession = Depends(get_db)):
    if await co.get_plan(db, user.id) is None:
        return RedirectResponse("/coaching", status_code=303)
    about = await plan_chat.about(db, user, seance, sortie, course)
    context = {**await _context(db, user), "about": about}
    return templates.TemplateResponse(request, "plan_chat.html", context=context, headers=NO_STORE)


@router.get("/fil", response_class=HTMLResponse)
async def thread(request: Request, user: User = Depends(chat_user), db: AsyncSession = Depends(get_db)):
    """Asked again while an answer is on its way. Still on its way: nothing is swapped (a draft being typed stays)."""
    context = await _context(db, user)
    if context["waiting"]:
        return Response(status_code=204, headers=NO_STORE)
    return templates.TemplateResponse(request, "partials/plan_chat.html", context=context, headers=NO_STORE)


@router.post("", response_class=HTMLResponse)
async def send(request: Request, text: str = Form(default=""), fichier: UploadFile | None = File(default=None), user: User = Depends(chat_user),
               db: AsyncSession = Depends(get_db)):
    if not plan_chat.active(user) or await co.get_plan(db, user.id) is None:
        raise HTTPException(status_code=404)
    try:
        file = await fichier.read(chat_files.MAX_BYTES + 1) if fichier is not None and fichier.filename else None
        reply = await plan_chat.post(db, user, text, file=file)
    except co.Invalid as e:
        await db.commit()  # (nothing of it was written: only the plan's own reading)
        return await _thread(request, db, user, error=str(e), draft=text)
    await db.commit()
    plan_chat.queue(reply.id)
    if request.headers.get("HX-Request") != "true":
        return RedirectResponse("/coaching/discussion#fin", status_code=303)
    return await _thread(request, db, user)


@router.post("/accord")
async def consent(value: str = Form(default=""), user: User = Depends(chat_user), db: AsyncSession = Depends(get_db)):
    if value not in ("on", "off"):
        raise HTTPException(status_code=422)
    await plan_chat.set_consent(db, user, value == "on")
    await db.commit()
    logger.info("User %d turned the plan's discussion %s", user.id, value)
    return RedirectResponse("/coaching/discussion", status_code=303)


@router.post("/effacer")
async def erase(user: User = Depends(chat_user), db: AsyncSession = Depends(get_db)):
    await plan_chat.erase(db, user.id)
    await db.commit()
    return RedirectResponse("/coaching/discussion", status_code=303)


@router.post("/{message_id}/appliquer", response_class=HTMLResponse)
async def apply(message_id: int, request: Request, user: User = Depends(chat_user), db: AsyncSession = Depends(get_db)):
    if not plan_chat.active(user):
        raise HTTPException(status_code=404)
    try:
        await plan_chat.apply(db, user, message_id)
    except co.Invalid as e:
        await db.commit()  # (nothing of it was written: only the plan's own reading)
        return await _thread(request, db, user, error=str(e))
    await db.commit()
    from app.services import watch_targets

    watch_targets.queue(user.id)  # the sessions changed, on the athlete's watch too
    logger.info("Plan chat: proposal %d applied by user %d", message_id, user.id)
    return await _thread(request, db, user)
