from fastapi import APIRouter
from fastapi.responses import RedirectResponse

router = APIRouter(prefix='/sante/profil', tags=['profil'])


@router.get('')
async def index():
    """Forces et faiblesses is a panel of Santé (owner, 18 Dec. 2026): its first address leads there."""
    return RedirectResponse('/sante#forces-faiblesses', status_code=302)
