from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse

from pde_operator.schemas.repositories import RepositoryCredentialSummary, RepositorySummary
from pde_operator.services.repository_service import RepositoryError, RepositoryRecord, ResolvedCredentials


class RepositoryUtils:
    @staticmethod
    def repository_summary(record: RepositoryRecord, resolved: ResolvedCredentials) -> RepositorySummary:
        base = RepositoryUtils.credential_summary(record)
        return RepositorySummary(
            **base.model_dump(),
            ref=record.ref,
            credential_source=resolved.source,
            credential_template=resolved.template_id,
        )

    @staticmethod
    def credential_summary(record: RepositoryRecord) -> RepositoryCredentialSummary:
        return RepositoryCredentialSummary(
            id=record.id,
            name=record.name,
            url=record.url,
            username=record.username,
            has_password=bool(record.password),
            has_ssh_private_key=bool(record.ssh_private_key),
        )

    @staticmethod
    def error_response(_request: Request, exc: RepositoryError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})
