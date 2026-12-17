"""OpenID Connect login: discovery, authorization code flow with PKCE, and ID token validation."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

import httpx2
import jwt as pyjwt
from authlib.integrations.base_client import OAuthError
from authlib.integrations.httpx_client import AsyncOAuth2Client
from authlib.oauth2.rfc6749.parameters import prepare_grant_uri
from authlib.oauth2.rfc7636 import create_s256_code_challenge
from authlib.oidc.discovery import get_well_known_url
from fastapi import Request, Response
from fastapi.responses import RedirectResponse
from joserfc import jwt as jose_jwt
from joserfc.errors import InvalidKeyIdError, JoseError
from joserfc.jwk import KeySet
from joserfc.jws import JWSRegistry

from pde_operator.auth.return_path import UI_LOGIN_PATH
from pde_operator.auth.state import AuthState
from pde_operator.utils.auth_utils import AuthUtils

FLOW_COOKIE_NAME = "pde_oidc_flow"
OIDC_NOT_CONFIGURED_ERROR = "oidc_not_configured"
OIDC_LOGIN_FAILED_ERROR = "oidc_login_failed"
_FLOW_TOKEN_TYPE = "pde-operator-oidc-flow"
_FLOW_TTL_SECONDS = 600
_HTTP_TIMEOUT_SECONDS = 10.0
_ID_TOKEN_LEEWAY_SECONDS = 60
_COOKIE_ATTRIBUTES = {"httponly": True, "samesite": "lax"}


class OidcError(RuntimeError):
    """Raised when provider discovery, the code exchange, or ID token validation fails."""


@dataclass(frozen=True, slots=True)
class OidcFlow:
    """State carried between the authorization redirect and the callback."""

    state: str
    nonce: str
    code_verifier: str
    return_to: str


@dataclass(frozen=True, slots=True)
class OidcIdentity:
    """Identity claims resolved from a validated OIDC login."""

    username: str
    groups: tuple[str, ...]


def create_flow_token(state: AuthState, flow: OidcFlow) -> str:
    now = int(time.time())
    payload: dict[str, object] = {
        "iss": _FLOW_TOKEN_TYPE,
        "aud": _FLOW_TOKEN_TYPE,
        "state": flow.state,
        "nonce": flow.nonce,
        "verifier": flow.code_verifier,
        "return_to": flow.return_to,
        "iat": now,
        "exp": now + _FLOW_TTL_SECONDS,
    }
    return pyjwt.encode(payload, state.signing_key, algorithm="HS256")


def verify_flow_token(token: str, state: AuthState) -> OidcFlow | None:
    """Return the flow state carried by the signed cookie, or None when missing, invalid, or expired."""
    if not token:
        return None
    try:
        payload = pyjwt.decode(
            token,
            state.signing_key,
            algorithms=["HS256"],
            audience=_FLOW_TOKEN_TYPE,
            issuer=_FLOW_TOKEN_TYPE,
            options={"require": ["iss", "aud", "state", "nonce", "verifier", "return_to", "iat", "exp"]},
        )
    except pyjwt.PyJWTError:
        return None
    values = [payload.get(key) for key in ("state", "nonce", "verifier", "return_to")]
    if not all(isinstance(value, str) and value for value in values):
        return None
    state_param, nonce, code_verifier, return_to = values
    return OidcFlow(state=state_param, nonce=nonce, code_verifier=code_verifier, return_to=return_to)


def build_redirect_uri(state: AuthState, request: Request, api_prefix: str) -> str:
    """Return the OIDC callback URI: `public_url` when set, otherwise the request origin."""
    base = state.public_url or str(request.base_url)
    return f"{base.rstrip('/')}{api_prefix.rstrip('/')}/auth/callback"


def _flow_cookie_path(api_prefix: str) -> str:
    return f"{api_prefix.rstrip('/')}/auth"


def set_flow_cookie(response: Response, *, token: str, state: AuthState, api_prefix: str) -> None:
    response.set_cookie(
        FLOW_COOKIE_NAME,
        token,
        max_age=_FLOW_TTL_SECONDS,
        path=_flow_cookie_path(api_prefix),
        secure=state.cookie_secure,
        **_COOKIE_ATTRIBUTES,
    )


def clear_flow_cookie(response: Response, *, api_prefix: str) -> None:
    response.delete_cookie(FLOW_COOKIE_NAME, path=_flow_cookie_path(api_prefix), **_COOKIE_ATTRIBUTES)


def login_error_redirect(error: str) -> RedirectResponse:
    """Return a redirect to the UI login page that displays the given error code."""
    return RedirectResponse(url=f"{UI_LOGIN_PATH}?error={error}", status_code=303)


def oidc_login_failed_redirect(api_prefix: str) -> RedirectResponse:
    """Return a login-error redirect and clear any stale flow cookie."""
    response = login_error_redirect(OIDC_LOGIN_FAILED_ERROR)
    clear_flow_cookie(response, api_prefix=api_prefix)
    return response


class OidcClient:
    """OIDC client: discovery, PKCE code exchange, ID token validation, claim mapping."""

    def __init__(self, state: AuthState, *, client_kwargs: dict[str, Any] | None = None) -> None:
        self._state = state
        self._client_kwargs = client_kwargs or {}
        self._metadata: dict[str, Any] | None = None
        self._key_set: KeySet | None = None
        self._http: httpx2.AsyncClient | None = None
        self._lock = asyncio.Lock()

    def _http_kwargs(self) -> dict[str, Any]:
        return {"timeout": _HTTP_TIMEOUT_SECONDS, **self._client_kwargs}

    def _get_http(self) -> httpx2.AsyncClient:
        if self._http is None:
            self._http = httpx2.AsyncClient(**self._http_kwargs())
        return self._http

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def _get_json(self, url: str, *, headers: dict[str, str] | None = None) -> dict[str, Any]:
        try:
            response = await self._get_http().get(url, headers=headers)
        except httpx2.HTTPError as exc:
            raise OidcError(f"GET {url} failed") from exc
        if response.status_code != 200:
            raise OidcError(f"GET {url} returned HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise OidcError(f"GET {url} returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise OidcError(f"GET {url} returned a non-object JSON body")
        return data

    async def _get_metadata(self) -> dict[str, Any]:
        if self._metadata is not None:
            return self._metadata
        async with self._lock:
            if self._metadata is None:
                url = get_well_known_url(self._state.oidc_issuer, external=True)
                metadata = await self._get_json(url)
                issuer = metadata.get("issuer")
                if not isinstance(issuer, str) or issuer.rstrip("/") != self._state.oidc_issuer.rstrip("/"):
                    raise OidcError("discovery metadata issuer does not match oidc_issuer")
                for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
                    if not isinstance(metadata.get(key), str) or not metadata[key]:
                        raise OidcError(f"discovery metadata is missing {key}")
                self._metadata = metadata
        return self._metadata

    async def _get_key_set(self, metadata: dict[str, Any], *, force: bool = False) -> KeySet:
        if self._key_set is not None and not force:
            return self._key_set
        async with self._lock:
            if force or self._key_set is None:
                jwks = await self._get_json(metadata["jwks_uri"])
                if not isinstance(jwks.get("keys"), list):
                    raise OidcError("JWKS response has no keys")
                self._key_set = KeySet.import_key_set(jwks)
            return self._key_set

    @staticmethod
    def _token_auth_method(metadata: dict[str, Any]) -> str:
        methods = metadata.get("token_endpoint_auth_methods_supported")
        if isinstance(methods, list) and "client_secret_basic" not in methods and "client_secret_post" in methods:
            return "client_secret_post"
        return "client_secret_basic"

    def _oauth_client(self, metadata: dict[str, Any], redirect_uri: str) -> AsyncOAuth2Client:
        return AsyncOAuth2Client(
            client_id=self._state.oidc_client_id,
            client_secret=self._state.oidc_client_secret,
            scope=" ".join(self._state.oidc_scopes),
            redirect_uri=redirect_uri,
            code_challenge_method="S256",
            token_endpoint_auth_method=self._token_auth_method(metadata),
            **self._http_kwargs(),
        )

    async def authorization_url(self, *, redirect_uri: str, flow: OidcFlow) -> str:
        """Return the provider authorization URL for the given flow, including PKCE and nonce."""
        metadata = await self._get_metadata()
        return prepare_grant_uri(
            metadata["authorization_endpoint"],
            client_id=self._state.oidc_client_id,
            response_type="code",
            redirect_uri=redirect_uri,
            scope=" ".join(self._state.oidc_scopes),
            state=flow.state,
            nonce=flow.nonce,
            code_challenge=create_s256_code_challenge(flow.code_verifier),
            code_challenge_method="S256",
        )

    async def complete_login(self, *, code: str, nonce: str, code_verifier: str, redirect_uri: str) -> OidcIdentity:
        """Exchange the authorization code and return the validated identity claims."""
        metadata = await self._get_metadata()
        async with self._oauth_client(metadata, redirect_uri) as client:
            try:
                # noinspection PyUnresolvedReferences
                token = await client.fetch_token(
                    metadata["token_endpoint"],
                    code=code,
                    code_verifier=code_verifier,
                    redirect_uri=redirect_uri,
                )
            except (OAuthError, httpx2.HTTPError, ValueError, KeyError) as exc:
                raise OidcError("token exchange failed") from exc
        id_token = token.get("id_token")
        if not isinstance(id_token, str) or not id_token:
            raise OidcError("token response has no id_token")
        claims = await self._validate_id_token(id_token, metadata, nonce)
        return await self._resolve_identity(claims, metadata, token.get("access_token"))

    async def _validate_id_token(self, id_token: str, metadata: dict[str, Any], nonce: str) -> dict[str, Any]:
        algorithms = metadata.get("id_token_signing_alg_values_supported")
        if not isinstance(algorithms, list) or not algorithms:
            algorithms = ["RS256"]
        registry = JWSRegistry(algorithms=algorithms, strict_check_header=False)
        try:
            key_set = await self._get_key_set(metadata)
            try:
                decoded = jose_jwt.decode(id_token, key=key_set, registry=registry)
            except InvalidKeyIdError:
                key_set = await self._get_key_set(metadata, force=True)
                decoded = jose_jwt.decode(id_token, key=key_set, registry=registry)
        except (JoseError, ValueError, KeyError) as exc:
            raise OidcError("ID token signature or format is invalid") from exc
        claims = dict(decoded.claims)
        self._check_claims(claims, metadata, nonce)
        return claims

    def _check_claims(self, claims: dict[str, Any], metadata: dict[str, Any], nonce: str) -> None:
        now = int(time.time())
        if claims.get("iss") != metadata["issuer"]:
            raise OidcError("ID token issuer mismatch")
        audience = claims.get("aud")
        audience_values = [audience] if isinstance(audience, str) else audience
        if not isinstance(audience_values, list) or self._state.oidc_client_id not in audience_values:
            raise OidcError("ID token audience mismatch")
        azp = claims.get("azp")
        if azp is not None and azp != self._state.oidc_client_id:
            raise OidcError("ID token azp mismatch")
        exp = claims.get("exp")
        if isinstance(exp, bool) or not isinstance(exp, (int, float)) or exp <= now - _ID_TOKEN_LEEWAY_SECONDS:
            raise OidcError("ID token is expired or has no exp")
        iat = claims.get("iat")
        if isinstance(iat, bool) or not isinstance(iat, (int, float)) or iat > now + _ID_TOKEN_LEEWAY_SECONDS:
            raise OidcError("ID token iat is invalid")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            raise OidcError("ID token has no subject")
        token_nonce = claims.get("nonce")
        if not isinstance(token_nonce, str) or not AuthUtils.tokens_equal(token_nonce, nonce):
            raise OidcError("ID token nonce mismatch")

    async def _resolve_identity(self, id_claims: dict[str, Any], metadata: dict[str, Any], access_token: object) -> OidcIdentity:
        username = self._claim_username(id_claims)
        groups = self._claim_groups(id_claims)
        userinfo_endpoint = metadata.get("userinfo_endpoint")
        missing_username = username is None
        missing_groups = not groups
        if (missing_username or missing_groups) and isinstance(access_token, str) and access_token:
            if not isinstance(userinfo_endpoint, str) or not userinfo_endpoint:
                raise OidcError("provider returned no userinfo_endpoint for missing claims")
            userinfo = await self._get_json(userinfo_endpoint, headers={"Authorization": f"Bearer {access_token}"})
            if userinfo.get("sub") != id_claims.get("sub"):
                raise OidcError("userinfo subject mismatch")
            if missing_username:
                username = self._claim_username(userinfo)
            if missing_groups:
                groups = self._claim_groups(userinfo)
        if username is None:
            raise OidcError(f"provider returned no '{self._state.oidc_username_claim}' claim")
        return OidcIdentity(username=username, groups=groups)

    def _claim_username(self, claims: dict[str, Any]) -> str | None:
        value = claims.get(self._state.oidc_username_claim)
        if isinstance(value, str) and value.strip():
            return value
        return None

    def _claim_groups(self, claims: dict[str, Any]) -> tuple[str, ...]:
        value = claims.get(self._state.oidc_groups_claim)
        if isinstance(value, str):
            return (value,) if value else ()
        if isinstance(value, list):
            return tuple(item for item in value if isinstance(item, str) and item)
        return ()
