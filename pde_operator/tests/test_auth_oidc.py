import base64
import hashlib
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx2
import jwt as pyjwt
import pytest
from auth_helpers import make_client
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from pde_operator.auth.oidc import (
    FLOW_COOKIE_NAME,
    OidcClient,
    OidcError,
    OidcFlow,
    OidcIdentity,
    create_flow_token,
    verify_flow_token,
)
from pde_operator.auth.sessions import SESSION_COOKIE_NAME
from pde_operator.auth.state import AuthState
from pde_operator.config import Settings

ISSUER = "https://idp.example.com/realms/pde"
CLIENT_ID = "pde-client"
CLIENT_SECRET = "pde-secret"


def _b64url_uint(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


_RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_OTHER_RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _pem(key: rsa.RSAPrivateKey) -> bytes:
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


_PRIVATE_PEM = _pem(_RSA_KEY)
_OTHER_PEM = _pem(_OTHER_RSA_KEY)
_PUBLIC_NUMBERS = _RSA_KEY.public_key().public_numbers()
JWKS = {
    "keys": [
        {
            "kty": "RSA",
            "kid": "test-key",
            "use": "sig",
            "alg": "RS256",
            "n": _b64url_uint(_PUBLIC_NUMBERS.n),
            "e": _b64url_uint(_PUBLIC_NUMBERS.e),
        }
    ]
}


def _expected_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class FakeIdp:
    def __init__(self) -> None:
        self.username: Any = "alice"
        self.groups: list[str] = []
        self.include_groups_claim = True
        self.userinfo_claims: dict[str, Any] = {}
        self.nonce: str | None = None
        self.signing_pem = _PRIVATE_PEM
        self.override_claims: dict[str, Any] = {}
        self.token_error = False
        self.token_requests: list[dict[str, list[str]]] = []
        self.userinfo_requests = 0
        self.metadata: dict[str, Any] = {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
            "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
            "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
            "userinfo_endpoint": f"{ISSUER}/protocol/openid-connect/userinfo",
            "id_token_signing_alg_values_supported": ["RS256"],
        }

    def id_token(self) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": CLIENT_ID,
            "sub": "user-123",
            "preferred_username": self.username,
            "iat": now,
            "exp": now + 300,
        }
        if self.nonce is not None:
            claims["nonce"] = self.nonce
        if self.include_groups_claim:
            claims["groups"] = list(self.groups)
        claims.update(self.override_claims)
        return pyjwt.encode(claims, self.signing_pem, algorithm="RS256", headers={"kid": "test-key"})

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if url == f"{ISSUER}/.well-known/openid-configuration":
            return httpx2.Response(200, json=self.metadata)
        if url == self.metadata["jwks_uri"]:
            return httpx2.Response(200, json=JWKS)
        if url == self.metadata["token_endpoint"]:
            form = parse_qs(request.content.decode("utf-8")) if request.content else {}
            self.token_requests.append(form)
            if self.token_error:
                return httpx2.Response(400, json={"error": "invalid_grant"})
            return httpx2.Response(
                200,
                json={"access_token": "access-123", "token_type": "Bearer", "id_token": self.id_token()},
            )
        if url == self.metadata["userinfo_endpoint"]:
            self.userinfo_requests += 1
            return httpx2.Response(200, json={"sub": "user-123", **self.userinfo_claims})
        return httpx2.Response(404, json={"detail": "not found"})


def _oidc_settings(auth_settings: Callable[..., Settings], **overrides: object) -> Settings:
    values: dict[str, object] = {
        "auth_oidc_enabled": True,
        "oidc_issuer": ISSUER,
        "oidc_client_id": CLIENT_ID,
        "oidc_client_secret": CLIENT_SECRET,
    }
    values.update(overrides)
    return auth_settings(**values)


def _oidc_state(
    auth_settings: Callable[..., Settings], cheap_hasher, **overrides: object
) -> AuthState:
    return AuthState.build(_oidc_settings(auth_settings, **overrides), cheap_hasher)


def _client(state: AuthState, idp: FakeIdp) -> OidcClient:
    return OidcClient(state, client_kwargs={"transport": httpx2.MockTransport(idp.handler)})


