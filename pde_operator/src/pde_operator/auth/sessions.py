"""Session tokens and the pde_session cookie."""
from __future__ import annotations

import time
from dataclasses import dataclass

import jwt
from fastapi import Request, Response

from pde_operator.auth.state import AuthState
from pde_operator.utils.auth_utils import AuthUtils

SESSION_COOKIE_NAME = "pde_session"
PROVIDER_LOCAL = "local"
PROVIDER_OIDC = "oidc"
_SESSION_ISSUER = "pde-operator"
_SESSION_AUDIENCE = "pde-operator-session"
_COOKIE_ATTRIBUTES = {"path": "/", "httponly": True, "samesite": "lax"}


@dataclass(frozen=True, slots=True)
class Session:
    """Identity carried by a valid session token."""

    username: str
    provider: str
    can_write: bool


def create_session_token(*, state: AuthState, username: str, provider: str, can_write: bool) -> str:
    now = int(time.time())
    payload: dict[str, object] = {
        "iss": _SESSION_ISSUER,
        "aud": _SESSION_AUDIENCE,
        "sub": username,
        "provider": provider,
        "can_write": can_write,
        "iat": now,
        "exp": now + state.session_ttl_seconds,
    }
    if provider == PROVIDER_LOCAL:
        payload["pwd"] = state.password_fingerprint
    return jwt.encode(payload, state.signing_key, algorithm="HS256")


def verify_session_token(token: str, state: AuthState) -> Session | None:
    """Return the session identity, or None on a missing claim, bad signature, expiry, or credential change."""
    if not token:
        return None
    try:
        payload = jwt.decode(
            token,
            state.signing_key,
            algorithms=["HS256"],
            audience=_SESSION_AUDIENCE,
            issuer=_SESSION_ISSUER,
            options={"require": ["iss", "aud", "sub", "provider", "can_write", "iat", "exp"]},
        )
    except jwt.PyJWTError:
        return None
    username = payload.get("sub")
    provider = payload.get("provider")
    can_write = payload.get("can_write")
    issued_at = payload.get("iat")
    if not isinstance(username, str) or not username or not isinstance(provider, str):
        return None
    if not isinstance(can_write, bool) or not isinstance(issued_at, int):
        return None
    if provider == PROVIDER_LOCAL:
        fingerprint = payload.get("pwd")
        if not isinstance(fingerprint, str) or username != state.admin_username:
            return None
        if not AuthUtils.tokens_equal(fingerprint, state.password_fingerprint):
            return None
    elif provider != PROVIDER_OIDC:
        return None
    if time.time() - issued_at > state.session_ttl_seconds:
        return None
    return Session(username=username, provider=provider, can_write=can_write)


def session_from_request(request: Request) -> Session | None:
    """Return the session carried by the request cookie, or None when missing or invalid."""
    return verify_session_token(request.cookies.get(SESSION_COOKIE_NAME, ""), request.app.state.auth)


def set_session_cookie(response: Response, *, token: str, state: AuthState) -> None:
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        max_age=state.session_ttl_seconds,
        secure=state.cookie_secure,
        **_COOKIE_ATTRIBUTES,
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE_NAME, **_COOKIE_ATTRIBUTES)
