"""Reports of what went wrong on a screen (services/problems), and the owner's page that lists them."""
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app import features
from app.dependencies import get_current_user, get_db, get_optional_user
from app.models.mobile import MobileDevice
from app.models.user import User
from app.services import problems
from app.services.auth import client_ip, over_quota

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="app/templates")
router = APIRouter(tags=["problems"])
MAX_BYTES = 8 * 1024


class Report(BaseModel):
    """`touche`: a brand's « Connecter » was touched, the first step of its connection (not a problem yet);
    `annule`: given up on our own page."""
    kind: Literal["plantage", "ecran", "script", "reseau", "refus", "connexion", "touche", "annule"]
    message: str = Field(default="", max_length=2000)
    stack: str = Field(default="", max_length=6000)
    screen: str = Field(default="", max_length=600)
    brand: str = Field(default="", max_length=16)
    # said by the app only: its name, its version and build, the phone's system; a page's are read from its request
    app: Literal["android", "iphone"] | None = None
    version: str = Field(default="", max_length=40)
    device: str = Field(default="", max_length=60)
    at: datetime | None = None  # kept on the phone until the network came back


async def _account(request: Request, db: AsyncSession, user: User | None) -> int | None:
    """The page's session, else the paired phone's token (read only: nothing of its expiry moves)."""
    if user is not None:
        return user.id
    header = request.headers.get("authorization", "")
    if not header.startswith("Bearer ") or len(header) > 200:
        return None
    from app.routers.mobile import digest, utc

    used = digest(header[7:])
    phone = await db.scalar(select(MobileDevice).where(or_(MobileDevice.token_hash == used,
                                                           MobileDevice.prev_token_hash == used)))
    return phone.user_id if phone is not None and utc(phone.expires_at) > datetime.now(timezone.utc) else None


@router.post("/api/problems", include_in_schema=False)
async def report(request: Request, user: User | None = Depends(get_optional_user), db: AsyncSession = Depends(get_db)):
    """Always an empty 204, kept or not: a page never has to deal with a report that failed."""
    from app.routers.mobile import capped_body

    done = Response(status_code=204)
    raw = await capped_body(request, MAX_BYTES)
    try:
        said = Report.model_validate(json.loads(raw))
    except (ValueError, ValidationError):
        return done
    user_id = await _account(request, db, user)
    subjects = {"ip": client_ip(request), **({"user": user_id} if user_id is not None else {})}
    if await over_quota("problem", **subjects):
        return done
    agent = request.headers.get("user-agent")
    brand = said.brand if said.brand in problems.BRANDS else ""
    if said.kind == "touche":
        if user_id is not None and brand:
            await problems.began(db, user_id, brand, problems.TAPPED, agent)
        return done
    if said.kind == "annule":
        if user_id is not None and brand:
            await problems.finished(db, user_id, brand, connected=False)
        return done
    client = ({"source": said.app, "version": said.version, "device": said.device} if said.app
              else problems.client_of(agent))
    now = datetime.now(timezone.utc)
    at = said.at if said.at and said.at.tzinfo and now - timedelta(days=14) < said.at < now else now
    await problems.record(db, user_id=user_id, kind=said.kind, message=said.message, screen=said.screen, brand=brand,
                          detail=said.stack, at=at, client=client)
    return done


@router.get("/settings/problemes", response_class=HTMLResponse, include_in_schema=False)
async def page(request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not features.owner(user):
        raise HTTPException(404)
    return templates.TemplateResponse(request, "problems.html", context={
        "user": user, "steps": problems.STEP_WORDS, **await problems.listing(db)}, headers={"Cache-Control": "no-store"})