def _make_oidc_app(settings: Settings, idp: FakeIdp) -> tuple[TestClient, Any]:
    client, app = make_client(settings)
    app.state.oidc = _client(app.state.auth, idp)
    return client, app


def _start_login(client: TestClient, idp: FakeIdp, return_to: str = "/ui/runs") -> tuple[Any, dict[str, list[str]]]:
    response = client.get("/api/v1/auth/login/oidc", params={"returnTo": return_to}, follow_redirects=False)
    assert response.status_code == 302
    params = parse_qs(urlparse(response.headers["location"]).query)
    idp.nonce = params["nonce"][0]
    return response, params


def _callback(client: TestClient, params: dict[str, list[str]]) -> Any:
    return client.get(
        "/api/v1/auth/callback",
        params={"code": "auth-code-1", "state": params["state"][0]},
        follow_redirects=False,
    )


async def _complete_login(state: AuthState, idp: FakeIdp, **overrides: Any) -> OidcIdentity:
    params: dict[str, Any] = {
        "code": "code-123",
        "nonce": "nonce-abc",
        "code_verifier": "verifier",
        "redirect_uri": "http://testserver/cb",
    }
    params.update(overrides)
    return await _client(state, idp).complete_login(**params)


# --- configuration and allowlist ---------------------------------------------------------------


def test_oidc_enabled_requires_provider_settings(
    auth_settings: Callable[..., Settings], cheap_hasher
) -> None:
    for field in ("oidc_issuer", "oidc_client_id", "oidc_client_secret"):
        with pytest.raises(RuntimeError):
            AuthState.build(_oidc_settings(auth_settings, **{field: ""}), cheap_hasher)


def test_oidc_enabled_requires_openid_scope(
    auth_settings: Callable[..., Settings], cheap_hasher
) -> None:
    with pytest.raises(RuntimeError):
        _oidc_state(auth_settings, cheap_hasher, oidc_scopes="profile email")


def test_can_write_for_matches_users_and_groups(
    auth_settings: Callable[..., Settings], cheap_hasher
) -> None:
    state = _oidc_state(
        auth_settings,
        cheap_hasher,
        rbac_write_users="alice, bob ,",
        rbac_write_groups="pde-writers, ops",
    )
    assert state.write_users == frozenset({"alice", "bob"})
    assert state.write_groups == frozenset({"pde-writers", "ops"})
    assert state.can_write_for("alice", ()) is True
    assert state.can_write_for("carol", ("ops",)) is True
    assert state.can_write_for("carol", ("viewers",)) is False


# --- flow token --------------------------------------------------------------------------------


def test_flow_token_roundtrip(auth_state: AuthState) -> None:
    flow = OidcFlow(state="oauth-state", nonce="nonce-value", code_verifier="verifier-value", return_to="/ui/runs")
    assert verify_flow_token(create_flow_token(auth_state, flow), auth_state) == flow


def test_flow_token_tampered_is_rejected(auth_state: AuthState) -> None:
    flow = OidcFlow(state="oauth-state", nonce="nonce-value", code_verifier="verifier-value", return_to="/ui/runs")
    token = create_flow_token(auth_state, flow)
    replacement = "aa" if token[-2:] != "aa" else "bb"
    assert verify_flow_token(token[:-2] + replacement, auth_state) is None


def test_expired_flow_token_is_rejected(auth_state: AuthState) -> None:
    now = int(time.time())
    payload = {
        "iss": "pde-operator-oidc-flow",
        "aud": "pde-operator-oidc-flow",
        "state": "s",
        "nonce": "n",
        "verifier": "v",
        "return_to": "/ui/",
        "iat": now - 1000,
        "exp": now - 10,
    }
    token = pyjwt.encode(payload, auth_state.signing_key, algorithm="HS256")
    assert verify_flow_token(token, auth_state) is None


# --- OIDC client -------------------------------------------------------------------------------


