"""The assistants linked to an account (docs/mcp.md): the OAuth 2.1 side of PaceForge's MCP server, without its routes
(app/routers/mcp).

- A client (Claude) registers itself (RFC 7591); nothing is stored: its client_id is what it said, signed. Only Claude's
  own callbacks and this computer's (Claude Code) are accepted: a code never leaves for another site.
- The athlete's yes makes a grant and a one-time code (CODE_TTL), exchanged with PKCE for an access token (ACCESS_TTL)
  and a refresh token, replaced at each refresh. The refresh token just replaced is accepted for RETRY_GRACE (an answer
  lost on the way); later, or a code used twice, the grant is deleted: someone holds a copy.
- The tokens are stored hashed. A password reset deletes the grants; withdrawing the health consent takes the health
  data off them.
"""
import base64
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from itsdangerous import BadData, URLSafeSerializer
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import features
from app.config import settings
from app.models.mcp import McpGrant

HOSTED = ("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback")
LOOPBACK = ("localhost", "127.0.0.1")
CODE_TTL = timedelta(minutes=5)
ACCESS_TTL = timedelta(hours=1)
REFRESH_TTL = timedelta(days=60)  # without a refresh: the assistant asks the athlete again
RETRY_GRACE = timedelta(minutes=2)
SEEN_EVERY = timedelta(minutes=5)
MAX_GRANTS = 10  # per account: past it, the one used least recently goes
NAME_MAX, URI_MAX, URIS_MAX = 60, 300, 5
CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")
VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")


class OAuthError(ValueError):
    """`code`: RFC 6749's error name."""

    def __init__(self, code: str, detail: str = ""):
        self.code, self.detail = code, detail
        super().__init__(detail or code)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def issuer() -> str:
    return settings.BASE_URL.rstrip("/")


def mcp_url() -> str:
    """The address the athlete gives Claude."""
    return f"{issuer()}/mcp"


def new_url() -> str:
    """The same server under a second address: Claude keeps the tools it read once for an address, for a day and more,
    even after a reconnection (anthropics/claude-ai-mcp#137, #1182); it has read nothing yet under this one."""
    return f"{issuer()}/mcp/2"


def is_ours(resource: str) -> bool:
    """An address of this server, as a client names what it wants a token for (RFC 8707)."""
    return resource.rstrip("/") in (mcp_url(), new_url(), issuer())


# ── the clients ─────────────────────────────────────────────────────────────

def is_loopback(uri: str) -> bool:
    """http://localhost:<any port>/… or 127.0.0.1's: a program on the athlete's own computer."""
    try:
        parts = urlsplit(uri)
        parts.port  # noqa: B018  (raises on a port that is not one)
    except ValueError:
        return False
    return parts.scheme == "http" and parts.hostname in LOOPBACK and parts.username is None \
        and not parts.fragment and uri.isprintable() and not re.search(r"[\s;,'\"\\]", uri)


def allowed_uri(uri) -> bool:
    return isinstance(uri, str) and len(uri) <= URI_MAX and (uri in HOSTED or is_loopback(uri))


def _signer() -> URLSafeSerializer:
    return URLSafeSerializer(settings.SECRET_KEY, salt="mcp-client")


def register(name, uris) -> tuple[str, str]:
    """(client_id, name) of a client that registers itself."""
    if not isinstance(uris, list) or not 1 <= len(uris) <= URIS_MAX or not all(allowed_uri(u) for u in uris):
        raise OAuthError("invalid_redirect_uri", "Only Claude's callbacks and loopback addresses are accepted.")
    clean = " ".join("".join(c for c in name if c.isprintable()).split())[:NAME_MAX] if isinstance(name, str) else ""
    clean = clean or "Assistant"
    return _signer().dumps({"n": clean, "r": uris}), clean


def _same_uri(registered: str, asked: str) -> bool:
    """Equal; for a loopback address, whatever the port (RFC 8252 §7.3)."""
    if registered == asked:
        return True
    if not (is_loopback(registered) and is_loopback(asked)):
        return False
    a, b = urlsplit(registered), urlsplit(asked)
    return (a.hostname, a.path, a.query) == (b.hostname, b.path, b.query)


def client_name(client_id: str, redirect_uri: str) -> str | None:
    """The name of the client this id was given to, when it may be sent to `redirect_uri`; None otherwise."""
    try:
        data = _signer().loads(client_id)
        name, uris = str(data["n"]), list(data["r"])
    except (BadData, KeyError, TypeError):
        return None
    if not allowed_uri(redirect_uri) or not any(_same_uri(u, redirect_uri) for u in uris):
        return None
    return "Claude" if redirect_uri in HOSTED else name  # a hosted callback is Claude's, whatever it calls itself


# ── the grants ──────────────────────────────────────────────────────────────

async def approve(db: AsyncSession, user_id: int, *, client_id: str, name: str, redirect_uri: str, challenge: str,
                  health: bool) -> str:
    """The athlete's yes: a grant waiting for its code, and the code. Not committed."""
    code = secrets.token_urlsafe(32)
    db.add(McpGrant(user_id=user_id, client_name=name[:NAME_MAX], client_hash=digest(client_id),
                    scopes=("plan all manage polar health" if health else "plan all manage")
                    + (" full" if features.mcp_all_sources() else ""),
                    redirect_uri=redirect_uri, code_hash=digest(code),
                    code_challenge=challenge, code_expires_at=_now() + CODE_TTL))
    await db.flush()
    return code


