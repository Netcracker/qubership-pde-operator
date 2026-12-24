from typing import Any

from auth_helpers import make_client
from fastapi.testclient import TestClient
from k8s_fakes import FakeCoreV1Api
from kubernetes.client.exceptions import ApiException

from pde_operator.auth.sessions import SESSION_COOKIE_NAME, create_session_token
from pde_operator.config import Settings
from pde_operator.schemas.repositories import RepositoryCheckResult
from pde_operator.services.repository_service import (
    RepositoryRecord,
    RepositoryService,
    ResolvedCredentials,
)
from pde_operator.utils.depend_utils import DependUtils

REPO_URL = "https://gitlab.example.com/team/pipelines.git"
SSH_URL = "git@gitlab.example.com:team/pipelines.git"
SSH_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----"
ORIGIN = {"Origin": "http://testserver"}


class StubCheckService:
    def __init__(self, result: RepositoryCheckResult | None = None) -> None:
        self.result = result or RepositoryCheckResult(
            ok=True,
            branch="main",
            commit_sha="3f2c1a9",
            commit_message="Fix deploy pipeline",
            author="Jane Doe",
            committed_at="2026-12-20T14:32:10+00:00",
        )
        self.calls: list[tuple[RepositoryRecord, ResolvedCredentials]] = []

    def check(self, repository: RepositoryRecord, credentials: ResolvedCredentials) -> RepositoryCheckResult:
        self.calls.append((repository, credentials))
        return self.result


def _setup(
    checker: StubCheckService | None = None,
) -> tuple[TestClient, Any, FakeCoreV1Api, dict[str, str], StubCheckService]:
    settings = Settings(
        k8s_job_creation_enabled=False,
        ui_enabled=False,
        retention_enabled=False,
        schedules_enabled=False,
    )
    client, app = make_client(settings)
    fake = FakeCoreV1Api()
    stub_checker = checker or StubCheckService()
    service = RepositoryService(settings, core_api=fake)
    app.dependency_overrides[DependUtils.get_repository_service] = lambda: service
    app.dependency_overrides[DependUtils.get_git_check_service] = lambda: stub_checker
    headers = {"Authorization": f"Bearer {settings.api_admin_token}"}
    return client, app, fake, headers, stub_checker


def _use_session(client: TestClient, app: Any, *, can_write: bool) -> None:
    token = create_session_token(
        state=app.state.auth,
        username=app.state.auth.admin_username,
        provider="local",
        can_write=can_write,
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)


