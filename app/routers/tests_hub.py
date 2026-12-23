"""Mes tests: the lactate threshold tests and the muscle tests on one page, opened from Coaching's options (owner,
19 Dec 2026: « Pour les test dans seuils lactate met ailleurs améliore »). Each test keeps its own page
(/sante/lactate, /sante/muscles); this one says the latest result of each and what changed since a comparable one."""
from datetime import date

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app.dependencies import get_db
from app.models.lactate import LactateTest
from app.models.muscles import MuscleTest
from app.models.user import User
from app.routers.coaching import coaching_user
from app.services import lactate, muscles
from app.services.viz import d_full

router = APIRouter(prefix='/coaching/tests', tags=['tests'])
templates = Jinja2Templates(directory='app/templates')
templates.env.filters["d_full"] = d_full


def ago(day: date, today: date | None = None) -> str:
    days = ((today or date.today()) - day).days
    if days < 1:
        return 'aujourd’hui'
    if days < 14:
        return f'il y a {days} jour{"s" if days > 1 else ""}'
    if days < 61:
        return f'il y a {days // 7} semaines'
    return f'il y a {days // 30} mois'


@router.get('')
# a page of Coaching: 404 where Coaching is off for the account, as its other pages
async def index(request: Request, user: User = Depends(coaching_user), db: AsyncSession = Depends(get_db)):
    lac = (await db.scalars(select(LactateTest).where(LactateTest.user_id == user.id)
                           .order_by(LactateTest.tested_on.desc(), LactateTest.id.desc()).limit(50))).all()
    mus = await db.scalar(select(MuscleTest).where(MuscleTest.user_id == user.id)
                          .order_by(MuscleTest.tested_on.desc(), MuscleTest.id.desc()).limit(1))
    latest = lac[0] if lac else None
    levels = lactate.thresholds(latest) if latest else None
    return templates.TemplateResponse(request, 'tests.html', context=dict(
        user=user, lac=latest, levels=levels, history=lactate.history(lac),
        mus=mus, to_work=muscles.to_work(mus) if mus else [], ago=ago),
        headers={'Cache-Control': 'no-store'})
