"""Passkeys (WebAuthn): made in Réglages, used on the sign-in page. The checks are py_webauthn's; here, what surrounds
them: a challenge used once, the site they are bound to, the account they open.

The challenge travels signed (`state`), not in the session: the sign-in page asks for one as soon as it opens (the
keyboard then offers the passkey), and two answers at once would each write a session cookie of their own."""
import hashlib
import json
import logging
import secrets
from datetime import UTC, datetime
from urllib.parse import urlsplit

from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app.config import settings
from app.models.passkey import Passkey
from app.models.user import User
from app.services.auth import counter

logger = logging.getLogger(__name__)

STATE_TTL_S = 30 * 60  # the sign-in page may stay open a while before the passkey offered by the keyboard is taken
MAX_PER_ACCOUNT = 20
# where a passkey is kept, as its maker says (public list of the FIDO « passkey authenticator AAGUIDs »)
KEEPERS = {
    "fbfc3007-154e-4ecc-8c0b-6e020557d7bd": "Trousseau iCloud",
    "dd4ec289-e01d-41c9-bb89-70fa845d4bf2": "Trousseau iCloud",
    "ea9b8d66-4d01-1d21-3ce4-b6b48cb575d4": "Gestionnaire Google",
    "08987058-cadc-4b81-b6e1-30de50dcbe96": "Windows Hello",
    "9ddd1817-af5a-4672-a2b9-3e3dd95000a9": "Windows Hello",
    "6028b017-b1d4-4c02-b4b3-afcdafc96bb2": "Windows Hello",
    "adce0002-35bc-c60a-648b-0b25f1f05503": "Chrome sur Mac",
    "bada5566-a7aa-401f-bd96-45619a55120d": "1Password",
    "d548826e-79b4-db40-a3d8-11116f7e8349": "Bitwarden",
    "531126d6-e717-415c-9320-3d9aa6981239": "Dashlane",
    "53414d53-554e-4700-0000-000000000000": "Samsung Pass",
}


class Refused(Exception):
    """The passkey cannot be taken: `unknown` when no account here holds it."""

    def __init__(self, unknown: bool = False):
        super().__init__("unknown" if unknown else "refused")
        self.unknown = unknown


def origin() -> str:
    parts = urlsplit(settings.BASE_URL)
    return f"{parts.scheme}://{parts.netloc}"


def site() -> str:
    """The domain the passkeys belong to: they work on it and nowhere else, which is what stops a copied page."""
    return urlsplit(settings.BASE_URL).hostname or "localhost"


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.SECRET_KEY, salt="passkey-challenge")


def _begin(kind: str, uid: int = 0) -> tuple[bytes, str]:
    challenge = secrets.token_bytes(32)
    return challenge, _signer().dumps({"c": bytes_to_base64url(challenge), "k": kind, "u": uid})


async def _spend(state: str, kind: str, uid: int = 0) -> bytes:
    """The challenge of `state`, once."""
    try:
        data = _signer().loads(state, max_age=STATE_TTL_S)
    except BadData as e:
        raise Refused from e
    if data.get("k") != kind or data.get("u") != uid:
        raise Refused
    used = hashlib.sha256(data["c"].encode()).hexdigest()
    if (await counter().incr([f"passkey:{used}"], STATE_TTL_S))[0] != 1:
        raise Refused
    return base64url_to_bytes(data["c"])


async def of(db: AsyncSession, user_id: int) -> list[Passkey]:
    return list((await db.scalars(select(Passkey).where(Passkey.user_id == user_id).order_by(Passkey.id))).all())


def device(agent: str | None) -> str:
    agent = agent or ""
    for word, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Macintosh", "Mac"),
                       ("Windows", "Windows"), ("Linux", "Linux")):
        if word in agent:
            return name
    return "Appareil"


async def creation(db: AsyncSession, user: User) -> dict:
    challenge, state = _begin("add", user.id)
    options = generate_registration_options(
        rp_id=site(), rp_name="PaceForge", challenge=challenge,
        # the account as the device knows it: an id that says nothing, always the same (a second passkey made on the
        # same device replaces the first)
        user_id=hashlib.sha256(f"paceforge-account:{user.id}".encode()).digest(),
        user_name=user.email or user.firstname or "PaceForge", user_display_name=user.firstname or user.email or "",
        # found without typing an address, and always behind the face, the finger or the code
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(p.credential_id))
                             for p in await of(db, user.id)])
    return {"state": state, "options": json.loads(options_to_json(options))}


async def add(db: AsyncSession, user: User, state: str, credential: dict, agent: str | None) -> Passkey:
    challenge = await _spend(state, "add", user.id)
    if len(await of(db, user.id)) >= MAX_PER_ACCOUNT:
        raise Refused
    try:
        made = verify_registration_response(credential=credential, expected_challenge=challenge, expected_rp_id=site(),
                                            expected_origin=origin(), require_user_verification=True)
    except (WebAuthnException, ValueError, KeyError, TypeError) as e:
        logger.info("Passkey refused for user %d: %s", user.id, type(e).__name__)
        raise Refused from e
    key = bytes_to_base64url(made.credential_id)
    if await db.scalar(select(Passkey.id).where(Passkey.credential_id == key)):
        raise Refused
    passkey = Passkey(user_id=user.id, credential_id=key, public_key=made.credential_public_key,
                      sign_count=made.sign_count, name=KEEPERS.get(str(made.aaguid), device(agent)))
    db.add(passkey)
    await db.flush()
    return passkey


def request() -> dict:
    """Any passkey of this site: the device shows the ones it holds, no address typed."""
    challenge, state = _begin("get")
    options = generate_authentication_options(rp_id=site(), challenge=challenge,
                                              user_verification=UserVerificationRequirement.REQUIRED)
    return {"state": state, "options": json.loads(options_to_json(options))}


async def user_of(db: AsyncSession, state: str, credential: dict) -> User:
    """The account whose passkey answered."""
    challenge = await _spend(state, "get")
    passkey = await db.scalar(select(Passkey).where(Passkey.credential_id == str(credential.get("id"))))
    if passkey is None:
        raise Refused(unknown=True)
    try:
        seen = verify_authentication_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=site(), expected_origin=origin(),
            credential_public_key=passkey.public_key, credential_current_sign_count=passkey.sign_count,
            require_user_verification=True)
    except (WebAuthnException, ValueError, KeyError, TypeError) as e:
        logger.warning("Passkey sign-in refused for user %d: %s", passkey.user_id, type(e).__name__)
        raise Refused from e
    passkey.sign_count, passkey.last_used_at = seen.new_sign_count, datetime.now(UTC)
    user = await db.get(User, passkey.user_id)
    if user is None:
        raise Refused(unknown=True)
    return user
