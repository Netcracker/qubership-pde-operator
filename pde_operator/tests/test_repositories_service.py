import base64
import logging

import pytest
from k8s_fakes import FakeCoreV1Api
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from pydantic import ValidationError
from urllib3.exceptions import HTTPError as Urllib3HTTPError

from pde_operator.config import Settings
from pde_operator.schemas.repositories import (
    CreateRepositoryCredentialRequest,
    CreateRepositoryRequest,
    UpdateRepositoryCredentialRequest,
    UpdateRepositoryRequest,
)
from pde_operator.services.repository_service import (
    CREDENTIAL_TEMPLATE_SECRET_TYPE,
    REPOSITORY_SECRET_TYPE,
    SECRET_TYPE_LABEL,
    RepositoryConflictError,
    RepositoryK8sError,
    RepositoryNotFoundError,
    RepositoryRecord,
    RepositoryService,
    RepositoryValidationError,
    resolve_credentials,
)
from pde_operator.utils.git_url_utils import normalize_ref

REPO_URL = "https://gitlab.example.com/team/pipelines.git"
SSH_URL = "git@gitlab.example.com:team/pipelines.git"
SSH_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----"


def _service(fake: FakeCoreV1Api) -> RepositoryService:
    return RepositoryService(Settings(k8s_job_creation_enabled=False), core_api=fake)


def test_resolve_credentials_prefers_own_fields() -> None:
    repo = RepositoryRecord(id="repo-1", url=REPO_URL, username="oauth2", password="own")
    templates = [
        RepositoryRecord(
            id="repo-creds-1", url="https://gitlab.example.com/team/", username="t", password="shared"
        )
    ]

    resolved = resolve_credentials(repo, templates)

    assert resolved.source == "own"
    assert resolved.username == "oauth2"
    assert resolved.password == "own"
    assert resolved.template_id is None


def test_resolve_credentials_uses_longest_matching_template_prefix() -> None:
    repo = RepositoryRecord(id="repo-1", url=REPO_URL)
    templates = [
        RepositoryRecord(
            id="repo-creds-host", url="https://gitlab.example.com/", username="host", password="p1"
        ),
        RepositoryRecord(
            id="repo-creds-team", url="https://gitlab.example.com/team/", username="team", password="p2"
        ),
    ]

    resolved = resolve_credentials(repo, templates)

    assert resolved.source == "template"
    assert resolved.template_id == "repo-creds-team"
    assert resolved.username == "team"
    assert resolved.password == "p2"


def test_resolve_credentials_matches_url_prefix_literally() -> None:
    repo = RepositoryRecord(id="repo-1", url=REPO_URL)
    templates = [
        RepositoryRecord(
            id="repo-creds-ssh", url="git@gitlab.example.com:team/", ssh_private_key=SSH_KEY
        )
    ]

    resolved = resolve_credentials(repo, templates)

    assert resolved.source == "none"
    assert resolved.template_id is None


def test_resolve_credentials_ignores_templates_without_credentials() -> None:
    repo = RepositoryRecord(id="repo-1", url=REPO_URL)
    templates = [RepositoryRecord(id="repo-creds-empty", url="https://gitlab.example.com/")]

    resolved = resolve_credentials(repo, templates)

    assert resolved.source == "none"


def test_list_repositories_resolves_template_credentials_and_skips_own_when_present() -> None:
    fake = FakeCoreV1Api()
    fake.add_secret(
        "repo-creds-team",
        secret_type=CREDENTIAL_TEMPLATE_SECRET_TYPE,
        string_data={"url": "https://gitlab.example.com/team/", "username": "oauth2", "password": "shared"},
    )
    fake.add_secret("repo-public", secret_type=REPOSITORY_SECRET_TYPE, string_data={"url": REPO_URL})
    fake.add_secret(
        "repo-own",
        secret_type=REPOSITORY_SECRET_TYPE,
        string_data={"url": REPO_URL, "username": "own", "password": "own-secret"},
    )

    views = {record.id: (record, resolved) for record, resolved in _service(fake).list_repositories()}

    assert set(views) == {"repo-public", "repo-own"}
    _record, resolved_public = views["repo-public"]
    assert resolved_public.source == "template"
    assert resolved_public.template_id == "repo-creds-team"
    _record, resolved_own = views["repo-own"]
    assert resolved_own.source == "own"
    assert resolved_own.password == "own-secret"


def test_list_repositories_skips_invalid_secrets_and_logs_once(caplog: pytest.LogCaptureFixture) -> None:
    fake = FakeCoreV1Api()
    fake.add_secret("repo-valid", secret_type=REPOSITORY_SECRET_TYPE, string_data={"url": REPO_URL})
    fake.add_secret("repo-broken", secret_type=REPOSITORY_SECRET_TYPE, string_data={"ref": "main"})

    with caplog.at_level(logging.WARNING):
        views = _service(fake).list_repositories()

    assert [record.id for record, _resolved in views] == ["repo-valid"]
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "Skipping 1 invalid repository secret(s)" in warnings[0].getMessage()
    assert "repo-broken" in warnings[0].getMessage()


