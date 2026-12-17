import time
from collections.abc import Callable
from typing import Any

from auth_helpers import make_client
from fastapi.testclient import TestClient

from pde_operator.auth.sessions import SESSION_COOKIE_NAME, create_session_token
from pde_operator.config import Settings

ORIGIN = {"Origin": "http://testserver"}
SAME_SITE = {"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"}


def _login(client: TestClient, password: str = "test-admin-pass", return_to: str = "/ui/runs") -> Any:
    return client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": password, "returnTo": return_to},
    )


def _session_token(app: Any, *, can_write: bool) -> str:
    return create_session_token(
        state=app.state.auth, username=app.state.auth.admin_username, provider="local", can_write=can_write
    )


def _bearer(app: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {app.state.settings.api_admin_token}"}


def test_login_me_logout_roundtrip(auth_settings: Callable[..., Settings]) -> None:
    client, _app = make_client(auth_settings())
    response = _login(client)
    assert response.status_code == 200
    assert response.json() == {
        "username": "admin",
        "canWrite": True,
        "provider": "local",
        "returnTo": "/ui/runs",
    }
    set_cookie = response.headers["set-cookie"]
    assert set_cookie.startswith(f"{SESSION_COOKIE_NAME}=")
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie
    assert "Path=/" in set_cookie
    assert "Secure" not in set_cookie

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json() == {"username": "admin", "canWrite": True, "provider": "local"}

    logout = client.post("/api/v1/auth/logout", headers=ORIGIN)
    assert logout.status_code == 204
    assert "Max-Age=0" in logout.headers["set-cookie"]

    assert client.get("/api/v1/auth/me").status_code == 401


def test_secure_cookie_over_https(auth_settings: Callable[..., Settings]) -> None:
    settings = auth_settings(session_cookie_secure=True)
    client, _app = make_client(settings, base_url="https://testserver")
    response = _login(client)
    assert response.status_code == 200
    assert "Secure" in response.headers["set-cookie"]
    assert client.get("/api/v1/auth/me").status_code == 200


def test_invalid_credentials_answer_identically(auth_settings: Callable[..., Settings]) -> None:
    client, _app = make_client(auth_settings())
    wrong_password = _login(client, password="wrong")
    unknown_user = client.post(
        "/api/v1/auth/login", json={"username": "nobody", "password": "test-admin-pass"}
    )
    assert wrong_password.status_code == 401
    assert unknown_user.status_code == 401
    assert wrong_password.text == unknown_user.text
    assert wrong_password.json() == {"detail": "invalid_credentials"}
    assert "set-cookie" not in wrong_password.headers
    assert "set-cookie" not in unknown_user.headers


def test_me_without_session_is_401(auth_settings: Callable[..., Settings]) -> None:
    client, _app = make_client(auth_settings())
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json() == {"detail": "not_authenticated"}


def test_me_ignores_bearer_token(auth_settings: Callable[..., Settings]) -> None:
    client, app = make_client(auth_settings())
    response = client.get("/api/v1/auth/me", headers=_bearer(app))
    assert response.status_code == 401


def test_logout_requires_same_origin(auth_settings: Callable[..., Settings]) -> None:
    client, _app = make_client(auth_settings())
    assert _login(client).status_code == 200
    assert client.post("/api/v1/auth/logout", headers={"Origin": "http://evil.example.com"}).status_code == 403
    assert client.post("/api/v1/auth/logout").status_code == 403
    assert client.post("/api/v1/auth/logout", headers=ORIGIN).status_code == 204


def test_logout_without_session_requires_same_origin(auth_settings: Callable[..., Settings]) -> None:
    client, _app = make_client(auth_settings())
    response = client.post("/api/v1/auth/logout", headers={"Origin": "http://evil.example.com"})
    assert response.status_code == 403
    assert "set-cookie" not in response.headers


def test_can_write_checks_writer_allowlist(auth_settings: Callable[..., Settings]) -> None:
    client, app = make_client(auth_settings(rbac_write_users="alice", rbac_write_groups="pde-writers"))
    headers = _bearer(app)

    def check(username: str, groups: list[str] | None = None) -> Any:
        payload: dict[str, Any] = {"username": username}
        if groups is not None:
            payload["groups"] = groups
        return client.post("/api/v1/auth/can-write", json=payload, headers=headers)

    assert check("alice").json() == {"canWrite": True}
    assert check("bob", ["pde-writers"]).json() == {"canWrite": True}
    assert check("bob", ["viewers"]).json() == {"canWrite": False}
    unauthenticated = client.post("/api/v1/auth/can-write", json={"username": "alice"})
    assert unauthenticated.status_code == 401


def test_unsafe_method_requires_write_access(auth_settings: Callable[..., Settings]) -> None:
    client, app = make_client(auth_settings())
    client.cookies.set(SESSION_COOKIE_NAME, _session_token(app, can_write=False))
    response = client.post("/api/v1/runs", json={}, headers=ORIGIN)
    assert response.status_code == 403
    assert response.json() == {"detail": "write_forbidden"}

    client.cookies.set(SESSION_COOKIE_NAME, _session_token(app, can_write=True))
    response = client.post("/api/v1/runs", json={}, headers=ORIGIN)
    assert response.status_code == 422


def test_unsafe_method_requires_same_origin(auth_settings: Callable[..., Settings]) -> None:
    client, app = make_client(auth_settings())
    client.cookies.set(SESSION_COOKIE_NAME, _session_token(app, can_write=True))
    assert client.post("/api/v1/runs", json={}).status_code == 403
    assert client.post(
        "/api/v1/runs", json={}, headers={"Origin": "http://evil.example.com"}
    ).status_code == 403
    assert client.post(
        "/api/v1/runs", json={}, headers={"Origin": "http://testserver", "Sec-Fetch-Site": "cross-site"}
    ).status_code == 403
    assert client.post("/api/v1/runs", json={}, headers=SAME_SITE).status_code == 422


def test_safe_method_allows_any_session(auth_settings: Callable[..., Settings]) -> None:
    client, app = make_client(auth_settings())
    client.cookies.set(SESSION_COOKIE_NAME, _session_token(app, can_write=False))
    assert client.get("/api/v1/auth/me").status_code == 200


def test_bearer_token_takes_precedence_over_cookie(auth_settings: Callable[..., Settings]) -> None:
    client, _app = make_client(auth_settings())
    assert _login(client).status_code == 200
    response = client.post(
        "/api/v1/runs", json={}, headers={**ORIGIN, "Authorization": "Bearer not-a-token"}
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or missing Bearer token"}


def test_expired_and_tampered_cookies_are_rejected(
    auth_settings: Callable[..., Settings], mint_token
) -> None:
    client, app = make_client(auth_settings())
    now = int(time.time())
    expired = mint_token(app.state.auth, iat=now - 100, exp=now - 10)
    client.cookies.set(SESSION_COOKIE_NAME, expired)
    assert client.get("/api/v1/auth/me").status_code == 401

    client.cookies.set(SESSION_COOKIE_NAME, "garbage")
    assert client.get("/api/v1/auth/me").status_code == 401


def test_password_rotation_invalidates_sessions(auth_settings: Callable[..., Settings]) -> None:
    old_client, _old_app = make_client(auth_settings())
    assert _login(old_client).status_code == 200
    old_cookie = old_client.cookies.get(SESSION_COOKIE_NAME)

    new_client, _new_app = make_client(auth_settings(auth_local_admin_password="rotated-pass"))
    new_client.cookies.set(SESSION_COOKIE_NAME, old_cookie)
    assert new_client.get("/api/v1/auth/me").status_code == 401


def test_login_is_rejected_when_local_admin_is_disabled(
    auth_settings: Callable[..., Settings],
) -> None:
    client, _app = make_client(auth_settings(auth_local_admin_enabled=False))
    response = _login(client)
    assert response.status_code == 401
    assert response.json() == {"detail": "invalid_credentials"}
    assert "set-cookie" not in response.headers
    assert client.get("/api/v1/auth/me").status_code == 401


def test_oidc_login_is_not_configured(auth_settings: Callable[..., Settings]) -> None:
    class ExplodingClient:
        async def authorization_url(self, **_kwargs: Any) -> str:
            raise AssertionError("provider must not be contacted when OIDC is disabled")

    client, app = make_client(auth_settings())
    app.state.oidc = ExplodingClient()
    response = client.get("/api/v1/auth/login/oidc", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/ui/login?error=oidc_not_configured"
    assert "set-cookie" not in response.headers
