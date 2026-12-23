from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.templating import Jinja2Templates

from app.csrf import check_csrf, csrf
from app.dependencies import get_current_user, get_db
from app.models.muscles import MuscleTest
from app.models.user import User
from app.services import health_consent, muscles
from app.services.viz import d_full

router = APIRouter(prefix='/sante/muscles', tags=['muscles'])
templates = Jinja2Templates(directory='app/templates')
templates.env.filters["d_full"] = d_full
FIELDS: tuple[str, ...] = ('tested_on', 'notes', *(f"{t['key']}_{side}" if t['sides'] else str(t['key'])
                                                   for t in muscles.TESTS
                                                   for side in (('left', 'right') if t['sides'] else ('',))))


async def owned(db, user, test_id):
    row = await db.scalar(select(MuscleTest).where(MuscleTest.user_id == user.id, MuscleTest.id == test_id))
    if row is None:
        raise HTTPException(404, 'Test introuvable.')
    return row


async def render(request, user, db, *, selected=None, edit=None, values=None, error=None):
    tests = (await db.scalars(select(MuscleTest).where(MuscleTest.user_id == user.id)
                             .order_by(MuscleTest.tested_on.desc(), MuscleTest.id.desc()).limit(200))).all()
    current = selected or (tests[0] if tests else None)
    # the session before it: its values drawn as a mark on each bar, to see the progress
    previous = next((t for t in tests if current and (t.tested_on, t.id) < (current.tested_on, current.id)), None)
    return templates.TemplateResponse(request, 'muscles.html', context=dict(
        user=user, tests=tests, current=current, previous=previous,
        rows=muscles.rows(current, previous) if current else [],
        ratios=muscles.trunk_ratios(current) if current else [],
        to_work=muscles.to_work(current) if current else [], catalog=muscles.TESTS, number_label=muscles.number_label,
        values=values or muscles.form_values(edit), edit=edit, error=error, csrf=csrf(request),
        **(health_consent.texts() if not health_consent.given(user) else {})),
        status_code=400 if error else 200, headers={'Cache-Control': 'no-store'})


@router.get('')
async def index(request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await render(request, user, db)


@router.get('/{test_id}')
async def detail(request: Request, test_id: int, user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)):
    return await render(request, user, db, selected=await owned(db, user, test_id))


@router.get('/{test_id}/modifier')
async def edit(request: Request, test_id: int, user: User = Depends(get_current_user),
               db: AsyncSession = Depends(get_db)):
    row = await owned(db, user, test_id)
    return await render(request, user, db, selected=row, edit=row)


@router.post('')
async def save(request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    # Bounded form parser; no files, no client-owned user ID or computed result.
    form = await request.form(max_fields=40, max_files=0, max_part_size=4096)
    check_csrf(request, str(form.get('csrf_token', '')))
    row = None
    if form.get('test_id'):
        try:
            test_id = int(str(form['test_id']))
        except (ValueError, TypeError):
            raise HTTPException(400, 'Test invalide.') from None
        row = await owned(db, user, test_id)
    typed = {k: str(form.get(k, ''))[:1000] for k in FIELDS}
    try:
        values = muscles.parse(form)
    except ValueError as exc:
        return await render(request, user, db, selected=row, edit=row, values=typed, error=str(exc))
    # muscle tests are health data: saved with the athlete's consent only (the form's box when not given yet)
    if not health_consent.given(user):
        if form.get('health_consent') != '1':
            return await render(request, user, db, selected=row, edit=row, values=typed, error=health_consent.MISSING)
        health_consent.record(user)
    if row is None:
        row = MuscleTest(user_id=user.id, **values)
        db.add(row)
    else:
        for key, value in values.items():
            setattr(row, key, value)
    await db.flush()
    await db.commit()  # the test's page is the next request
    return RedirectResponse(f'/sante/muscles/{row.id}', status_code=303)


@router.post('/{test_id}/supprimer')
async def delete(request: Request, test_id: int, csrf_token: str = Form(),
                 user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    check_csrf(request, csrf_token)
    await db.delete(await owned(db, user, test_id))
    await db.commit()
    return RedirectResponse('/sante/muscles', status_code=303)
