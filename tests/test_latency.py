"""What keeps the app quick (docs/navigation.md › « Un réglage répond au doigt », app/warm.py)."""
import re
from pathlib import Path

from app import warm
from app.quick_save import saved
from app.routers import coaching, coros, settings

ROOT = Path(__file__).resolve().parents[1]
FORM = re.compile(r'<form[^>]*action="([^"]+)"[^>]*data-pf-save')


def test_every_form_saved_behind_the_page_has_a_route_that_says_so():
    """A route that kept redirecting would be read as a refusal: the choice undone under the finger."""
    actions = {re.sub(r"{{.*?}}", "1", a) for page in (ROOT / "app/templates").rglob("*.html")
               for a in FORM.findall(re.sub(r"{%.*?%}", "", page.read_text(encoding="utf-8")))}
    assert len(actions) == 6
    routes = [r for router in (coaching.router, settings.router, coros.router) for r in router.routes]
    for action in actions:
        found = [r for r in routes if "POST" in (getattr(r, "methods", None) or ())
                 and r.path_regex.match(action)]
        assert found and saved.__name__ in found[0].endpoint.__code__.co_names, action


async def test_a_session_gone_is_never_said_to_be_kept(client):
    r = await client.post("/settings/notifications", data={"kind": "matin", "value": "off"}, headers={"X-PF-Save": "1"})
    assert r.status_code != 204


async def test_every_page_says_how_long_the_server_took(client):
    assert "app;dur=" in (await client.get("/methode")).headers["server-timing"]
    for quiet in ("/health", "/auth/login"):  # a sign-in's time is never said
        assert "server-timing" not in (await client.get(quiet)).headers, quiet


def test_a_worker_compiles_each_page_once_for_all_its_routers():
    envs = warm.environments()
    before = [(env, env.bytecode_cache) for env in envs]
    try:
        warm.warm()
        assert len({id(env.bytecode_cache) for env in envs}) == 1
        assert {"coaching.html", "sante.html"} <= {key[1] for env in envs[:2] for key in list(env.cache)}
    finally:
        for env, cache in before:
            env.bytecode_cache = cache