async def test_authorization_url_contains_pkce_nonce_and_state(
    auth_settings: Callable[..., Settings], cheap_hasher
) -> None:
    state = _oidc_state(auth_settings, cheap_hasher)
    flow = OidcFlow(state="oauth-state-123", nonce="nonce-abc", code_verifier="verifier-xyz", return_to="/ui/runs")
    url = await _client(state, FakeIdp()).authorization_url(
        redirect_uri="https://pde.example.com/api/v1/auth/callback", flow=flow
    )
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == f"{ISSUER}/protocol/openid-connect/auth"
    assert params["response_type"] == ["code"]
    assert params["client_id"] == [CLIENT_ID]
    assert params["state"] == ["oauth-state-123"]
    assert params["nonce"] == ["nonce-abc"]
    assert params["redirect_uri"] == ["https://pde.example.com/api/v1/auth/callback"]
    assert params["scope"] == ["openid profile email"]
    assert params["code_challenge_method"] == ["S256"]
    assert params["code_challenge"] == [_expected_challenge("verifier-xyz")]


async def test_complete_login_validates_and_returns_claims(
    auth_settings: Callable[..., Settings], cheap_hasher
) -> None:
    state = _oidc_state(auth_settings, cheap_hasher)
    idp = FakeIdp()
    idp.username = "alice"
    idp.groups = ["pde-writers", "devs"]
    idp.nonce = "nonce-abc"
    identity = await _complete_login(state, idp, code_verifier="verifier-xyz")
    assert identity.username == "alice"
    assert identity.groups == ("pde-writers", "devs")
    assert idp.userinfo_requests == 0
    form = idp.token_requests[0]
    assert form["grant_type"] == ["authorization_code"]
    assert form["code"] == ["code-123"]
    assert form["code_verifier"] == ["verifier-xyz"]
    assert form["redirect_uri"] == ["http://testserver/cb"]


@pytest.mark.parametrize(
    ("mutate", "description"),
    [
        (lambda idp: setattr(idp, "override_claims", {"iss": "https://evil.example.com"}), "issuer"),
        (lambda idp: setattr(idp, "override_claims", {"aud": "other-client"}), "audience"),
        (lambda idp: setattr(idp, "override_claims", {"exp": int(time.time()) - 3600}), "expired"),
        (lambda idp: setattr(idp, "override_claims", {"iat": int(time.time()) + 3600}), "future iat"),
        (lambda idp: setattr(idp, "signing_pem", _OTHER_PEM), "signature"),
        (lambda idp: setattr(idp, "token_error", True), "token exchange"),
    ],
)
async def test_complete_login_rejects_invalid_id_token(
    auth_settings: Callable[..., Settings], cheap_hasher, mutate, description: str
) -> None:
    state = _oidc_state(auth_settings, cheap_hasher)
    idp = FakeIdp()
    idp.nonce = "nonce-abc"
    mutate(idp)
    with pytest.raises(OidcError):
        await _complete_login(state, idp)


async def test_complete_login_rejects_nonce_mismatch(
    auth_settings: Callable[..., Settings], cheap_hasher
) -> None:
    state = _oidc_state(auth_settings, cheap_hasher)
    idp = FakeIdp()
    idp.nonce = "other-nonce"
    with pytest.raises(OidcError):
        await _complete_login(state, idp)


async def test_missing_username_claim_falls_back_to_userinfo(
    auth_settings: Callable[..., Settings], cheap_hasher
) -> None:
    state = _oidc_state(auth_settings, cheap_hasher)
    idp = FakeIdp()
    idp.username = ""
    idp.groups = ["devs"]
    idp.nonce = "nonce-abc"
    idp.userinfo_claims = {"sub": "user-123", "preferred_username": "bob"}
    identity = await _complete_login(state, idp)
    assert identity.username == "bob"
    assert identity.groups == ("devs",)
    assert idp.userinfo_requests == 1


async def test_missing_groups_claim_falls_back_to_userinfo(
    auth_settings: Callable[..., Settings], cheap_hasher
) -> None:
    state = _oidc_state(auth_settings, cheap_hasher)
    idp = FakeIdp()
    idp.username = "alice"
    idp.include_groups_claim = False
    idp.nonce = "nonce-abc"
    idp.userinfo_claims = {"sub": "user-123", "groups": ["pde-writers"]}
    identity = await _complete_login(state, idp)
    assert identity.username == "alice"
    assert identity.groups == ("pde-writers",)
    assert idp.userinfo_requests == 1


