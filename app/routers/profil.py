from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app.dependencies import get_current_user, get_db
from app.models.user import User
from app.services import athlete_profile

router = APIRouter(prefix='/sante/profil', tags=['profil'])
templates = Jinja2Templates(directory='app/templates')


@router.get('')
async def index(request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    profile = await athlete_profile.for_athlete(db, user.id)
    return templates.TemplateResponse(request, 'profil.html', context=dict(
        user=user, p=profile, ap=athlete_profile), headers={'Cache-Control': 'no-store'})
