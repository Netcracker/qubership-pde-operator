from __future__ import annotations

from typing import Annotated, ClassVar, Literal, Self

from pydantic import AfterValidator, BaseModel, field_validator, model_validator

from pde_operator.utils.git_url_utils import normalize_ref, validate_credential_fields, validate_repository_url

CredentialSource = Literal["own", "template", "none"]
RefField = Annotated[str | None, AfterValidator(normalize_ref)]


def strip_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text or None


class RepositoryCredentialSummary(BaseModel):
    id: str
    name: str | None = None
    url: str
    username: str | None = None
    has_password: bool = False
    has_ssh_private_key: bool = False


class RepositorySummary(RepositoryCredentialSummary):
    ref: str | None = None
    credential_source: CredentialSource = "none"
    credential_template: str | None = None


class RepositoryListResponse(BaseModel):
    items: list[RepositorySummary]


class RepositoryCredentialListResponse(BaseModel):
    items: list[RepositoryCredentialSummary]


class RepositoryCheckResult(BaseModel):
    ok: bool
    branch: str | None = None
    commit_sha: str | None = None
    commit_message: str | None = None
    author: str | None = None
    committed_at: str | None = None
    error: str | None = None


class _CredentialFields(BaseModel):
    name: str | None = None
    username: str | None = None
    password: str | None = None
    ssh_private_key: str | None = None

    @field_validator("name", "username")
    @classmethod
    def _text(cls, value: str | None) -> str | None:
        return strip_optional_text(value)

    @field_validator("password")
    @classmethod
    def _password(cls, value: str | None) -> str | None:
        return value if value and value.strip() else None

    @field_validator("ssh_private_key")
    @classmethod
    def _ssh_key(cls, value: str | None) -> str | None:
        return strip_optional_text(value)


class _CreateCredentialFields(_CredentialFields):
    _require_url_path: ClassVar[bool] = True
    _require_credentials: ClassVar[bool] = False

    url: str

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        return validate_repository_url(value, require_path=cls._require_url_path)

    @model_validator(mode="after")
    def _credentials(self) -> Self:
        validate_credential_fields(
            url=self.url,
            username=self.username,
            password=self.password,
            ssh_private_key=self.ssh_private_key,
            require_credentials=self._require_credentials,
        )
        return self


class CreateRepositoryRequest(_CreateCredentialFields):
    ref: RefField = None


class CreateRepositoryCredentialRequest(_CreateCredentialFields):
    _require_url_path: ClassVar[bool] = False
    _require_credentials: ClassVar[bool] = True


class _UpdateCredentialFields(_CredentialFields):
    _require_url_path: ClassVar[bool] = True

    url: str | None = None
    clear_credentials: bool = False

    @field_validator("url")
    @classmethod
    def _url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_repository_url(value, require_path=cls._require_url_path)

    @model_validator(mode="after")
    def _combinations(self) -> Self:
        if self.clear_credentials and (self.username or self.password or self.ssh_private_key):
            raise ValueError("clear_credentials cannot be combined with credential fields")
        if self.password and self.ssh_private_key:
            raise ValueError("provide either password or ssh_private_key, not both")
        if self.username and self.ssh_private_key:
            raise ValueError("username cannot be combined with ssh_private_key")
        return self


class UpdateRepositoryRequest(_UpdateCredentialFields):
    ref: RefField = None


class UpdateRepositoryCredentialRequest(_UpdateCredentialFields):
    _require_url_path: ClassVar[bool] = False
