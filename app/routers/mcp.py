"""PaceForge's MCP server (docs/mcp.md; owner, 23 Dec 2026: « Oui construis »): Claude, linked to an athlete's account,
reads their plan and writes sessions in it.

- `POST /mcp`: JSON-RPC over MCP's Streamable HTTP, one JSON answer per request, nothing kept between two calls. Both
  eras of the protocol: the `initialize` handshake (up to 2025-11-25) and the requests that carry their own version
  (2026-07-28). The tools are services/mcp_tools.
- its OAuth (services/mcp_grants): the discovery documents, `/oauth/register`, `/oauth/authorize` (the consent page, on
  the athlete's own session), `/oauth/token`.

Nothing here reads the session cookie but the consent page, whose form carries the session's token.
"""
import json
import logging
from typing import Any
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy.ext.asyncio import AsyncSession

from app import features
from app.build import BUILD_ID
from app.config import settings
from app.csrf import check_csrf, csrf
from app.dependencies import get_current_user, get_db, get_optional_user
from app.middleware.security import CONTENT_SECURITY_POLICY
from app.models.user import User
from app.routers.mobile import PhoneLimiter
from app.services import health_consent, mcp_grants, mcp_tools
from app.services.auth import client_ip, over_quota
from app.services.mcp_grants import issuer, mcp_url

logger = logging.getLogger(__name__)
templates = Jinja2Templates(directory="app/templates")

MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")
VERSION_KEY, SERVER_KEY = "io.modelcontextprotocol/protocolVersion", "io.modelcontextprotocol/serverInfo"
SERVER = {"name": "PaceForge", "version": BUILD_ID}
ORIGINS = ("https://claude.ai", "https://claude.com")
LISTING_TTL_MS = 5 * 60 * 1000
NO_STORE = {"Cache-Control": "no-store"}
CONSENT_AGE_S = 30 * 60
BACK_COOKIE = "pf_assistant"  # the request to link, while the athlete signs in
QUERY_MAX = 3000

minute_limit = PhoneLimiter(limit=60, window=60, prefix="mcp:rate:minute")
day_limit = PhoneLimiter(limit=2000, window=86400, prefix="mcp:rate:day")


def enabled() -> None:
    if not features.mcp_enabled():
        raise HTTPException(status_code=404)


router = APIRouter(include_in_schema=False, dependencies=[Depends(enabled)])


# ── the discovery documents ─────────────────────────────────────────────────

PUBLIC = {"Cache-Control": "public, max-age=3600", "Access-Control-Allow-Origin": "*"}


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
async def protected_resource():
    return _resource(mcp_url())


@router.get("/.well-known/oauth-protected-resource/mcp/2")
async def protected_resource_new():
    return _resource(mcp_grants.new_url())


def _resource(url: str) -> JSONResponse:
    return JSONResponse({"resource": url, "authorization_servers": [issuer()], "resource_name": "PaceForge",
                         "bearer_methods_supported": ["header"], "scopes_supported": ["plan"]}, headers=PUBLIC)


@router.get("/.well-known/oauth-authorization-server")
async def authorization_server():
    base = issuer()
    return JSONResponse({
        "issuer": base, "authorization_endpoint": f"{base}/oauth/authorize", "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register", "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"], "scopes_supported": ["plan"],
        "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"],
        "authorization_response_iss_parameter_supported": True}, headers=PUBLIC)


# ── OAuth ───────────────────────────────────────────────────────────────────

def _oauth_error(code: str, detail: str = "", status: int = 400) -> JSONResponse:
    return JSONResponse({"error": code, **({"error_description": detail} if detail else {})}, status_code=status,
                        headers=NO_STORE)


async def _flooded(request: Request) -> bool:
    return await over_quota("mcp_auth", ip=client_ip(request))


