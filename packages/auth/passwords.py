"""Argon2 password hashing isolated from authentication orchestration."""

from pwdlib import PasswordHash

_PASSWORD_HASH = PasswordHash.recommended()


def hash_password(password: str) -> str:
    """Return a salted Argon2 hash for a validated plaintext password."""

    return _PASSWORD_HASH.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password while treating malformed stored hashes as invalid."""

    try:
        return _PASSWORD_HASH.verify(password, password_hash)
    except (TypeError, ValueError):
        return False