def test_repository_crud_roundtrip_never_returns_secrets() -> None:
    client, _app, fake, headers, _checker = _setup()

    created = client.post(
        "/api/v1/repositories",
        headers=headers,
        json={"name": "Team", "url": REPO_URL, "ref": "main", "username": "oauth2", "password": "glpat-secret"},
    )
    assert created.status_code == 201
    body = created.json()
    repo_id = body["id"]
    assert repo_id.startswith("repo-")
    assert body == {
        "id": repo_id,
        "name": "Team",
        "url": REPO_URL,
        "ref": "main",
        "username": "oauth2",
        "has_password": True,
        "has_ssh_private_key": False,
        "credential_source": "own",
        "credential_template": None,
    }
    assert "glpat-secret" not in created.text
    assert fake.string_data(repo_id)["password"] == "glpat-secret"

    listed = client.get("/api/v1/repositories", headers=headers)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [repo_id]
    assert "glpat-secret" not in listed.text

    fetched = client.get(f"/api/v1/repositories/{repo_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["ref"] == "main"
    assert "glpat-secret" not in fetched.text

    updated = client.patch(f"/api/v1/repositories/{repo_id}", headers=headers, json={"ref": "release/2.1"})
    assert updated.status_code == 200
    assert updated.json()["ref"] == "release/2.1"
    assert updated.json()["has_password"] is True
    assert fake.string_data(repo_id)["password"] == "glpat-secret"

    cleared = client.patch(f"/api/v1/repositories/{repo_id}", headers=headers, json={"clear_credentials": True})
    assert cleared.status_code == 200
    assert cleared.json()["username"] is None
    assert cleared.json()["has_password"] is False
    assert cleared.json()["credential_source"] == "none"
    assert "password" not in fake.string_data(repo_id)

    deleted = client.delete(f"/api/v1/repositories/{repo_id}", headers=headers)
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/repositories/{repo_id}", headers=headers).status_code == 404


def test_ssh_repository_hides_private_key() -> None:
    client, _app, fake, headers, _checker = _setup()

    created = client.post(
        "/api/v1/repositories", headers=headers, json={"url": SSH_URL, "ssh_private_key": SSH_KEY}
    )

    assert created.status_code == 201
    body = created.json()
    assert body["has_ssh_private_key"] is True
    assert body["has_password"] is False
    assert "ssh_private_key" not in body
    assert SSH_KEY not in created.text
    assert fake.string_data(body["id"])["sshPrivateKey"] == SSH_KEY


def test_repo_credentials_resolve_for_repository_and_check() -> None:
    client, _app, _fake, headers, checker = _setup()

    credential = client.post(
        "/api/v1/repo-credentials",
        headers=headers,
        json={
            "name": "Team creds",
            "url": "https://gitlab.example.com/team/",
            "username": "oauth2",
            "password": "shared-secret",
        },
    )
    assert credential.status_code == 201
    credential_body = credential.json()
    credential_id = credential_body["id"]
    assert credential_id.startswith("repo-creds-")
    assert credential_body == {
        "id": credential_id,
        "name": "Team creds",
        "url": "https://gitlab.example.com/team/",
        "username": "oauth2",
        "has_password": True,
        "has_ssh_private_key": False,
    }
    assert "shared-secret" not in credential.text

    listed = client.get("/api/v1/repo-credentials", headers=headers)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [credential_id]
    assert "shared-secret" not in listed.text

    repository = client.post("/api/v1/repositories", headers=headers, json={"url": REPO_URL})
    assert repository.status_code == 201
    repository_body = repository.json()
    assert repository_body["credential_source"] == "template"
    assert repository_body["credential_template"] == credential_id
    assert repository_body["has_password"] is False
    repository_id = repository_body["id"]

    check = client.get(f"/api/v1/repositories/{repository_id}/check", headers=headers)
    assert check.status_code == 200
    assert check.headers["cache-control"] == "no-store"
    assert check.json() == {
        "ok": True,
        "branch": "main",
        "commit_sha": "3f2c1a9",
        "commit_message": "Fix deploy pipeline",
        "author": "Jane Doe",
        "committed_at": "2026-12-20T14:32:10+00:00",
        "error": None,
    }
    _record, passed_credentials = checker.calls[0]
    assert passed_credentials.source == "template"
    assert passed_credentials.template_id == credential_id
    assert passed_credentials.password == "shared-secret"

    updated = client.patch(
        f"/api/v1/repo-credentials/{credential_id}",
        headers=headers,
        json={"url": "https://gitlab.example.com/org/"},
    )
    assert updated.status_code == 200
    assert updated.json()["url"] == "https://gitlab.example.com/org/"
    assert updated.json()["has_password"] is True

    invalid_update = client.patch(
        f"/api/v1/repo-credentials/{credential_id}",
        headers=headers,
        json={"clear_credentials": True},
    )
    assert invalid_update.status_code == 400
    assert "username and password are required" in invalid_update.json()["detail"]

    deleted = client.delete(f"/api/v1/repo-credentials/{credential_id}", headers=headers)
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/repo-credentials/{credential_id}", headers=headers).status_code == 404


def test_check_returns_git_error_payload() -> None:
    checker = StubCheckService(
        RepositoryCheckResult(ok=False, error="Could not resolve HEAD: fatal: Authentication failed")
    )
    client, _app, _fake, headers, _checker = _setup(checker)
    repository_id = client.post(
        "/api/v1/repositories", headers=headers, json={"url": REPO_URL}
    ).json()["id"]

    response = client.get(f"/api/v1/repositories/{repository_id}/check", headers=headers)

    assert response.status_code == 200
    assert response.json() == {
        "ok": False,
        "branch": None,
        "commit_sha": None,
        "commit_message": None,
        "author": None,
        "committed_at": None,
        "error": "Could not resolve HEAD: fatal: Authentication failed",
    }


def test_unknown_repository_and_credential_ids_return_404() -> None:
    client, _app, _fake, headers, _checker = _setup()

    assert client.get("/api/v1/repositories/repo-missing", headers=headers).status_code == 404
    assert client.get("/api/v1/repositories/repo-missing/check", headers=headers).status_code == 404
    assert client.patch("/api/v1/repositories/repo-missing", headers=headers, json={}).status_code == 404
    assert client.delete("/api/v1/repositories/repo-missing", headers=headers).status_code == 404
    assert client.get("/api/v1/repo-credentials/repo-creds-missing", headers=headers).status_code == 404
    assert client.patch("/api/v1/repo-credentials/repo-creds-missing", headers=headers, json={}).status_code == 404
    assert client.delete("/api/v1/repo-credentials/repo-creds-missing", headers=headers).status_code == 404


def test_repository_validation_errors() -> None:
    client, _app, _fake, headers, _checker = _setup()

    assert client.post(
        "/api/v1/repositories", headers=headers, json={"url": "file:///tmp/repo"}
    ).status_code == 422
    assert client.post(
        "/api/v1/repositories",
        headers=headers,
        json={"url": "https://user:pass@gitlab.example.com/team/pipelines.git"},
    ).status_code == 422
    assert client.post(
        "/api/v1/repo-credentials", headers=headers, json={"url": "https://gitlab.example.com/team/"}
    ).status_code == 422

    repository_id = client.post(
        "/api/v1/repositories", headers=headers, json={"url": REPO_URL}
    ).json()["id"]
    password_only = client.patch(
        f"/api/v1/repositories/{repository_id}", headers=headers, json={"password": "secret"}
    )
    assert password_only.status_code == 400
    assert "username is required when password is set" in password_only.json()["detail"]


def test_kubernetes_error_maps_to_502() -> None:
    client, _app, fake, headers, _checker = _setup()
    fake.list_error = ApiException(status=403, reason="Forbidden")

    response = client.get("/api/v1/repositories", headers=headers)

    assert response.status_code == 502
    assert "HTTP 403: Forbidden" in response.json()["detail"]


def test_repository_routes_require_authentication() -> None:
    client, _app, _fake, _headers, _checker = _setup()

    assert client.get("/api/v1/repositories").status_code == 401
    assert client.get("/api/v1/repo-credentials").status_code == 401


def test_viewer_session_can_list_and_check_but_not_mutate() -> None:
    client, app, _fake, headers, checker = _setup()
    repository_id = client.post(
        "/api/v1/repositories", headers=headers, json={"url": REPO_URL}
    ).json()["id"]

    _use_session(client, app, can_write=False)
    assert client.get("/api/v1/repositories").status_code == 200
    assert client.get(f"/api/v1/repositories/{repository_id}/check").status_code == 200
    assert len(checker.calls) == 1

    create = client.post("/api/v1/repositories", json={"url": REPO_URL}, headers=ORIGIN)
    assert create.status_code == 403
    assert create.json() == {"detail": "write_forbidden"}
    assert client.patch(
        f"/api/v1/repositories/{repository_id}", json={"ref": "main"}, headers=ORIGIN
    ).status_code == 403
    assert client.delete(f"/api/v1/repositories/{repository_id}", headers=ORIGIN).status_code == 403
    assert client.post(
        "/api/v1/repo-credentials",
        json={"url": "https://gitlab.example.com/team/", "username": "oauth2", "password": "x"},
        headers=ORIGIN,
    ).status_code == 403


def test_writer_session_can_mutate_with_same_origin() -> None:
    client, app, _fake, _headers, _checker = _setup()
    _use_session(client, app, can_write=True)

    created = client.post("/api/v1/repositories", json={"url": REPO_URL}, headers=ORIGIN)

    assert created.status_code == 201
    assert client.post("/api/v1/repositories", json={"url": REPO_URL}).status_code == 403
