import time

import jwt
from fastapi import Response

from pde_operator.auth.sessions import (
    SESSION_COOKIE_NAME,
    clear_session_cookie,
    create_session_token,
    set_session_cookie,
    verify_session_token,
)
from pde_operator.auth.state import AuthState


def test_session_roundtrip(auth_state: AuthState) -> None:
    token = create_session_token(
        state=auth_state, username=auth_state.admin_username, provider="local", can_write=True
    )
    session = verify_session_token(token, auth_state)
    assert session is not None
    assert session.username == auth_state.admin_username
    assert session.provider == "local"
    assert session.can_write is True


def test_oidc_session_roundtrip_accepts_any_username(auth_state: AuthState) -> None:
    token = create_session_token(state=auth_state, username="jdoe", provider="oidc", can_write=False)
    session = verify_session_token(token, auth_state)
    assert session is not None
    assert session.username == "jdoe"
    assert session.provider == "oidc"
    assert session.can_write is False


def test_unknown_provider_is_rejected(auth_state: AuthState, mint_token) -> None:
    assert verify_session_token(mint_token(auth_state, provider="ldap"), auth_state) is None


def test_local_session_is_rejected_when_local_admin_is_disabled(
    auth_state: AuthState, auth_settings, mint_token, cheap_hasher
) -> None:
    disabled = AuthState.build(auth_settings(auth_local_admin_enabled=False), cheap_hasher)
    assert verify_session_token(mint_token(auth_state), disabled) is None


def test_tampered_token_is_rejected(auth_state: AuthState, mint_token) -> None:
    token = mint_token(auth_state)
    replacement = "aa" if token[-2:] != "aa" else "bb"
    assert verify_session_token(token[:-2] + replacement, auth_state) is None


def test_expired_token_is_rejected(auth_state: AuthState, mint_token) -> None:
    now = int(time.time())
    assert verify_session_token(mint_token(auth_state, iat=now - 100, exp=now - 10), auth_state) is None


def test_token_older_than_session_ttl_is_rejected(auth_state: AuthState, mint_token) -> None:
    now = int(time.time())
    old = now - auth_state.session_ttl_seconds - 10
    assert verify_session_token(mint_token(auth_state, iat=old, exp=now + 1000), auth_state) is None


def test_changed_password_fingerprint_is_rejected(auth_state: AuthState, mint_token) -> None:
    assert verify_session_token(mint_token(auth_state, pwd="0" * 16), auth_state) is None


def test_other_username_is_rejected(auth_state: AuthState, mint_token) -> None:
    assert verify_session_token(mint_token(auth_state, sub="someone-else"), auth_state) is None


def test_missing_claim_is_rejected(auth_state: AuthState, mint_token) -> None:
    payload = jwt.decode(
        mint_token(auth_state), auth_state.signing_key, algorithms=["HS256"], audience="pde-operator-session"
    )
    del payload["pwd"]
    token = jwt.encode(payload, auth_state.signing_key, algorithm="HS256")
    assert verify_session_token(token, auth_state) is None


def test_session_cookie_attributes(auth_state: AuthState) -> None:
    response = Response()
    set_session_cookie(response, token="abc", state=auth_state)
    header = response.headers["set-cookie"]
    assert header.startswith(f"{SESSION_COOKIE_NAME}=abc")
    assert "HttpOnly" in header
    assert "Path=/" in header
    assert "SameSite=lax" in header
    assert f"Max-Age={auth_state.session_ttl_seconds}" in header
    assert "Secure" not in header


def test_session_cookie_is_secure_when_configured(auth_settings, cheap_hasher) -> None:
    state = AuthState.build(auth_settings(session_cookie_secure=True), cheap_hasher)
    response = Response()
    set_session_cookie(response, token="abc", state=state)
    assert "Secure" in response.headers["set-cookie"]


def test_clear_session_cookie_expires_it() -> None:
    response = Response()
    clear_session_cookie(response)
    header = response.headers["set-cookie"]
    assert header.startswith(f"{SESSION_COOKIE_NAME}=")
    assert "Max-Age=0" in header
