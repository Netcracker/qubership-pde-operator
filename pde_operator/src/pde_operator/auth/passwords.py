"""Argon2id password hashing for the local admin account."""
from __future__ import annotations

import secrets
from functools import cache

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError

DEFAULT_HASHER = PasswordHasher()


def hash_password(password: str, hasher: PasswordHasher = DEFAULT_HASHER) -> str:
    """Return an argon2id hash of password; a fresh salt makes every call produce a different hash."""
    return hasher.hash(password)


def verify_password(password: str, password_hash: str, hasher: PasswordHasher = DEFAULT_HASHER) -> bool:
    """Return whether password matches password_hash. Any argon2 failure counts as a mismatch."""
    try:
        return hasher.verify(password_hash, password)
    except (Argon2Error, InvalidHashError):
        return False


def random_password() -> str:
    """Return a random password for an ephemeral admin credential."""
    return secrets.token_urlsafe(18)


@cache
def build_dummy_hash(hasher: PasswordHasher = DEFAULT_HASHER) -> str:
    """Return a hash of a random password, verified against for unknown usernames so both login paths do argon2 work."""
    return hasher.hash(secrets.token_urlsafe(16))