def test_get_repository_rejects_secret_without_repository_label() -> None:
    fake = FakeCoreV1Api()
    fake.add_secret("not-a-repo", secret_type=None, string_data={"url": REPO_URL})

    with pytest.raises(RepositoryNotFoundError):
        _service(fake).get_repository("not-a-repo")


def test_get_repository_rejects_credential_template_as_repository() -> None:
    fake = FakeCoreV1Api()
    fake.add_secret(
        "repo-creds-1",
        secret_type=CREDENTIAL_TEMPLATE_SECRET_TYPE,
        string_data={"url": "https://gitlab.example.com/team/", "username": "oauth2", "password": "x"},
    )

    with pytest.raises(RepositoryNotFoundError):
        _service(fake).get_repository("repo-creds-1")


def test_get_repository_rejects_invalid_secret_encoding() -> None:
    fake = FakeCoreV1Api()
    fake.add_secret("repo-bad", secret_type=REPOSITORY_SECRET_TYPE, string_data={"url": "https://example.com/repo.git"})
    fake.secrets["repo-bad"].data["url"] = "/w=="

    with pytest.raises(RepositoryValidationError, match="not valid base64-encoded UTF-8"):
        _service(fake).get_repository("repo-bad")


def test_create_repository_does_not_write_when_template_lookup_fails() -> None:
    fake = FakeCoreV1Api()
    fake.list_error = ApiException(status=500, reason="Internal Server Error")

    with pytest.raises(RepositoryK8sError):
        _service(fake).create_repository(CreateRepositoryRequest(url=REPO_URL))

    assert fake.secrets == {}


def test_update_repository_does_not_write_when_template_lookup_fails() -> None:
    fake = FakeCoreV1Api()
    service = _service(fake)
    record, _ = service.create_repository(CreateRepositoryRequest(url=REPO_URL))
    fake.list_error = ApiException(status=500, reason="Internal Server Error")

    with pytest.raises(RepositoryK8sError):
        service.update_repository(record.id, UpdateRepositoryRequest(ref="main"))

    assert fake.string_data(record.id) == {"url": REPO_URL}


def test_create_repository_generates_name_and_retries_conflicts() -> None:
    fake = FakeCoreV1Api()
    fake.conflicts_remaining = 2

    record, resolved = _service(fake).create_repository(
        CreateRepositoryRequest(
            name=" Team ",
            url=REPO_URL,
            ref="refs/heads/release/2.1",
            username="oauth2",
            password="secret",
        )
    )

    assert fake.create_calls == 3
    prefix, _, suffix = record.id.partition("-")
    assert prefix == "repo"
    assert suffix.isdigit()
    assert 0 <= int(suffix) < 2**32
    assert record.ref == "release/2.1"
    assert record.name == "Team"
    assert resolved.source == "own"
    secret = fake.secrets[record.id]
    assert (secret.metadata.labels or {})[SECRET_TYPE_LABEL] == REPOSITORY_SECRET_TYPE
    assert fake.string_data(record.id) == {
        "name": "Team",
        "url": REPO_URL,
        "ref": "release/2.1",
        "username": "oauth2",
        "password": "secret",
    }


def test_create_repository_omits_empty_optional_fields() -> None:
    fake = FakeCoreV1Api()

    record, resolved = _service(fake).create_repository(CreateRepositoryRequest(url=REPO_URL))

    assert fake.string_data(record.id) == {"url": REPO_URL}
    assert resolved.source == "none"


def test_create_repository_raises_after_name_conflicts_exhaust_attempts() -> None:
    fake = FakeCoreV1Api()
    fake.conflicts_remaining = 100

    with pytest.raises(RepositoryConflictError):
        _service(fake).create_repository(CreateRepositoryRequest(url=REPO_URL))
    assert fake.create_calls == 5


def test_update_repository_keeps_unchanged_credentials_and_clears_fields() -> None:
    fake = FakeCoreV1Api()
    service = _service(fake)
    record, _ = service.create_repository(
        CreateRepositoryRequest(name="Team", url=REPO_URL, ref="main", username="oauth2", password="secret")
    )

    updated, resolved = service.update_repository(record.id, UpdateRepositoryRequest(ref="release/2.1"))
    assert updated.ref == "release/2.1"
    assert updated.name == "Team"
    assert updated.username == "oauth2"
    assert updated.password == "secret"
    assert resolved.source == "own"

    cleared, resolved_cleared = service.update_repository(record.id, UpdateRepositoryRequest(name="", ref=""))
    assert cleared.name is None
    assert cleared.ref is None
    assert cleared.password == "secret"
    assert resolved_cleared.source == "own"
    assert "name" not in fake.string_data(record.id)
    assert "ref" not in fake.string_data(record.id)


