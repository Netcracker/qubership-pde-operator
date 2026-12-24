import base64

from kubernetes import client
from kubernetes.client.exceptions import ApiException

from pde_operator.services.repository_service import SECRET_TYPE_LABEL


class FakeCoreV1Api:
    """In-memory stand-in for the Kubernetes CoreV1Api Secrets calls used by RepositoryService."""

    def __init__(self) -> None:
        self.secrets: dict[str, client.V1Secret] = {}
        self._versions: dict[str, int] = {}
        self.conflicts_remaining = 0
        self.create_calls = 0
        self.list_error: Exception | None = None

    def add_secret(
        self,
        name: str,
        *,
        secret_type: str | None,
        string_data: dict[str, str] | None = None,
        labels: dict[str, str] | None = None,
    ) -> None:
        secret_labels = dict(labels or {})
        if secret_type is not None:
            secret_labels[SECRET_TYPE_LABEL] = secret_type
        body = client.V1Secret(
            api_version="v1",
            kind="Secret",
            type="Opaque",
            metadata=client.V1ObjectMeta(
                name=name,
                namespace="pde-system",
                labels=secret_labels,
            ),
            string_data=string_data or {},
        )
        self._store(body, name)

    def list_namespaced_secret(self, namespace: str, label_selector: str = "") -> client.V1SecretList:
        if self.list_error is not None:
            raise self.list_error
        if " in (" in label_selector:
            key, _, rest = label_selector.partition(" in (")
            allowed = set(rest.rstrip(")").split(","))
        else:
            key, _, value = label_selector.partition("=")
            allowed = {value}
        items = []
        for secret in self.secrets.values():
            labels = (secret.metadata.labels or {}) if secret.metadata else {}
            if not label_selector or labels.get(key) in allowed:
                items.append(secret)
        return client.V1SecretList(items=items)

    def read_namespaced_secret(self, name: str, namespace: str) -> client.V1Secret:
        secret = self.secrets.get(name)
        if secret is None:
            raise ApiException(status=404, reason="Not Found")
        return secret

    def create_namespaced_secret(self, namespace: str, body: client.V1Secret) -> client.V1Secret:
        self.create_calls += 1
        if self.conflicts_remaining > 0:
            self.conflicts_remaining -= 1
            raise ApiException(status=409, reason="Conflict")
        name = body.metadata.name
        if name in self.secrets:
            raise ApiException(status=409, reason="Conflict")
        return self._store(body, name)

    def replace_namespaced_secret(self, name: str, namespace: str, body: client.V1Secret) -> client.V1Secret:
        existing = self.secrets.get(name)
        if existing is None:
            raise ApiException(status=404, reason="Not Found")
        if body.metadata.resource_version and body.metadata.resource_version != existing.metadata.resource_version:
            raise ApiException(status=409, reason="Conflict")
        return self._store(body, name, labels=existing.metadata.labels)

    def delete_namespaced_secret(self, name: str, namespace: str) -> client.V1Status:
        if name not in self.secrets:
            raise ApiException(status=404, reason="Not Found")
        del self.secrets[name]
        return client.V1Status()

    def string_data(self, name: str) -> dict[str, str]:
        secret = self.secrets[name]
        return {key: base64.b64decode(value).decode("utf-8") for key, value in (secret.data or {}).items()}

    def _store(
        self, body: client.V1Secret, name: str, labels: dict[str, str] | None = None
    ) -> client.V1Secret:
        version = self._versions.get(name, 0) + 1
        self._versions[name] = version
        data = dict(body.data or {})
        data.update({
            key: base64.b64encode(value.encode("utf-8")).decode("ascii")
            for key, value in (body.string_data or {}).items()
        })
        metadata = body.metadata
        secret_labels = dict(labels if labels is not None else (metadata.labels or {}))
        stored = client.V1Secret(
            api_version="v1",
            kind="Secret",
            type=body.type or "Opaque",
            immutable=body.immutable,
            metadata=client.V1ObjectMeta(
                name=name,
                namespace="pde-system",
                labels=secret_labels,
                annotations=dict(metadata.annotations) if metadata and metadata.annotations else None,
                owner_references=list(metadata.owner_references) if metadata and metadata.owner_references else None,
                finalizers=list(metadata.finalizers) if metadata and metadata.finalizers else None,
                resource_version=str(version),
            ),
            data=data,
        )
        self.secrets[name] = stored
        return stored
