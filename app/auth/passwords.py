"""Bounded Argon2id policy for sign-in and new passwords."""

from threading import BoundedSemaphore

from argon2 import PasswordHasher, Type, extract_parameters
from argon2.exceptions import InvalidHashError, VerificationError

MAX_PASSWORD_LENGTH = 256
_MAX_PASSWORD_BYTES = 1024
_HASHER = PasswordHasher(memory_cost=65536, time_cost=3, parallelism=1, type=Type.ID)
# Bound memory use even when several workers in the sync request pool verify at once.
_ARGON2_SLOTS = BoundedSemaphore(2)
# Padding for unknown users or unsupported hashes. Its random input is not retained.
_DUMMY_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=1$+okJSL4qL56U1SbGZ6I3hg$"
    "NyENN78c6EzduvDcyW7J3IfN71I0XhVQmQUTXBYq02A"
)


def _password_bytes(password: str, minimum_length: int) -> bytes:
    if not minimum_length <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError("Invalid password length")
    try:
        raw = password.encode("utf-8")
    except UnicodeError:
        raise ValueError("Invalid password encoding") from None
    if len(raw) > _MAX_PASSWORD_BYTES:
        raise ValueError("Invalid password length")
    return raw


def validate_new_password(password: str) -> str:
    _password_bytes(password, minimum_length=12)
    return password


def hash_password(password: str) -> str:
    raw = _password_bytes(password, minimum_length=12)
    with _ARGON2_SLOTS:
        return _HASHER.hash(raw)


def _supported_hash(encoded: str | None) -> bool:
    if not encoded or len(encoded) > 256:
        return False
    try:
        params = extract_parameters(encoded)
    except (InvalidHashError, ValueError):
        return False
    # Match the Argon2id resource limits accepted by scripts.auth_seed.
    return (
        params.type is Type.ID and params.version == 19
        and 19456 <= params.memory_cost <= 262144 and 2 <= params.time_cost <= 10
        and 1 <= params.parallelism <= 8 and 16 <= params.salt_len <= 32
        and params.hash_len == 32
    )


def verify_password(encoded: str | None, password: str) -> bool:
    try:
        raw = _password_bytes(password, minimum_length=1)
    except ValueError:
        return False
    usable = _supported_hash(encoded)
    with _ARGON2_SLOTS:
        try:
            matched = _HASHER.verify(encoded if usable else _DUMMY_HASH, raw)
        except (InvalidHashError, VerificationError):
            return False
    return usable and matched
