"""Each static file's own version: a hash of its bytes, for its ?v= (owner, 2026-12-19: « améliorer les
performances »). The build id changed every file's URL at every deploy (several a day), so a phone fetched ECharts,
htmx, the stylesheets and the fonts again although none of them had changed; with its own hash a file keeps its URL,
and the browser's year-long copy, until its bytes change. The hash is read from the file as served (the image's
minified interface.css included), once per file and process; a file edited under --reload gets a new one."""

import hashlib
from pathlib import Path

STATIC = Path(__file__).resolve().parent / "static"

_known: dict[str, tuple[tuple[int, int], str]] = {}


def asset_version(path: str) -> str:
    """The version of the static file at `path` (relative to app/static, as in its URL): twelve hex digits of the
    sha256 of its bytes, or "0" for a path that names no file under app/static."""
    rel = path.split("?", 1)[0].replace("\\", "/").lstrip("/")
    if rel.startswith("static/"):
        rel = rel[len("static/"):]
    file = (STATIC / rel).resolve()
    if not file.is_relative_to(STATIC) or not file.is_file():
        return "0"
    stat = file.stat()
    key = (stat.st_mtime_ns, stat.st_size)
    known = _known.get(rel)
    if known and known[0] == key:
        return known[1]
    version = hashlib.sha256(file.read_bytes()).hexdigest()[:12]
    _known[rel] = (key, version)
    return version
