from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from pde_operator.auth.origin import require_same_origin
from pde_operator.auth.sessions import session_from_request
from pde_operator.config import Settings
from pde_operator.declarative_templates.services.options_service import DeclarativeOptionsService
from pde_operator.declarative_templates.services.template_store import DeclarativeTemplateStore
from pde_operator.services.config_export_service import ConfigExportService
from pde_operator.services.config_import_service import ConfigImportService
from pde_operator.services.git_check_service import GitCheckService
from pde_operator.services.profile_service import ProfileService
from pde_operator.services.repository_service import RepositoryService
from pde_operator.services.retention_service import RetentionService
from pde_operator.services.run_service import RunService
from pde_operator.services.run_template_service import RunTemplateService
from pde_operator.services.schedule_service import ScheduleService
from pde_operator.utils.auth_utils import AuthUtils

_bearer_scheme = HTTPBearer(auto_error=False)
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class DependUtils:
    """FastAPI dependency helpers."""

    @staticmethod
    async def require_principal(
            request: Request,
            credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)] = None,
    ) -> None:
        """Authenticate the caller as admin, run, or session principal and enforce the writer gate.

        An Authorization header of any shape selects the Bearer path and never falls back to the session
        cookie. Cookie-authenticated unsafe methods must pass the same-origin check (CSRF) and carry write
        access.
        """
        settings: Settings = request.app.state.settings
        if request.headers.get("authorization") is not None:
            provided = credentials.credentials if credentials is not None else None
            principal = AuthUtils.resolve_principal(
                provided=provided,
                api_admin_token=settings.api_admin_token,
                job_token_signing_key=settings.job_token_signing_key,
            )
            if principal is None:
                raise HTTPException(
                    status_code=401,
                    detail="Invalid or missing Bearer token",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            if principal.role == "admin":
                return
            if AuthUtils.run_token_allows(
                    principal,
                    method=request.method,
                    path=request.url.path,
                    api_prefix=settings.api_prefix,
            ):
                return
            raise HTTPException(status_code=403, detail="Token is not allowed for this operation")

        state = request.app.state.auth
        session = session_from_request(request)
        if session is None:
            raise HTTPException(status_code=401, detail="not_authenticated")
        if request.method.upper() in _SAFE_METHODS:
            return
        require_same_origin(request, state.canonical_origin)
        if not session.can_write:
            raise HTTPException(status_code=403, detail="write_forbidden")

    @staticmethod
    async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
        session_factory = request.app.state.session_factory
        async with session_factory() as session:
            yield session

    @staticmethod
    async def get_run_service(request: Request) -> AsyncIterator[RunService]:
        session_factory = request.app.state.session_factory
        settings: Settings = request.app.state.settings
        async with session_factory() as session:
            yield RunService(session, settings)

    @staticmethod
    async def get_profile_service(request: Request) -> AsyncIterator[ProfileService]:
        session_factory = request.app.state.session_factory
        async with session_factory() as session:
            yield ProfileService(session)

    @staticmethod
    async def get_run_template_service(request: Request) -> AsyncIterator[RunTemplateService]:
        session_factory = request.app.state.session_factory
        async with session_factory() as session:
            yield RunTemplateService(session)

    @staticmethod
    async def get_declarative_template_store(request: Request) -> AsyncIterator[DeclarativeTemplateStore]:
        session_factory = request.app.state.session_factory
        async with session_factory() as session:
            yield DeclarativeTemplateStore(session)

    @staticmethod
    async def get_declarative_options_service(request: Request) -> AsyncIterator[DeclarativeOptionsService]:
        session_factory = request.app.state.session_factory
        async with session_factory() as session:
            yield DeclarativeOptionsService(session)

    @staticmethod
    async def get_schedule_service(request: Request) -> AsyncIterator[ScheduleService]:
        session_factory = request.app.state.session_factory
        settings: Settings = request.app.state.settings
        async with session_factory() as session:
            yield ScheduleService(session, settings)

    @staticmethod
    async def get_config_import_service(request: Request) -> AsyncIterator[ConfigImportService]:
        session_factory = request.app.state.session_factory
        settings: Settings = request.app.state.settings
        async with session_factory() as session:
            yield ConfigImportService(session, settings)

    @staticmethod
    async def get_config_export_service(request: Request) -> AsyncIterator[ConfigExportService]:
        session_factory = request.app.state.session_factory
        async with session_factory() as session:
            yield ConfigExportService(session)

    @staticmethod
    def get_retention_service(request: Request) -> RetentionService:
        return RetentionService(request.app.state.settings, request.app.state.session_factory)

    @staticmethod
    def get_repository_service(request: Request) -> RepositoryService:
        service = getattr(request.app.state, "repository_service", None)
        if service is None:
            service = RepositoryService(request.app.state.settings)
            request.app.state.repository_service = service
        return service

    @staticmethod
    def get_git_check_service(request: Request) -> GitCheckService:
        return GitCheckService(request.app.state.settings)