def _issue(grant: McpGrant) -> dict:
    access, refresh = "pfm_" + secrets.token_urlsafe(32), "pfr_" + secrets.token_urlsafe(32)
    now = _now()
    grant.previous_hash, grant.refresh_hash, grant.refreshed_at = grant.refresh_hash, digest(refresh), now
    grant.access_hash, grant.access_expires_at = digest(access), now + ACCESS_TTL
    return {"access_token": access, "token_type": "Bearer", "expires_in": int(ACCESS_TTL.total_seconds()),
            "refresh_token": refresh, "scope": grant.scopes}


async def _burn(db: AsyncSession, grant: McpGrant, detail: str) -> OAuthError:
    await db.delete(grant)
    await db.commit()
    return OAuthError("invalid_grant", detail)


async def exchange(db: AsyncSession, *, code: str, verifier: str, client_id: str, redirect_uri: str) -> dict:
    """The one-time code for the first tokens. Commits."""
    grant = await db.scalar(select(McpGrant).where(McpGrant.code_hash == digest(code)).with_for_update())
    if grant is None:
        raise OAuthError("invalid_grant", "Unknown code.")
    if grant.access_hash is not None:
        raise await _burn(db, grant, "Code already used.")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    if _aware(grant.code_expires_at) < _now() or grant.client_hash != digest(client_id) \
            or grant.redirect_uri != redirect_uri or not VERIFIER.fullmatch(verifier) \
            or not secrets.compare_digest(challenge, grant.code_challenge):
        raise await _burn(db, grant, "Code expired or not this client's.")
    tokens = _issue(grant)
    await db.flush()
    extra = [g.id for g in (await active(db, grant.user_id))[MAX_GRANTS:] if g.id != grant.id]
    if extra:
        await db.execute(delete(McpGrant).where(McpGrant.id.in_(extra)))
    await db.commit()
    return tokens


async def refresh(db: AsyncSession, *, token: str, client_id: str) -> dict:
    """New tokens for a refresh token, which is replaced. Commits."""
    hashed = digest(token)
    grant = await db.scalar(select(McpGrant).where(
        or_(McpGrant.refresh_hash == hashed, McpGrant.previous_hash == hashed)).with_for_update())
    if grant is None or grant.refreshed_at is None or grant.client_hash != digest(client_id):
        raise OAuthError("invalid_grant", "Unknown refresh token.")
    age = _now() - _aware(grant.refreshed_at)
    if age > REFRESH_TTL:
        raise await _burn(db, grant, "Refresh token expired.")
    if grant.refresh_hash != hashed:
        if age > RETRY_GRACE:
            raise await _burn(db, grant, "Refresh token already used.")
        grant.refresh_hash = hashed  # the answer that carried the new one was lost: this one stays the previous
    tokens = _issue(grant)
    await db.commit()
    return tokens


async def by_access(db: AsyncSession, token: str) -> McpGrant | None:
    if not re.fullmatch(r"pfm_[A-Za-z0-9_-]{43}", token):
        return None
    grant = await db.scalar(select(McpGrant).where(McpGrant.access_hash == digest(token)))
    if grant is None or grant.access_expires_at is None or _aware(grant.access_expires_at) <= _now():
        return None
    return grant


async def seen(db: AsyncSession, grant: McpGrant) -> None:
    if grant.last_used_at is None or _now() - _aware(grant.last_used_at) >= SEEN_EVERY:
        grant.last_used_at = _now()
        await db.commit()


async def active(db: AsyncSession, user_id: int) -> list[McpGrant]:
    """The assistants linked, the last used first."""
    rows = list((await db.scalars(select(McpGrant).where(
        McpGrant.user_id == user_id, McpGrant.access_hash.is_not(None)))).all())
    return sorted(rows, key=lambda g: (_aware(g.last_used_at or g.refreshed_at or g.created_at), g.id), reverse=True)


async def disconnect(db: AsyncSession, user_id: int, grant_id: int | None = None) -> bool:
    """One assistant, or all of them (a password reset): refused from its next call."""
    query = delete(McpGrant).where(McpGrant.user_id == user_id)
    if grant_id is not None:
        query = query.where(McpGrant.id == grant_id)
    result = await db.execute(query.execution_options(synchronize_session=False))
    return bool(getattr(result, "rowcount", 0))


async def allow(db: AsyncSession, user_id: int, grant_id: int) -> bool:
    """« Autoriser » in Réglages, on a link made before its page named the races and the plan's settings
    (McpGrant.manage): the athlete's own yes, given on their account."""
    grant = await db.scalar(select(McpGrant).where(McpGrant.id == grant_id, McpGrant.user_id == user_id))
    if grant is None:
        return False
    if not grant.manage:
        grant.scopes = f"{grant.scopes} manage"
    if grant.wide and not grant.full and features.mcp_all_sources():
        grant.scopes = f"{grant.scopes} full"  # every source: what the line above the button says
    return True


async def drop_health(db: AsyncSession, user_id: int) -> None:
    """The consent to health data withdrawn: no assistant reads them, even after a new consent."""
    await db.execute(update(McpGrant).where(McpGrant.user_id == user_id).values(
        scopes=func.replace(McpGrant.scopes, " health", ""))
                     .execution_options(synchronize_session=False))


async def purge(db: AsyncSession) -> None:
    """The codes never used and the links not refreshed for REFRESH_TTL (hourly upkeep)."""
    now = _now()
    await db.execute(delete(McpGrant).where(or_(
        McpGrant.access_hash.is_(None) & (McpGrant.code_expires_at < now),
        McpGrant.refreshed_at < now - REFRESH_TTL)).execution_options(synchronize_session=False))
