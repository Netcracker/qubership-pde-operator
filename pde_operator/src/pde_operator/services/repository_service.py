from __future__ import annotations

import base64
import logging
import secrets
from dataclasses import dataclass, replace

from kubernetes import client, config
from kubernetes.client import CoreV1Api
from kubernetes.client.exceptions import ApiException
from urllib3.exceptions import HTTPError as Urllib3HTTPError

from pde_operator.config import Settings
from pde_operator.schemas.repositories import (
    CreateRepositoryCredentialRequest,
    CreateRepositoryRequest,
    CredentialSource,
    UpdateRepositoryCredentialRequest,
    UpdateRepositoryRequest,
    strip_optional_text,
)
from pde_operator.utils.git_url_utils import normalize_ref, validate_credential_fields

logger = logging.getLogger(__name__)

SECRET_TYPE_LABEL = "pde.secret-type"
REPOSITORY_SECRET_TYPE = "repository"
CREDENTIAL_TEMPLATE_SECRET_TYPE = "repo-creds"

_NAME_ATTEMPTS = 5
_SECRET_DATA_KEYS = ("name", "url", "ref", "username", "password", "sshPrivateKey")


class RepositoryError(Exception):
    status_code = 500


class RepositoryNotFoundError(RepositoryError, LookupError):
    status_code = 404

    def __init__(self, secret_name: str, *, resource: str) -> None:
        self.secret_name = secret_name
        self.resource = resource
        super().__init__(f"{resource} '{secret_name}' not found")


class RepositoryValidationError(RepositoryError, ValueError):
    status_code = 400


class RepositoryConflictError(RepositoryError):
    status_code = 409


class RepositoryK8sError(RepositoryError, RuntimeError):
    status_code = 502


@dataclass(frozen=True)
class RepositoryRecord:
    id: str
    url: str
    ref: str | None = None
    name: str | None = None
    username: str | None = None
    password: str | None = None
    ssh_private_key: str | None = None

    @property
    def has_credentials(self) -> bool:
        return bool(self.username or self.password or self.ssh_private_key)


@dataclass(frozen=True)
class ResolvedCredentials:
    username: str | None = None
    password: str | None = None
    ssh_private_key: str | None = None
    source: CredentialSource = "none"
    template_id: str | None = None


@dataclass(frozen=True)
class _EntityKind:
    secret_type: str
    name_prefix: str
    resource: str
    accepts_ref: bool
    require_credentials: bool


_REPOSITORY_KIND = _EntityKind(
    secret_type=REPOSITORY_SECRET_TYPE,
    name_prefix="repo",
    resource="Repository",
    accepts_ref=True,
    require_credentials=False,
)
_CREDENTIAL_KIND = _EntityKind(
    secret_type=CREDENTIAL_TEMPLATE_SECRET_TYPE,
    name_prefix="repo-creds",
    resource="Credential template",
    accepts_ref=False,
    require_credentials=True,
)


def resolve_credentials(
    repository: RepositoryRecord,
    templates: list[RepositoryRecord],
) -> ResolvedCredentials:
    if repository.has_credentials:
        return ResolvedCredentials(
            username=repository.username,
            password=repository.password,
            ssh_private_key=repository.ssh_private_key,
            source="own",
        )
    matches = [template for template in templates if repository.url.startswith(template.url) and template.has_credentials]
    if not matches:
        return ResolvedCredentials()
    template = max(matches, key=lambda candidate: (len(candidate.url), candidate.id))
    return ResolvedCredentials(
        username=template.username,
        password=template.password,
        ssh_private_key=template.ssh_private_key,
        source="template",
        template_id=template.id,
    )


