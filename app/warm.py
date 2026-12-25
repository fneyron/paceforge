"""A worker made ready before its first pages (owner, 25 Dec 2026: « améliore la latence globale de l'application »).

Each of the four workers used to compile a page's templates and import its services while an athlete waited for it:
about a second more for the first Coaching or Santé of each worker, after every deployment. Done in a thread as the
worker starts: the health check and the pages are never held back. Each router has its own Jinja environment; the
compiled code is shared between them, so that base.html is compiled once, not seventeen times."""
import importlib
import logging
import sys
import threading
from time import perf_counter
from types import CodeType

import jinja2
from starlette.templating import Jinja2Templates

logger = logging.getLogger(__name__)

# what the pages import in their functions, against import cycles or for a feature that may be off
MODULES = ("app.services.sante", "app.services.sante_context", "app.services.training_view", "app.services.plan_ai",
           "app.services.block_response", "app.services.coaching_around", "app.services.coaching_events",
           "app.services.coaching_runs", "app.services.coaching_today", "app.services.club", "app.services.events",
           "app.services.push_ressenti", "app.services.runner_form", "app.services.activity_dedupe",
           "app.tasks.coaching", "app.tasks.official_connectors", "app.tasks.plan_ai")


class SharedCode(jinja2.BytecodeCache):
    """The templates' compiled code, in this worker's memory, for all its environments."""

    def __init__(self) -> None:
        self.kept: dict[str, tuple[str, CodeType]] = {}

    def load_bytecode(self, bucket: jinja2.bccache.Bucket) -> None:
        kept = self.kept.get(bucket.key)
        if kept is not None and kept[0] == bucket.checksum:  # the source as it was compiled
            bucket.code = kept[1]

    def dump_bytecode(self, bucket: jinja2.bccache.Bucket) -> None:
        if bucket.code is not None:
            self.kept[bucket.key] = (bucket.checksum, bucket.code)


def environments() -> list[jinja2.Environment]:
    """Every environment the routers draw with; the calendar's and Santé's first."""
    first = ("app.routers.coaching", "app.routers.sante")
    found = {name: m.templates.env for name, m in list(sys.modules.items())
             if name.startswith("app.") and isinstance(getattr(m, "templates", None), Jinja2Templates)}
    return list(dict.fromkeys(found[name] for name in sorted(found, key=lambda n: (n not in first, n))))


def warm() -> None:
    """Never raises: a page not made ready is compiled when it is asked, as before."""
    began = perf_counter()
    try:
        shared, count = SharedCode(), 0
        for env in environments():
            env.bytecode_cache = shared
            for name in env.list_templates(extensions=["html"]):
                try:
                    env.get_template(name)
                    count += 1
                except jinja2.TemplateError:  # a filter this router does not have: not a page of its own
                    continue
        for module in MODULES:
            importlib.import_module(module)
        logger.info("Worker ready: %d templates in %.0f ms", count, (perf_counter() - began) * 1000)
    except Exception:
        logger.warning("The worker could not be made ready", exc_info=True)


_started = threading.Event()


def start() -> None:
    """Once per process."""
    if _started.is_set():
        return
    _started.set()
    threading.Thread(target=warm, name="warm", daemon=True).start()
