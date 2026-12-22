import asyncio
import hashlib
import hmac
import secrets
import time
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from .config import get_settings

_hasher = PasswordHasher()  # Argon2id
# Checked when an email is unknown, so that sign-in takes the same time either way.
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))

# No 0/O, 1/I/L or U, so that a pairing code is easy to read and type.
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


async def verify_password(password: str, password_hash: str | None) -> bool:
    def check() -> bool:
        try:
            return _hasher.verify(password_hash or _DUMMY_HASH, password)
        except (VerificationError, InvalidHashError):
            return False

    return await asyncio.to_thread(check) and password_hash is not None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def new_pairing_code() -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))


def token_hash(token: str) -> str:
    """Tokens are long and random, so a plain fast hash is enough to store them safely."""
    return hashlib.sha256(token.encode()).hexdigest()


def _sign(payload: str) -> str:
    key = get_settings().secret_key.get_secret_value().encode()
    return hmac.new(key, f"agent-access:{payload}".encode(), hashlib.sha256).hexdigest()


def make_agent_token(agent_id: uuid.UUID, lifetime_seconds: int) -> str:
    payload = f"{agent_id.hex}.{int(time.time()) + lifetime_seconds}"
    return f"{payload}.{_sign(payload)}"


def read_agent_token(token: str) -> uuid.UUID | None:
    payload, _, signature = token.rpartition(".")
    if not hmac.compare_digest(_sign(payload).encode(), signature.encode()):
        return None
    agent_id, _, expires = payload.partition(".")
    return uuid.UUID(agent_id) if int(expires) > time.time() else None