class RepositoryService:
    """Reads and writes connected git repository Secrets through the Kubernetes API.

    Credentials never leave the service in plain text through the HTTP layer; this class returns full records
    for internal consumers such as the commit check. All methods block and are meant to be called through
    ``asyncio.to_thread`` from async routes.
    """

    def __init__(self, settings: Settings, core_api: CoreV1Api | None = None) -> None:
        self._settings = settings
        self._core_api = core_api

    @property
    def _namespace(self) -> str:
        return self._settings.k8s_namespace

    def _api(self) -> CoreV1Api:
        if self._core_api is None:
            try:
                config.load_incluster_config()
            except config.ConfigException:
                try:
                    config.load_kube_config()
                except config.ConfigException as exc:
                    raise RepositoryK8sError(f"Kubernetes config is not available: {exc}") from exc
            self._core_api = client.CoreV1Api()
        return self._core_api

    def list_repositories(self) -> list[tuple[RepositoryRecord, ResolvedCredentials]]:
        secrets = self._list_secrets((REPOSITORY_SECRET_TYPE, CREDENTIAL_TEMPLATE_SECRET_TYPE))
        template_secrets = [secret for secret in secrets if _secret_type(secret) == CREDENTIAL_TEMPLATE_SECRET_TYPE]
        repository_secrets = [secret for secret in secrets if _secret_type(secret) == REPOSITORY_SECRET_TYPE]
        templates = self._parse_all(template_secrets, _CREDENTIAL_KIND)
        records = self._parse_all(repository_secrets, _REPOSITORY_KIND)
        return [(record, resolve_credentials(record, templates)) for record in records]

    def get_repository(self, repository_id: str) -> tuple[RepositoryRecord, ResolvedCredentials]:
        record = self._get_entity(_REPOSITORY_KIND, repository_id)
        return record, self._resolve_for(record)

    def create_repository(self, request: CreateRepositoryRequest) -> tuple[RepositoryRecord, ResolvedCredentials]:
        candidate = RepositoryRecord(
            id="",
            url=request.url,
            ref=request.ref,
            name=request.name,
            username=request.username,
            password=request.password,
            ssh_private_key=request.ssh_private_key,
        )
        resolved = self._resolve_for(candidate)
        return self._create_entity(_REPOSITORY_KIND, candidate), resolved

    def update_repository(
        self, repository_id: str, request: UpdateRepositoryRequest
    ) -> tuple[RepositoryRecord, ResolvedCredentials]:
        secret, record = self._prepare_update(_REPOSITORY_KIND, repository_id, request)
        resolved = self._resolve_for(record)
        self._replace_labeled_secret(secret, secret_name=repository_id, string_data=_entity_string_data(record, _REPOSITORY_KIND))
        return record, resolved

    def delete_repository(self, repository_id: str) -> None:
        self._delete_entity(_REPOSITORY_KIND, repository_id)

    def list_credential_template_records(self) -> list[RepositoryRecord]:
        return self._parse_all(self._list_secrets(CREDENTIAL_TEMPLATE_SECRET_TYPE), _CREDENTIAL_KIND)

    def create_credential_template(self, request: CreateRepositoryCredentialRequest) -> RepositoryRecord:
        candidate = RepositoryRecord(
            id="",
            url=request.url,
            name=request.name,
            username=request.username,
            password=request.password,
            ssh_private_key=request.ssh_private_key,
        )
        return self._create_entity(_CREDENTIAL_KIND, candidate)

    def get_credential_template(self, credential_id: str) -> RepositoryRecord:
        return self._get_entity(_CREDENTIAL_KIND, credential_id)

    def update_credential_template(
        self, credential_id: str, request: UpdateRepositoryCredentialRequest
    ) -> RepositoryRecord:
        secret, record = self._prepare_update(_CREDENTIAL_KIND, credential_id, request)
        self._replace_labeled_secret(secret, secret_name=credential_id, string_data=_entity_string_data(record, _CREDENTIAL_KIND))
        return record

    def delete_credential_template(self, credential_id: str) -> None:
        self._delete_entity(_CREDENTIAL_KIND, credential_id)

    def _resolve_for(self, record: RepositoryRecord) -> ResolvedCredentials:
        templates = [] if record.has_credentials else self.list_credential_template_records()
        return resolve_credentials(record, templates)

    def _get_entity(self, kind: _EntityKind, entity_id: str) -> RepositoryRecord:
        secret = self._read_secret(entity_id, kind.secret_type, kind.resource)
        return self._parse_entity(secret, kind)

    def _create_entity(self, kind: _EntityKind, record: RepositoryRecord) -> RepositoryRecord:
        secret_name = self._create_labeled_secret(
            prefix=kind.name_prefix,
            secret_type=kind.secret_type,
            string_data=_entity_string_data(record, kind),
        )
        return replace(record, id=secret_name)

    def _prepare_update(
        self,
        kind: _EntityKind,
        entity_id: str,
        request: UpdateRepositoryRequest | UpdateRepositoryCredentialRequest,
    ) -> tuple[client.V1Secret, RepositoryRecord]:
        secret = self._read_secret(entity_id, kind.secret_type, kind.resource)
        current = self._parse_entity(secret, kind)
        fields = request.model_fields_set
        url = request.url if request.url is not None else current.url
        ref = current.ref
        if kind.accepts_ref and "ref" in fields:
            ref = getattr(request, "ref", None)
        name = request.name if "name" in fields else current.name
        username, password, ssh_private_key = _merge_credentials(
            current_username=current.username,
            current_password=current.password,
            current_ssh_private_key=current.ssh_private_key,
            username=request.username,
            password=request.password,
            ssh_private_key=request.ssh_private_key,
            clear=request.clear_credentials,
        )
        try:
            validate_credential_fields(
                url=url,
                username=username,
                password=password,
                ssh_private_key=ssh_private_key,
                require_credentials=kind.require_credentials,
            )
        except ValueError as exc:
            raise RepositoryValidationError(str(exc)) from exc
        record = RepositoryRecord(
            id=entity_id,
            url=url,
            ref=ref,
            name=name,
            username=username,
            password=password,
            ssh_private_key=ssh_private_key,
        )
        return secret, record

    def _delete_entity(self, kind: _EntityKind, entity_id: str) -> None:
        self._delete_labeled_secret(entity_id, kind.secret_type, kind.resource)

    def _list_secrets(self, secret_types: str | tuple[str, ...]) -> list[client.V1Secret]:
        if isinstance(secret_types, str):
            selector = f"{SECRET_TYPE_LABEL}={secret_types}"
        else:
            selector = f"{SECRET_TYPE_LABEL} in ({','.join(secret_types)})"
        try:
            result = self._api().list_namespaced_secret(namespace=self._namespace, label_selector=selector,)
        except (ApiException, Urllib3HTTPError) as exc:
            raise RepositoryK8sError(f"Failed to list repository secrets in namespace '{self._namespace}' ({_api_error_message(exc)})") from exc
        return list(result.items or [])

    def _read_secret(self, secret_name: str, secret_type: str, resource: str) -> client.V1Secret:
        try:
            secret = self._api().read_namespaced_secret(name=secret_name, namespace=self._namespace)
        except (ApiException, Urllib3HTTPError) as exc:
            if _api_status(exc) == 404:
                raise RepositoryNotFoundError(secret_name, resource=resource) from exc
            raise RepositoryK8sError(f"Failed to read {resource.lower()} '{secret_name}' in namespace '{self._namespace}' ({_api_error_message(exc)})") from exc
        if _secret_type(secret) != secret_type:
            raise RepositoryNotFoundError(secret_name, resource=resource)
        return secret

    def _create_labeled_secret(self, *, prefix: str, secret_type: str, string_data: dict[str, str]) -> str:
        for _ in range(_NAME_ATTEMPTS):
            secret_name = f"{prefix}-{secrets.randbelow(2**32)}"
            body = client.V1Secret(
                api_version="v1",
                kind="Secret",
                metadata=client.V1ObjectMeta(
                    name=secret_name,
                    namespace=self._namespace,
                    labels={SECRET_TYPE_LABEL: secret_type},
                ),
                string_data=string_data,
            )
            try:
                created = self._api().create_namespaced_secret(namespace=self._namespace, body=body)
            except (ApiException, Urllib3HTTPError) as exc:
                if _api_status(exc) == 409:
                    continue
                raise RepositoryK8sError(f"Failed to create {secret_type} secret '{secret_name}' in namespace '{self._namespace}' ({_api_error_message(exc)})") from exc
            created_name = created.metadata.name if created and created.metadata else None
            return created_name or secret_name
        raise RepositoryConflictError(f"Could not allocate a unique name for a {secret_type} secret after {_NAME_ATTEMPTS} attempts")

    def _replace_labeled_secret(
        self, secret: client.V1Secret, *, secret_name: str, string_data: dict[str, str]
    ) -> None:
        metadata = secret.metadata or client.V1ObjectMeta()
        preserved_data = {
            key: value
            for key, value in (secret.data or {}).items()
            if key not in _SECRET_DATA_KEYS
        }
        annotations = dict(metadata.annotations) if metadata.annotations else None
        owner_references = list(metadata.owner_references) if metadata.owner_references else None
        finalizers = list(metadata.finalizers) if metadata.finalizers else None
        body = client.V1Secret(
            api_version="v1",
            kind="Secret",
            type=secret.type or "Opaque",
            immutable=secret.immutable,
            metadata=client.V1ObjectMeta(
                name=secret_name,
                namespace=self._namespace,
                labels=dict(metadata.labels or {}),
                annotations=annotations,
                owner_references=owner_references,
                finalizers=finalizers,
                resource_version=metadata.resource_version,
            ),
            data=preserved_data or None,
            string_data=string_data,
        )
        try:
            self._api().replace_namespaced_secret(name=secret_name, namespace=self._namespace, body=body)
        except (ApiException, Urllib3HTTPError) as exc:
            if _api_status(exc) == 404:
                raise RepositoryNotFoundError(secret_name, resource="Secret") from exc
            if _api_status(exc) == 409:
                raise RepositoryConflictError(f"Secret '{secret_name}' changed while it was being updated; retry the request") from exc
            raise RepositoryK8sError(f"Failed to update secret '{secret_name}' in namespace '{self._namespace}' ({_api_error_message(exc)})") from exc

    def _delete_labeled_secret(self, secret_name: str, secret_type: str, resource: str) -> None:
        self._read_secret(secret_name, secret_type, resource)
        try:
            self._api().delete_namespaced_secret(name=secret_name, namespace=self._namespace)
        except (ApiException, Urllib3HTTPError) as exc:
            if _api_status(exc) == 404:
                raise RepositoryNotFoundError(secret_name, resource=resource) from exc
            raise RepositoryK8sError(f"Failed to delete {resource.lower()} '{secret_name}' in namespace '{self._namespace}' ({_api_error_message(exc)})") from exc

    def _parse_all(
        self,
        secrets: list[client.V1Secret],
        kind: _EntityKind,
    ) -> list[RepositoryRecord]:
        records: list[RepositoryRecord] = []
        skipped: list[str] = []
        for secret in secrets:
            try:
                records.append(self._parse_entity(secret, kind))
            except ValueError as exc:
                skipped.append(f"{_secret_name(secret)} ({exc})")
        if skipped:
            logger.warning("Skipping %d invalid %s secret(s) in namespace '%s': %s", len(skipped), kind.secret_type, self._namespace, "; ".join(skipped))
        return records

    @staticmethod
    def _parse_entity(secret: client.V1Secret, kind: _EntityKind) -> RepositoryRecord:
        data = _decode_secret_data(secret)
        url = strip_optional_text(data.get("url"))
        if not url:
            raise RepositoryValidationError("secret has no 'url' key")
        ref: str | None = None
        if kind.accepts_ref:
            try:
                ref = normalize_ref(data.get("ref"))
            except ValueError as exc:
                raise RepositoryValidationError(str(exc)) from exc
        return RepositoryRecord(
            id=_secret_name(secret),
            url=url,
            ref=ref,
            name=strip_optional_text(data.get("name")),
            username=strip_optional_text(data.get("username")),
            password=data.get("password"),
            ssh_private_key=strip_optional_text(data.get("sshPrivateKey")),
        )


