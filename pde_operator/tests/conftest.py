import time
from collections.abc import Callable
from typing import Any

import jwt
import pytest
from argon2 import PasswordHasher

from pde_operator.auth import passwords
from pde_operator.auth.state import AuthState
from pde_operator.config import Settings

CHEAP_HASHER = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1, hash_len=16, salt_len=8)


@pytest.fixture(autouse=True)
def _cheap_default_hasher(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(passwords, "DEFAULT_HASHER", CHEAP_HASHER)


@pytest.fixture
def settings() -> Settings:
    return Settings(k8s_job_creation_enabled=False, auth_local_admin_password="test-admin-pass")


@pytest.fixture
def cheap_hasher() -> PasswordHasher:
    return CHEAP_HASHER


@pytest.fixture
def auth_settings() -> Callable[..., Settings]:
    def _make(**overrides: object) -> Settings:
        values: dict[str, object] = {
            "auth_local_admin_password": "test-admin-pass",
            "session_signing_key": "test-session-signing-key-0123456789",
            "session_cookie_secure": False,
            "k8s_job_creation_enabled": False,
            "ui_enabled": False,
        }
        values.update(overrides)
        return Settings(**values)

    return _make


@pytest.fixture
def auth_state(auth_settings: Callable[..., Settings], cheap_hasher: PasswordHasher) -> AuthState:
    return AuthState.build(auth_settings(), cheap_hasher)


@pytest.fixture
def mint_token() -> Callable[..., str]:
    def _mint(state: AuthState, **overrides: Any) -> str:
        now = int(time.time())
        payload: dict[str, Any] = {
            "iss": "pde-operator",
            "aud": "pde-operator-session",
            "sub": state.admin_username,
            "provider": "local",
            "can_write": True,
            "pwd": state.password_fingerprint,
            "iat": now,
            "exp": now + state.session_ttl_seconds,
        }
        payload.update(overrides)
        return jwt.encode(payload, state.signing_key, algorithm="HS256")

    return _mint
