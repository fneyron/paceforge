"""The personal API, removed (owner, 5 Dec. 2026: « Supprime la partie api pour les user non ? »).

The official Garmin and COROS connections restrict passing their data on to third parties; a read-only JSON API
that handed an athlete's data to any tool holding a key was a liability few used. So (docs/official-connectors.md
› « API personnelle : supprimée »):
- /api/v1/… has no route at all: a plain 404 (JSON for a script, the 404 page for a browser), with or without a
  key, signed in or out, so that an integration fails loudly instead of reading something else;
- /developpeurs, its public documentation, sends a person who lands there (a bookmark, a search result) to the
  home page, permanently;
- Réglages' two forms (create a key, revoke one), from a page left open, go back to Réglages: nothing is read from
  the request, no key is made.
Every stored key was deleted (alembic w8b9c0d1e2f3); the table stays, empty and unmapped.
"""
from fastapi import APIRouter
from fastapi.responses import RedirectResponse

router = APIRouter(tags=["api-removed"])


@router.get("/developpeurs", include_in_schema=False)
async def developers_removed() -> RedirectResponse:
    return RedirectResponse("/", status_code=301)


@router.post("/settings/api-tokens", include_in_schema=False)
@router.post("/settings/api-tokens/{token_id}/revoke", include_in_schema=False)
async def api_settings_removed() -> RedirectResponse:
    return RedirectResponse("/settings", status_code=303)