def _api_status(exc: ApiException | Urllib3HTTPError) -> int | None:
    return exc.status if isinstance(exc, ApiException) else None


def _api_error_message(exc: ApiException | Urllib3HTTPError) -> str:
    if isinstance(exc, ApiException):
        if exc.reason:
            return f"HTTP {exc.status}: {exc.reason}"
        return f"HTTP {exc.status}"
    return f"{type(exc).__name__}: {exc}"


def _secret_name(secret: client.V1Secret) -> str:
    return secret.metadata.name if secret.metadata and secret.metadata.name else "<unnamed>"


def _secret_type(secret: client.V1Secret) -> str | None:
    labels = (secret.metadata.labels if secret.metadata else None) or {}
    return labels.get(SECRET_TYPE_LABEL)


def _decode_secret_data(secret: client.V1Secret) -> dict[str, str]:
    raw_data = secret.data or {}
    decoded: dict[str, str] = {}
    for key in _SECRET_DATA_KEYS:
        raw = raw_data.get(key)
        if raw is None:
            continue
        try:
            value = base64.b64decode(raw).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise RepositoryValidationError(f"key '{key}' is not valid base64-encoded UTF-8") from exc
        if value.strip():
            decoded[key] = value
    return decoded


def _entity_string_data(record: RepositoryRecord, kind: _EntityKind) -> dict[str, str]:
    fields = {
        "name": record.name,
        "url": record.url,
        "username": record.username,
        "password": record.password,
        "sshPrivateKey": record.ssh_private_key,
    }
    if kind.accepts_ref:
        fields["ref"] = record.ref
    return _string_data(fields)


def _string_data(fields: dict[str, str | None]) -> dict[str, str]:
    return {key: value for key, value in fields.items() if value}


def _merge_credentials(
    *,
    current_username: str | None,
    current_password: str | None,
    current_ssh_private_key: str | None,
    username: str | None,
    password: str | None,
    ssh_private_key: str | None,
    clear: bool,
) -> tuple[str | None, str | None, str | None]:
    if clear:
        return None, None, None
    if ssh_private_key:
        return None, None, ssh_private_key
    if password:
        return username or current_username, password, None
    return username or current_username, current_password, current_ssh_private_key
