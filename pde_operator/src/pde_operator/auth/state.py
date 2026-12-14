"""Immutable authentication state built once at application startup."""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass

from argon2 import PasswordHasher
from fastapi import Request

from pde_operator.auth import passwords
from pde_operator.auth.origin import normalize_origin
from pde_operator.config import Settings


def credential_fingerprint(signing_key: str, material: str) -> str:
    """Return a keyed fingerprint of the configured credential material, stable across replicas."""
    digest = hmac.new(signing_key.encode("utf-8"), material.encode("utf-8"), hashlib.sha256).hexdigest()
    return digest[:16]


def _csv_set(raw: str) -> frozenset[str]:
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


@dataclass(frozen=True, slots=True)
class AuthState:
    """Credentials, session settings, OIDC configuration, and the origin baseline shared by every request."""

    admin_username: str
    password_hash: str
    password_fingerprint: str
    dummy_hash: str
    signing_key: str
    session_ttl_seconds: int
    cookie_secure: bool
    canonical_origin: str | None
    public_url: str
    oidc_enabled: bool
    oidc_issuer: str
    oidc_client_id: str
    oidc_client_secret: str
    oidc_scopes: tuple[str, ...]
    oidc_username_claim: str
    oidc_groups_claim: str
    write_users: frozenset[str]
    write_groups: frozenset[str]

    @classmethod
    def build(cls, settings: Settings, hasher: PasswordHasher | None = None) -> AuthState:
        """Build the state from settings already filled by `AuthUtils.ensure_auth_secrets`."""
        hasher = hasher or passwords.DEFAULT_HASHER
        signing_key = settings.session_signing_key.strip()
        if not signing_key:
            raise RuntimeError("PDE_OPERATOR_SESSION_SIGNING_KEY must be set before AuthState.build")
        if settings.auth_local_admin_enabled:
            password = settings.auth_local_admin_password
            if not password:
                raise RuntimeError("PDE_OPERATOR_AUTH_LOCAL_ADMIN_PASSWORD must be set before AuthState.build")
        else:
            password = passwords.random_password()
        password_hash = passwords.hash_password(password, hasher)
        oidc_enabled = settings.auth_oidc_enabled
        oidc_issuer = settings.oidc_issuer.strip()
        oidc_client_id = settings.oidc_client_id.strip()
        oidc_client_secret = settings.oidc_client_secret.strip()
        scopes = tuple(settings.oidc_scopes.split())
        if oidc_enabled:
            for env_name, value in (("PDE_OPERATOR_OIDC_ISSUER", oidc_issuer), ("PDE_OPERATOR_OIDC_CLIENT_ID", oidc_client_id), ("PDE_OPERATOR_OIDC_CLIENT_SECRET", oidc_client_secret)):
                if not value:
                    raise RuntimeError(f"{env_name} must be set when OIDC is enabled")
            if "openid" not in scopes:
                raise RuntimeError("PDE_OPERATOR_OIDC_SCOPES must include openid when OIDC is enabled")
        return cls(
            admin_username=settings.auth_local_admin_username,
            password_hash=password_hash,
            password_fingerprint=credential_fingerprint(signing_key, password),
            dummy_hash=passwords.build_dummy_hash(hasher),
            signing_key=signing_key,
            session_ttl_seconds=settings.session_ttl_seconds,
            cookie_secure=settings.session_cookie_secure,
            canonical_origin=normalize_origin(settings.public_url, allow_path=True),
            public_url=settings.public_url.strip(),
            oidc_enabled=oidc_enabled,
            oidc_issuer=oidc_issuer,
            oidc_client_id=oidc_client_id,
            oidc_client_secret=oidc_client_secret,
            oidc_scopes=scopes,
            oidc_username_claim=settings.oidc_username_claim.strip() or "preferred_username",
            oidc_groups_claim=settings.oidc_groups_claim.strip() or "groups",
            write_users=_csv_set(settings.rbac_write_users),
            write_groups=_csv_set(settings.rbac_write_groups),
        )

    def can_write_for(self, username: str, groups: tuple[str, ...]) -> bool:
        """Return whether the username or one of its groups is on the writer allowlist."""
        return username in self.write_users or bool(self.write_groups.intersection(groups))


def state_from_request(request: Request) -> AuthState:
    """Return the authentication state stored on the application."""
    return request.app.state.auth