def test_update_repository_preserves_metadata_and_unknown_data_keys() -> None:
    fake = FakeCoreV1Api()
    fake.add_secret("repo-1", secret_type=REPOSITORY_SECRET_TYPE, string_data={"url": REPO_URL, "ref": "main"})
    secret = fake.secrets["repo-1"]
    secret.metadata.annotations = {"meta.helm.sh/release-name": "pde-operator"}
    secret.metadata.owner_references = [
        client.V1OwnerReference(api_version="v1", kind="ConfigMap", name="owner", uid="uid-1")
    ]
    secret.metadata.finalizers = ["pde.example/cleanup"]
    secret.data["ca.crt"] = base64.b64encode(b"cert").decode("ascii")

    updated, _resolved = _service(fake).update_repository("repo-1", UpdateRepositoryRequest(ref="release/2.1"))

    assert updated.ref == "release/2.1"
    stored = fake.secrets["repo-1"]
    assert stored.metadata.annotations == {"meta.helm.sh/release-name": "pde-operator"}
    assert [ref.name for ref in stored.metadata.owner_references or []] == ["owner"]
    assert stored.metadata.finalizers == ["pde.example/cleanup"]
    assert base64.b64decode(stored.data["ca.crt"]) == b"cert"
    assert base64.b64decode(stored.data["ref"]) == b"release/2.1"


def test_update_repository_switches_https_credentials_to_ssh_key() -> None:
    fake = FakeCoreV1Api()
    service = _service(fake)
    record, _ = service.create_repository(
        CreateRepositoryRequest(url=REPO_URL, username="oauth2", password="secret")
    )

    updated, resolved = service.update_repository(
        record.id, UpdateRepositoryRequest(url=SSH_URL, ssh_private_key=SSH_KEY)
    )

    assert updated.url == SSH_URL
    assert updated.username is None
    assert updated.password is None
    assert updated.ssh_private_key == SSH_KEY
    assert resolved.source == "own"
    assert fake.string_data(record.id) == {"url": SSH_URL, "sshPrivateKey": SSH_KEY}


def test_update_repository_clear_credentials_removes_all_auth_fields() -> None:
    fake = FakeCoreV1Api()
    service = _service(fake)
    record, _ = service.create_repository(
        CreateRepositoryRequest(url=REPO_URL, username="oauth2", password="secret")
    )

    updated, resolved = service.update_repository(record.id, UpdateRepositoryRequest(clear_credentials=True))

    assert updated.username is None
    assert updated.password is None
    assert resolved.source == "none"
    assert fake.string_data(record.id) == {"url": REPO_URL}


def test_update_repository_rejects_password_without_username() -> None:
    fake = FakeCoreV1Api()
    service = _service(fake)
    record, _ = service.create_repository(CreateRepositoryRequest(url=REPO_URL))

    with pytest.raises(RepositoryValidationError, match="username is required when password is set"):
        service.update_repository(record.id, UpdateRepositoryRequest(password="secret"))


def test_update_repository_rejects_ssh_key_for_https_url() -> None:
    fake = FakeCoreV1Api()
    service = _service(fake)
    record, _ = service.create_repository(CreateRepositoryRequest(url=REPO_URL))

    with pytest.raises(RepositoryValidationError, match="HTTP\\(S\\) URLs use username and password"):
        service.update_repository(record.id, UpdateRepositoryRequest(ssh_private_key=SSH_KEY))


def test_delete_repository_requires_label_and_removes_secret() -> None:
    fake = FakeCoreV1Api()
    fake.add_secret("plain-secret", secret_type=None, string_data={"url": REPO_URL})
    fake.add_secret("repo-1", secret_type=REPOSITORY_SECRET_TYPE, string_data={"url": REPO_URL})
    service = _service(fake)

    with pytest.raises(RepositoryNotFoundError):
        service.delete_repository("plain-secret")
    assert "plain-secret" in fake.secrets

    service.delete_repository("repo-1")
    assert "repo-1" not in fake.secrets
    with pytest.raises(RepositoryNotFoundError):
        service.delete_repository("repo-1")


