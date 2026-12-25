"""A setting saved without drawing its page again (static/js/quick-save.js, docs/navigation.md › « Un réglage répond au
doigt »): the switch or the chip already shows the choice, the page only needs to know that it is kept. 204 says so;
anything else (a sign-in asked, a choice refused, a page) makes the page read itself again."""
from fastapi import Request
from fastapi.responses import RedirectResponse, Response

HEADER = "x-pf-save"


def saved(request: Request, url: str) -> Response:
    """The choice is kept: 204 to a page that shows it already, else (no script, an older page) the redirect."""
    if request.headers.get(HEADER) == "1":
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    return RedirectResponse(url, status_code=303)