@router.post("/oauth/register")
async def register(request: Request):
    """RFC 7591: a client gives its name and its callbacks; its id is that, signed (nothing is stored)."""
    if await _flooded(request):
        return _oauth_error("temporarily_unavailable", status=429)
    try:
        body = json.loads(await request.body())
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        return _oauth_error("invalid_client_metadata", "A JSON object is expected.")
    uris = body.get("redirect_uris")
    try:
        client_id, name = mcp_grants.register(body.get("client_name"), uris)
    except mcp_grants.OAuthError as e:
        return _oauth_error(e.code, e.detail)
    return JSONResponse({"client_id": client_id, "client_name": name, "redirect_uris": uris,
                         "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
                         "token_endpoint_auth_method": "none"}, status_code=201, headers=NO_STORE)


FIELDS = ("client_id", "redirect_uri", "state", "code_challenge")


def _back(redirect_uri: str, state: str, **params: str) -> str:
    query = urlencode({**params, **({"state": state} if state else {}), "iss": issuer()})
    return f"{redirect_uri}{'&' if urlsplit(redirect_uri).query else '?'}{query}"


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.SECRET_KEY, salt="mcp-consent")


def _page(request: Request, status: int = 200, form_to: str | None = None, **context) -> HTMLResponse:
    headers = {**NO_STORE, "Referrer-Policy": "same-origin"}
    if form_to:  # a browser checks where a posted form is redirected: the assistant's callback, for this page only
        parts = urlsplit(form_to)
        headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY.replace(
            "form-action 'self'", f"form-action 'self' {parts.scheme}://{parts.netloc}")
    return templates.TemplateResponse(request, "mcp_authorize.html", context=context, status_code=status,
                                      headers=headers)


@router.get("/oauth/authorize", response_class=HTMLResponse)
async def authorize(request: Request, user: User | None = Depends(get_optional_user)):
    """The consent page. A client or a callback that does not hold is told here, never sent anywhere."""
    q = {name: request.query_params.get(name, "") for name in FIELDS}
    query = str(request.url.query)
    name = mcp_grants.client_name(q["client_id"], q["redirect_uri"]) if len(query) <= QUERY_MAX else None
    if name is None:
        return _page(request, 400, user=user, dead=True)
    refused = None
    if request.query_params.get("response_type") != "code":
        refused = "unsupported_response_type"
    elif request.query_params.get("code_challenge_method") != "S256" \
            or not mcp_grants.CHALLENGE.fullmatch(q["code_challenge"]):
        refused = "invalid_request"
    elif not mcp_grants.is_ours(request.query_params.get("resource", mcp_url())):
        refused = "invalid_target"
    if refused:
        return RedirectResponse(_back(q["redirect_uri"], q["state"], error=refused), status_code=302, headers=NO_STORE)
    if user is None:
        response = RedirectResponse("/auth/login?next=assistant", status_code=302, headers=NO_STORE)
        response.set_cookie(BACK_COOKIE, _signer().dumps(query), max_age=CONSENT_AGE_S, path="/oauth",
                            secure=not settings.DEBUG, httponly=True, samesite="lax")
        return response
    local = mcp_grants.is_loopback(q["redirect_uri"])
    return _page(request, form_to=q["redirect_uri"], user=user, name=name, local=local,
                 host=urlsplit(q["redirect_uri"]).hostname, asked=_signer().dumps(q), csrf=csrf(request),
                 health=health_consent.given(user), coaching=features.coaching_for(user))


@router.get("/oauth/reprendre")
async def resume(request: Request, _user: User = Depends(get_current_user)):
    """Where a sign-in asked by the consent page lands (auth.AFTER_LOGIN « assistant »): the request kept."""
    try:
        query = _signer().loads(request.cookies.get(BACK_COOKIE) or "", max_age=CONSENT_AGE_S)
    except BadData:
        query = None
    response = RedirectResponse(f"/oauth/authorize?{query}" if query else "/settings#assistants", status_code=303,
                                headers=NO_STORE)
    response.delete_cookie(BACK_COOKIE, path="/oauth")
    return response


