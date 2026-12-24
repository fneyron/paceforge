"""The photo or the PDF an athlete sends in « Discuter de mon plan » (owner, 24 Dec 2026: « il faut povuoir upload les
séances de son club aussi »): checked here, kept one hour, sealed, in Redis, then gone. Never in the database, never in a
backup, never read by anything but the answer it was sent for and the next ones of that hour (« quel groupe ? »).

A photo is a JPEG (the page makes one from any picture it can open, smaller: static/js/plan-chat.js) without its
metadata: where it was taken does not go. Nothing here opens a file: what it says is read by the model alone.
"""
from __future__ import annotations

import base64
import logging

from app.config import settings
from app.crypto import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)

PHOTO, PDF = "photo", "pdf"
WORDS = {PHOTO: "Photo", PDF: "PDF"}
MAX_BYTES = 4 * 2**20  # choix pratique: a photo made by the page weighs under 1 MB, a club's PDF as a rule too
KEPT_S = 3600  # choix pratique
MAX_TOKENS = 60_000  # choix pratique: the request with a PDF, counted before it is sent (some twenty pages)


class Unreadable(ValueError):
    """The file is refused: says why, to the athlete."""


def without_metadata(jpeg: bytes) -> bytes:
    """The JPEG without its application segments (EXIF: the place, the phone, a thumbnail) nor its comments."""
    out, i = bytearray(b"\xff\xd8"), 2
    while i + 4 <= len(jpeg):
        if jpeg[i] != 0xFF:
            break
        marker = jpeg[i + 1]
        if marker == 0xFF:  # padding
            i += 1
            continue
        if marker == 0xDA:  # the picture itself, to the end
            return bytes(out + jpeg[i:])
        size = int.from_bytes(jpeg[i + 2:i + 4], "big")
        if size < 2:
            break
        # APP0 (JFIF) and APP14 (Adobe: how its colours read) say nothing of the athlete
        if not (0xE1 <= marker <= 0xEF and marker != 0xEE) and marker != 0xFE:
            out += jpeg[i:i + 2 + size]
        i += 2 + size
    raise Unreadable("Cette photo ne s’ouvre pas. Envoie une capture d’écran.")


def clean(data: bytes) -> tuple[str, bytes]:
    """(kind, bytes) of what was sent, read from its first bytes, never from its name."""
    if len(data) > MAX_BYTES:
        raise Unreadable(f"Ce fichier est trop lourd : {MAX_BYTES // 2**20} Mo au plus.")
    if data.startswith(b"\xff\xd8"):
        return PHOTO, without_metadata(data)
    if data.startswith(b"%PDF-"):
        return PDF, data
    raise Unreadable("Envoie une photo, une capture d’écran ou un PDF.")


def _redis():
    import redis.asyncio as aioredis

    # a client per call: the worker's tasks each run on their own event loop
    return aioredis.Redis.from_url(settings.REDIS_URL, socket_timeout=2, socket_connect_timeout=1)


def _name(message_id: int) -> str:
    return f"pf:chat-file:{message_id}"


async def keep(message_id: int, kind: str, data: bytes) -> None:
    sealed = encrypt_secret(f"{kind}:{base64.b64encode(data).decode()}")
    try:
        async with _redis() as r:
            await r.set(_name(message_id), sealed, ex=KEPT_S)
    except Exception as e:
        logger.exception("Plan chat: the file of message %d could not be kept", message_id)
        raise Unreadable("Le fichier n’est pas parti. Réessaie dans un instant.") from e


async def read(message_id: int) -> dict | None:
    """The content block of the Messages API, or None: past its hour, or Redis silent."""
    try:
        async with _redis() as r:
            sealed = await r.get(_name(message_id))
        if sealed is None:
            return None
        kind, _, data = decrypt_secret(sealed).partition(":")
    except Exception:
        logger.exception("Plan chat: the file of message %d could not be read", message_id)
        return None
    if kind == PDF:
        return {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": data}}
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


async def forget(message_ids: list[int]) -> None:
    if not message_ids:
        return
    try:
        async with _redis() as r:
            await r.delete(*map(_name, message_ids))
    except Exception:
        logger.warning("Plan chat: files not erased at once, gone within the hour")