async def test_null_groups_claim_falls_back_to_userinfo(
    auth_settings: Callable[..., Settings], cheap_hasher
) -> None:
    state = _oidc_state(auth_settings, cheap_hasher)
    idp = FakeIdp()
    idp.username = "alice"
    idp.nonce = "nonce-abc"
    idp.override_claims = {"groups": None}
    idp.userinfo_claims = {"groups": ["pde-writers"]}
    identity = await _complete_login(state, idp)
    assert identity.groups == ("pde-writers",)
    assert idp.userinfo_requests == 1


async def test_missing_username_everywhere_fails(
    auth_settings: Callable[..., Settings], cheap_hasher
) -> None:
    state = _oidc_state(auth_settings, cheap_hasher)
    idp = FakeIdp()
    idp.username = ""
    idp.nonce = "nonce-abc"
    idp.userinfo_claims = {"sub": "user-123", "groups": ["devs"]}
    with pytest.raises(OidcError):
        await _complete_login(state, idp)


async def test_userinfo_subject_mismatch_fails(
    auth_settings: Callable[..., Settings], cheap_hasher
) -> None:
    state = _oidc_state(auth_settings, cheap_hasher)
    idp = FakeIdp()
    idp.username = ""
    idp.nonce = "nonce-abc"
    idp.userinfo_claims = {"sub": "other-user", "preferred_username": "bob"}
    with pytest.raises(OidcError):
        await _complete_login(state, idp)


async def test_groups_claim_accepts_single_string(
    auth_settings: Callable[..., Settings], cheap_hasher
) -> None:
    state = _oidc_state(auth_settings, cheap_hasher)
    idp = FakeIdp()
    idp.nonce = "nonce-abc"
    idp.override_claims = {"groups": "pde-writers"}
    identity = await _complete_login(state, idp)
    assert identity.groups == ("pde-writers",)


# --- routes ------------------------------------------------------------------------------------


def test_oidc_login_creates_viewer_session(auth_settings: Callable[..., Settings]) -> None:
    idp = FakeIdp()
    idp.username = "alice"
    idp.groups = ["devs"]
    client, _app = _make_oidc_app(_oidc_settings(auth_settings), idp)
    login, params = _start_login(client, idp, return_to="/ui/runs")
    assert params["client_id"] == [CLIENT_ID]
    assert params["code_challenge_method"] == ["S256"]
    assert params["redirect_uri"] == ["http://testserver/api/v1/auth/callback"]
    flow_cookie = login.headers["set-cookie"]
    assert flow_cookie.startswith(f"{FLOW_COOKIE_NAME}=")
    assert "HttpOnly" in flow_cookie
    assert "Path=/api/v1/auth" in flow_cookie

    callback = _callback(client, params)
    assert callback.status_code == 303
    assert callback.headers["location"] == "/ui/runs"
    set_cookies = callback.headers.get_list("set-cookie")
    assert any(header.startswith(f"{SESSION_COOKIE_NAME}=") for header in set_cookies)
    assert any(header.startswith(f"{FLOW_COOKIE_NAME}=") and "Max-Age=0" in header for header in set_cookies)

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json() == {"username": "alice", "canWrite": False, "provider": "oidc"}
    denied = client.post("/api/v1/runs", json={}, headers={"Origin": "http://testserver"})
    assert denied.status_code == 403
    assert denied.json() == {"detail": "write_forbidden"}


def test_oidc_writer_group_grants_write(auth_settings: Callable[..., Settings]) -> None:
    idp = FakeIdp()
    idp.username = "alice"
    idp.groups = ["pde-writers"]
    settings = _oidc_settings(auth_settings, rbac_write_groups="pde-writers")
    client, _app = _make_oidc_app(settings, idp)
    _login, params = _start_login(client, idp)
    assert _callback(client, params).status_code == 303
    assert client.get("/api/v1/auth/me").json()["canWrite"] is True
    allowed = client.post("/api/v1/runs", json={}, headers={"Origin": "http://testserver"})
    assert allowed.status_code == 422


