"""An assistant (Claude) linked to an athlete's account through PaceForge's MCP server (docs/mcp.md): one row per
connection, made when the athlete says yes on the consent page, deleted when they disconnect it.

The row holds the state of its OAuth link, hashes only (SHA-256): the one-time code (`code_*`, five minutes), then the
access token (an hour) and the refresh token, a new one at every refresh; the one just replaced stays known, so that its
reuse is seen. ``scopes``: « plan » (the plan read and written, the activities read), « plan health » once the athlete
also ticked the health data.
"""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class McpGrant(Base):
    __tablename__ = "mcp_grants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    client_name: Mapped[str] = mapped_column(String(60))
    client_hash: Mapped[str] = mapped_column(String(64))  # the client_id's, checked at every token request
    scopes: Mapped[str] = mapped_column(String(40), default="plan", server_default="plan")
    redirect_uri: Mapped[str] = mapped_column(String(300))
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    code_challenge: Mapped[str] = mapped_column(String(64))
    code_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    access_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)  # None: code not used yet
    access_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    refresh_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    previous_hash: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # written at most every few minutes (mcp_grants.SEEN_EVERY), never on each call
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def wide(self) -> bool:
        """Every source whose terms let an assistant read it (mcp_tools); a link made before 23 Dec 2026, whose page
        only spoke of COROS and left Garmin out, keeps to that."""
        return "all" in (self.scopes or "").split()

    @property
    def polar_health(self) -> bool:
        """Polar's nights too: its agreement (§3.1.1) wants the athlete's explicit permission, and a link made before
        they were read never named them."""
        return "polar" in (self.scopes or "").split()

    @property
    def manage(self) -> bool:
        """The races, the plan's settings and whole weeks written again (services/mcp_actions): a link made before
        25 Dec 2026 only spoke of changing sessions; one tap in Réglages opens the rest."""
        return "manage" in (self.scopes or "").split()

    @property
    def full(self) -> bool:
        """Every source, Strava, Garmin, Wahoo and Oura too (mcp_tools._all): only a link whose page said so
        (26 Dec 2026), or the athlete's « Autoriser » in Réglages since."""
        return "full" in (self.scopes or "").split()

    @property
    def health(self) -> bool:
        return "health" in (self.scopes or "").split()
