import logging
import re
from collections.abc import Callable

import pytest
from argon2 import PasswordHasher

from pde_operator.auth import passwords
from pde_operator.auth.state import AuthState
from pde_operator.config import Settings
from pde_operator.utils.auth_utils import AuthUtils


def test_hash_and_verify_roundtrip(cheap_hasher: PasswordHasher) -> None:
    first = passwords.hash_password("pw", cheap_hasher)
    second = passwords.hash_password("pw", cheap_hasher)
    assert passwords.verify_password("pw", first)
    assert not passwords.verify_password("other", first)
    assert first != second


def test_verify_malformed_hash_returns_false() -> None:
    assert passwords.verify_password("pw", "not-a-hash") is False


def test_plaintext_password_is_hashed_at_startup(
    auth_settings: Callable[..., Settings], cheap_hasher: PasswordHasher
) -> None:
    state = AuthState.build(auth_settings(), cheap_hasher)
    assert state.password_hash != "test-admin-pass"
    assert passwords.verify_password("test-admin-pass", state.password_hash)


def test_generated_password_is_logged_once(
    caplog: pytest.LogCaptureFixture, auth_settings: Callable[..., Settings], cheap_hasher: PasswordHasher
) -> None:
    caplog.set_level(logging.WARNING)
    settings = auth_settings(auth_local_admin_password="")
    AuthUtils.ensure_auth_secrets(settings)
    state = AuthState.build(settings, cheap_hasher)
    messages = [
        r.getMessage()
        for r in caplog.records
        if "PDE_OPERATOR_AUTH_LOCAL_ADMIN_PASSWORD" in r.getMessage() and "ephemeral" in r.getMessage()
    ]
    assert len(messages) == 1
    match = re.search(r"ephemeral value: (\S+)$", messages[0])
    assert match is not None
    assert passwords.verify_password(match.group(1), state.password_hash)


def test_build_requires_session_signing_key(
    auth_settings: Callable[..., Settings], cheap_hasher: PasswordHasher
) -> None:
    with pytest.raises(RuntimeError):
        AuthState.build(auth_settings(session_signing_key=""), cheap_hasher)


def test_build_requires_admin_password(
    auth_settings: Callable[..., Settings], cheap_hasher: PasswordHasher
) -> None:
    with pytest.raises(RuntimeError):
        AuthState.build(auth_settings(auth_local_admin_password=""), cheap_hasher)


def test_disabled_local_admin_builds_without_password(
    auth_settings: Callable[..., Settings], cheap_hasher: PasswordHasher
) -> None:
    settings = auth_settings(auth_local_admin_enabled=False, auth_local_admin_password="")
    AuthUtils.ensure_auth_secrets(settings)
    assert settings.auth_local_admin_password == ""
    state = AuthState.build(settings, cheap_hasher)
    assert not passwords.verify_password("", state.password_hash)


def test_disabled_local_admin_ignores_configured_password(
    auth_settings: Callable[..., Settings], cheap_hasher: PasswordHasher
) -> None:
    state = AuthState.build(auth_settings(auth_local_admin_enabled=False), cheap_hasher)
    assert not passwords.verify_password("test-admin-pass", state.password_hash)


def test_fingerprint_is_stable_across_replicas_and_changes_on_rotation(
    auth_settings: Callable[..., Settings], cheap_hasher: PasswordHasher
) -> None:
    first = AuthState.build(auth_settings(), cheap_hasher)
    second = AuthState.build(auth_settings(), cheap_hasher)
    assert first.password_hash != second.password_hash
    assert first.password_fingerprint == second.password_fingerprint
    rotated = AuthState.build(auth_settings(auth_local_admin_password="rotated-pass"), cheap_hasher)
    assert rotated.password_fingerprint != first.password_fingerprint


def test_ephemeral_signing_key_is_logged(
    caplog: pytest.LogCaptureFixture, auth_settings: Callable[..., Settings], cheap_hasher: PasswordHasher
) -> None:
    caplog.set_level(logging.WARNING)
    settings = auth_settings(session_signing_key="")
    AuthUtils.ensure_auth_secrets(settings)
    state = AuthState.build(settings, cheap_hasher)
    assert state.signing_key
    assert any("PDE_OPERATOR_SESSION_SIGNING_KEY" in r.getMessage() for r in caplog.records)