def test_oidc_writer_user_grants_write(auth_settings: Callable[..., Settings]) -> None:
    idp = FakeIdp()
    idp.username = "alice"
    idp.groups = []
    settings = _oidc_settings(auth_settings, rbac_write_users="alice, bob")
    client, _app = _make_oidc_app(settings, idp)
    _login, params = _start_login(client, idp)
    assert _callback(client, params).status_code == 303
    assert client.get("/api/v1/auth/me").json()["canWrite"] is True


def test_oidc_return_to_is_sanitized(auth_settings: Callable[..., Settings]) -> None:
    idp = FakeIdp()
    client, _app = _make_oidc_app(_oidc_settings(auth_settings), idp)
    _login, params = _start_login(client, idp, return_to="https://evil.example.com")
    callback = _callback(client, params)
    assert callback.status_code == 303
    assert callback.headers["location"] == "/ui/"


def test_oidc_public_url_builds_redirect_uri(auth_settings: Callable[..., Settings]) -> None:
    idp = FakeIdp()
    settings = _oidc_settings(auth_settings, public_url="https://pde.example.com")
    client, _app = _make_oidc_app(settings, idp)
    _login, params = _start_login(client, idp)
    assert params["redirect_uri"] == ["https://pde.example.com/api/v1/auth/callback"]


def test_oidc_callback_rejects_state_mismatch(auth_settings: Callable[..., Settings]) -> None:
    idp = FakeIdp()
    client, _app = _make_oidc_app(_oidc_settings(auth_settings), idp)
    _start_login(client, idp)
    response = client.get(
        "/api/v1/auth/callback", params={"code": "c", "state": "wrong"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/ui/login?error=oidc_login_failed"
    assert client.get("/api/v1/auth/me").status_code == 401


def test_oidc_callback_without_flow_cookie_is_rejected(auth_settings: Callable[..., Settings]) -> None:
    idp = FakeIdp()
    client, _app = _make_oidc_app(_oidc_settings(auth_settings), idp)
    response = client.get(
        "/api/v1/auth/callback", params={"code": "c", "state": "s"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/ui/login?error=oidc_login_failed"
    assert client.get("/api/v1/auth/me").status_code == 401


def test_oidc_callback_provider_error_is_rejected(auth_settings: Callable[..., Settings]) -> None:
    idp = FakeIdp()
    client, _app = _make_oidc_app(_oidc_settings(auth_settings), idp)
    _login, params = _start_login(client, idp)
    response = client.get(
        "/api/v1/auth/callback",
        params={"error": "access_denied", "state": params["state"][0]},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/ui/login?error=oidc_login_failed"
    assert client.get("/api/v1/auth/me").status_code == 401


def test_oidc_callback_invalid_id_token_sets_no_session(auth_settings: Callable[..., Settings]) -> None:
    idp = FakeIdp()
    client, _app = _make_oidc_app(_oidc_settings(auth_settings), idp)
    _login, params = _start_login(client, idp)
    idp.signing_pem = _OTHER_PEM
    response = _callback(client, params)
    assert response.status_code == 303
    assert response.headers["location"] == "/ui/login?error=oidc_login_failed"
    assert client.get("/api/v1/auth/me").status_code == 401


def test_oidc_login_works_with_local_admin_disabled(auth_settings: Callable[..., Settings]) -> None:
    idp = FakeIdp()
    settings = _oidc_settings(auth_settings, auth_local_admin_enabled=False)
    client, _app = _make_oidc_app(settings, idp)
    _login, params = _start_login(client, idp)
    assert _callback(client, params).status_code == 303
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["provider"] == "oidc"


def test_local_admin_login_still_works_with_oidc_enabled(auth_settings: Callable[..., Settings]) -> None:
    client, _app = _make_oidc_app(_oidc_settings(auth_settings), FakeIdp())
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "test-admin-pass", "returnTo": "/ui/"},
    )
    assert response.status_code == 200
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json() == {"username": "admin", "canWrite": True, "provider": "local"}
