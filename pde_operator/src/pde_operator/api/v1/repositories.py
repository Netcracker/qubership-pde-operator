from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Response

from pde_operator.schemas.repositories import (
    CreateRepositoryCredentialRequest,
    CreateRepositoryRequest,
    RepositoryCheckResult,
    RepositoryCredentialListResponse,
    RepositoryCredentialSummary,
    RepositoryListResponse,
    RepositorySummary,
    UpdateRepositoryCredentialRequest,
    UpdateRepositoryRequest,
)
from pde_operator.services.git_check_service import GitCheckService
from pde_operator.services.repository_service import RepositoryService
from pde_operator.utils.depend_utils import DependUtils
from pde_operator.utils.repository_utils import RepositoryUtils

router = APIRouter(prefix="/repositories", tags=["repositories"])
credentials_router = APIRouter(prefix="/repo-credentials", tags=["repo-credentials"])


@router.get("", response_model=RepositoryListResponse)
async def list_repositories(
        service: RepositoryService = Depends(DependUtils.get_repository_service),
) -> RepositoryListResponse:
    views = await asyncio.to_thread(service.list_repositories)
    return RepositoryListResponse(items=[RepositoryUtils.repository_summary(record, resolved) for record, resolved in views])


@router.post("", response_model=RepositorySummary, status_code=201)
async def create_repository(
        request: CreateRepositoryRequest,
        service: RepositoryService = Depends(DependUtils.get_repository_service),
) -> RepositorySummary:
    record, resolved = await asyncio.to_thread(service.create_repository, request)
    return RepositoryUtils.repository_summary(record, resolved)


@router.get("/{repository_id}", response_model=RepositorySummary)
async def get_repository(
        repository_id: str,
        service: RepositoryService = Depends(DependUtils.get_repository_service),
) -> RepositorySummary:
    record, resolved = await asyncio.to_thread(service.get_repository, repository_id)
    return RepositoryUtils.repository_summary(record, resolved)


@router.patch("/{repository_id}", response_model=RepositorySummary)
async def update_repository(
        repository_id: str,
        request: UpdateRepositoryRequest,
        service: RepositoryService = Depends(DependUtils.get_repository_service),
) -> RepositorySummary:
    record, resolved = await asyncio.to_thread(service.update_repository, repository_id, request)
    return RepositoryUtils.repository_summary(record, resolved)


@router.delete("/{repository_id}", status_code=204)
async def delete_repository(
        repository_id: str,
        service: RepositoryService = Depends(DependUtils.get_repository_service),
) -> Response:
    await asyncio.to_thread(service.delete_repository, repository_id)
    return Response(status_code=204)


@router.get("/{repository_id}/check", response_model=RepositoryCheckResult)
async def check_repository(
        repository_id: str,
        response: Response,
        service: RepositoryService = Depends(DependUtils.get_repository_service),
        checker: GitCheckService = Depends(DependUtils.get_git_check_service),
) -> RepositoryCheckResult:
    record, credentials = await asyncio.to_thread(service.get_repository, repository_id)
    result = await asyncio.to_thread(checker.check, record, credentials)
    response.headers["Cache-Control"] = "no-store"
    return result


@credentials_router.get("", response_model=RepositoryCredentialListResponse)
async def list_repository_credentials(
        service: RepositoryService = Depends(DependUtils.get_repository_service),
) -> RepositoryCredentialListResponse:
    templates = await asyncio.to_thread(service.list_credential_template_records)
    return RepositoryCredentialListResponse(items=[RepositoryUtils.credential_summary(template) for template in templates])


@credentials_router.post("", response_model=RepositoryCredentialSummary, status_code=201)
async def create_repository_credential(
        request: CreateRepositoryCredentialRequest,
        service: RepositoryService = Depends(DependUtils.get_repository_service),
) -> RepositoryCredentialSummary:
    record = await asyncio.to_thread(service.create_credential_template, request)
    return RepositoryUtils.credential_summary(record)


@credentials_router.get("/{credential_id}", response_model=RepositoryCredentialSummary)
async def get_repository_credential(
        credential_id: str,
        service: RepositoryService = Depends(DependUtils.get_repository_service),
) -> RepositoryCredentialSummary:
    record = await asyncio.to_thread(service.get_credential_template, credential_id)
    return RepositoryUtils.credential_summary(record)


@credentials_router.patch("/{credential_id}", response_model=RepositoryCredentialSummary)
async def update_repository_credential(
        credential_id: str,
        request: UpdateRepositoryCredentialRequest,
        service: RepositoryService = Depends(DependUtils.get_repository_service),
) -> RepositoryCredentialSummary:
    record = await asyncio.to_thread(service.update_credential_template, credential_id, request)
    return RepositoryUtils.credential_summary(record)


@credentials_router.delete("/{credential_id}", status_code=204)
async def delete_repository_credential(
        credential_id: str,
        service: RepositoryService = Depends(DependUtils.get_repository_service),
) -> Response:
    await asyncio.to_thread(service.delete_credential_template, credential_id)
    return Response(status_code=204)