def test_credential_template_crud() -> None:
    fake = FakeCoreV1Api()
    service = _service(fake)

    created = service.create_credential_template(
        CreateRepositoryCredentialRequest(
            name=" GitLab team ", url="https://gitlab.example.com/team/", username="oauth2", password="shared"
        )
    )
    assert created.id.startswith("repo-creds-")
    assert created.name == "GitLab team"
    assert fake.string_data(created.id) == {
        "name": "GitLab team",
        "url": "https://gitlab.example.com/team/",
        "username": "oauth2",
        "password": "shared",
    }
    assert (fake.secrets[created.id].metadata.labels or {})[SECRET_TYPE_LABEL] == CREDENTIAL_TEMPLATE_SECRET_TYPE

    updated = service.update_credential_template(
        created.id, UpdateRepositoryCredentialRequest(url="https://gitlab.example.com/org/")
    )
    assert updated.url == "https://gitlab.example.com/org/"
    assert updated.name == "GitLab team"
    assert updated.password == "shared"

    with pytest.raises(RepositoryValidationError, match="username and password are required"):
        service.update_credential_template(created.id, UpdateRepositoryCredentialRequest(clear_credentials=True))

    listed = service.list_credential_template_records()
    assert [template.id for template in listed] == [created.id]

    service.delete_credential_template(created.id)
    assert fake.secrets == {}
    with pytest.raises(RepositoryNotFoundError):
        service.get_credential_template(created.id)


def test_list_maps_kubernetes_errors() -> None:
    fake = FakeCoreV1Api()
    fake.list_error = ApiException(status=403, reason="Forbidden")

    with pytest.raises(RepositoryK8sError, match="HTTP 403: Forbidden") as exc_info:
        _service(fake).list_repositories()
    assert "pde-system" in str(exc_info.value)


def test_list_maps_transport_errors() -> None:
    fake = FakeCoreV1Api()
    fake.list_error = Urllib3HTTPError("connection refused")

    with pytest.raises(RepositoryK8sError, match="HTTPError: connection refused"):
        _service(fake).list_repositories()


def test_missing_kubernetes_config_maps_to_service_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail() -> None:
        raise config.ConfigException("no configuration found")

    monkeypatch.setattr(config, "load_incluster_config", fail)
    monkeypatch.setattr(config, "load_kube_config", fail)

    with pytest.raises(RepositoryK8sError, match="Kubernetes config is not available"):
        RepositoryService(Settings(k8s_job_creation_enabled=False)).list_repositories()


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("file:///tmp/repo", "url must use"),
        ("https://user:pass@gitlab.example.com/team/repo.git", "embed credentials"),
        ("https://gitlab.example.com", "include a repository path"),
        ("not-a-url", "url must use"),
        ("--upload-pack=sh@host:path", "must not start"),
        ("-oProxyCommand=x@y:z", "must not start"),
    ],
)
def test_create_repository_validates_url(url: str, expected: str) -> None:
    with pytest.raises(ValidationError, match=expected):
        CreateRepositoryRequest(url=url)


def test_create_repository_validates_credential_combinations() -> None:
    with pytest.raises(ValidationError, match="SSH URLs use ssh_private_key"):
        CreateRepositoryRequest(url=SSH_URL, username="oauth2", password="secret")
    with pytest.raises(ValidationError, match="HTTP\\(S\\) URLs use username and password"):
        CreateRepositoryRequest(url=REPO_URL, ssh_private_key=SSH_KEY)
    with pytest.raises(ValidationError, match="password is required when username is set"):
        CreateRepositoryRequest(url=REPO_URL, username="oauth2")
    with pytest.raises(ValidationError, match="username is required when password is set"):
        CreateRepositoryRequest(url=REPO_URL, password="secret")


def test_credential_template_requires_credentials_and_allows_host_prefix() -> None:
    with pytest.raises(ValidationError, match="username and password are required"):
        CreateRepositoryCredentialRequest(url="https://gitlab.example.com/team/")

    request = CreateRepositoryCredentialRequest(
        url="https://gitlab.example.com", username="oauth2", password="shared"
    )
    assert request.url == "https://gitlab.example.com"


def test_update_request_rejects_conflicting_credential_fields() -> None:
    with pytest.raises(ValidationError, match="cannot be combined"):
        UpdateRepositoryRequest(clear_credentials=True, password="secret")
    with pytest.raises(ValidationError, match="not both"):
        UpdateRepositoryRequest(password="secret", ssh_private_key=SSH_KEY)
    with pytest.raises(ValidationError, match="cannot be combined with ssh_private_key"):
        UpdateRepositoryRequest(username="oauth2", ssh_private_key=SSH_KEY)


def test_normalize_ref_strips_heads_prefix() -> None:
    assert normalize_ref(" refs/heads/release/2.1 ") == "release/2.1"
    assert normalize_ref("main") == "main"
    assert normalize_ref("") is None
    with pytest.raises(ValueError, match="ref must name a branch"):
        normalize_ref("refs/heads/")
    with pytest.raises(ValueError, match="without whitespace"):
        normalize_ref("release branch")
