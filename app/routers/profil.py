from fastapi import APIRouter
from fastapi.responses import RedirectResponse

router = APIRouter(prefix='/sante/profil', tags=['profil'])


@router.get('')
async def index():
    """Forces et faiblesses left Santé (owner, 18 Dec. 2026: « Force est pas terrible retire »): its old address
    leads to the page."""
    return RedirectResponse('/sante', status_code=302)