@router.post("/oauth/authorize")
async def decide(request: Request, asked: str = Form(default=""), answer: str = Form(default=""),
                 health: str | None = Form(default=None), csrf_token: str = Form(default=""),
                 user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """« J'accepte » or « Pas maintenant »: back to the assistant, with a one-time code or its refusal."""
    check_csrf(request, csrf_token)
    try:
        q = _signer().loads(asked, max_age=CONSENT_AGE_S)
        name = mcp_grants.client_name(q["client_id"], q["redirect_uri"])
    except (BadData, KeyError, TypeError):
        name = None
    if name is None:
        return _page(request, 400, user=user, dead=True)
    if answer != "oui":
        return RedirectResponse(_back(q["redirect_uri"], q["state"], error="access_denied"), status_code=302,
                                headers=NO_STORE)
    code = await mcp_grants.approve(
        db, user.id, client_id=q["client_id"], name=name, redirect_uri=q["redirect_uri"], challenge=q["code_challenge"],
        health=health == "1" and health_consent.given(user))
    await db.commit()  # before the redirect: the assistant exchanges the code at once
    logger.info("User %d linked an assistant (%s)", user.id, "loopback" if mcp_grants.is_loopback(q["redirect_uri"])
                else "hosted")
    return RedirectResponse(_back(q["redirect_uri"], q["state"], code=code), status_code=302, headers=NO_STORE)


@router.post("/oauth/token")
async def token(request: Request, grant_type: str = Form(default=""), code: str = Form(default=""),
                code_verifier: str = Form(default=""), client_id: str = Form(default=""),
                redirect_uri: str = Form(default=""), refresh_token: str = Form(default=""),
                resource: str = Form(default=""), db: AsyncSession = Depends(get_db)):
    if await _flooded(request):
        return _oauth_error("temporarily_unavailable", status=429)
    if resource and not mcp_grants.is_ours(resource):
        return _oauth_error("invalid_target")
    try:
        if grant_type == "authorization_code":
            tokens = await mcp_grants.exchange(db, code=code, verifier=code_verifier, client_id=client_id,
                                               redirect_uri=redirect_uri)
        elif grant_type == "refresh_token":
            tokens = await mcp_grants.refresh(db, token=refresh_token, client_id=client_id)
        else:
            return _oauth_error("unsupported_grant_type")
    except mcp_grants.OAuthError as e:
        return _oauth_error(e.code, e.detail)
    return JSONResponse(tokens, headers=NO_STORE)


# ── MCP ─────────────────────────────────────────────────────────────────────

def _answer(rid: Any, result: dict, modern: bool) -> JSONResponse:
    if modern:
        result = {"resultType": "complete", **result, "_meta": {SERVER_KEY: SERVER}}
    return JSONResponse({"jsonrpc": "2.0", "id": rid, "result": result}, headers=NO_STORE)


def _error(rid: Any, code: int, message: str, status: int = 200, data: dict | None = None,
           headers: dict | None = None) -> JSONResponse:
    error = {"code": code, "message": message, **({"data": data} if data else {})}
    return JSONResponse({"jsonrpc": "2.0", "id": rid, "error": error}, status_code=status,
                        headers={**NO_STORE, **(headers or {})})


def _unauthorized(request: Request, invalid: bool) -> JSONResponse:
    path = "/mcp/2" if request.url.path.rstrip("/") == "/mcp/2" else "/mcp"
    pointer = f'Bearer resource_metadata="{issuer()}/.well-known/oauth-protected-resource{path}", scope="plan"'
    return _error(None, -32000, "Sign in to PaceForge.", 401,
                  headers={"WWW-Authenticate": pointer + (', error="invalid_token"' if invalid else "")})


@router.api_route("/mcp", methods=["GET", "DELETE"])
@router.api_route("/mcp/2", methods=["GET", "DELETE"])
async def no_stream():
    """No stream to open, no session to close."""
    return Response(status_code=405, headers={"Allow": "POST", **NO_STORE})


@router.post("/mcp")
@router.post("/mcp/2")
async def mcp(request: Request, db: AsyncSession = Depends(get_db)):
    origin = request.headers.get("origin")
    if origin is not None and origin not in (*ORIGINS, issuer()):
        return _error(None, -32000, "Origin refused.", 403)
    scheme, _, raw = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not raw:
        return _unauthorized(request, False)
    grant = await mcp_grants.by_access(db, raw.strip())
    user = await db.get(User, grant.user_id) if grant is not None else None
    if grant is None or user is None or (user.email and not user.email_verified):
        if await _flooded(request):
            return _error(None, -32000, "Too many requests.", 429, headers={"Retry-After": "600"})
        return _unauthorized(request, True)
    for limit in (minute_limit, day_limit):
        if (retry := await limit.over(user.id)) is not None:
            return _error(None, -32000, "Too many requests.", 429, headers={"Retry-After": str(retry)})
    try:
        message = json.loads(await request.body())
    except (ValueError, RecursionError):
        return _error(None, -32700, "Invalid JSON.", 400)
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _error(None, -32600, "One JSON-RPC request is expected.", 400)
    if "id" not in message:  # a notification: nothing to do with any of them
        return Response(status_code=202)
    rid, method = message["id"], message["method"]
    params = message["params"] if message.get("params") is not None else {}
    if isinstance(rid, bool) or not isinstance(rid, (str, int)):
        return _error(None, -32600, "Invalid id.", 400)
    if not isinstance(params, dict):
        return _error(rid, -32602, "params: an object is expected.", 400)
    await mcp_grants.seen(db, grant)

    meta = params.get("_meta")
    asked = meta.get(VERSION_KEY) if isinstance(meta, dict) else None
    header = request.headers.get("mcp-protocol-version")
    modern = asked is not None
    if modern and (header != asked or request.headers.get("mcp-method", method) != method):
        return _error(rid, -32020, "The headers do not match the request.", 400)
    if (modern and asked != MODERN) or (not modern and method != "initialize" and header is not None
                                        and header not in LEGACY):
        return _error(rid, -32022, "Unsupported protocol version", 400,
                      {"supported": [MODERN, *LEGACY], "requested": str(asked or header)[:40]})

    if method == "initialize" and not modern:
        wanted = params.get("protocolVersion")
        return _answer(rid, {"protocolVersion": wanted if wanted in LEGACY else LEGACY[0],
                             "capabilities": {"tools": {}}, "serverInfo": SERVER,
                             "instructions": mcp_tools.INSTRUCTIONS}, False)
    if method == "server/discover" and modern:
        return _answer(rid, {"supportedVersions": [MODERN, *LEGACY], "capabilities": {"tools": {}},
                             "instructions": mcp_tools.INSTRUCTIONS, "ttlMs": LISTING_TTL_MS, "cacheScope": "public"},
                       True)
    if method == "ping" and not modern:
        return _answer(rid, {}, False)
    if method == "tools/list":
        cache = {"ttlMs": LISTING_TTL_MS, "cacheScope": "public"} if modern else {}
        return _answer(rid, {"tools": mcp_tools.listing(), **cache}, modern)
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments")
        args = {} if args is None else args
        if not isinstance(name, str) or name not in mcp_tools.TOOLS or not isinstance(args, dict):
            return _error(rid, -32602, "Unknown tool, or arguments that are not an object.", 400 if modern else 200)
        try:
            return _answer(rid, await mcp_tools.call(db, mcp_tools.Caller(user, grant), name, args), modern)
        except Exception:
            await db.rollback()
            logger.exception("MCP: %s failed", name)
            return _error(rid, -32603, "PaceForge could not answer. Try again in a moment.", 500 if modern else 200)
    return _error(rid, -32601, "Method not found", 404 if modern else 200)
