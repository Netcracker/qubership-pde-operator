from typing import Any
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient

from pde_operator.app import create_app
from pde_operator.config import Settings


def _client_for_session(settings: Settings, session: AsyncMock, base_url: str) -> tuple[TestClient, Any]:
    app = create_app(settings)
    session_cm = MagicMock()
    session_cm.__aenter__ = AsyncMock(return_value=session)
    session_cm.__aexit__ = AsyncMock(return_value=None)
    app.state.session_factory = MagicMock(return_value=session_cm)
    return TestClient(app, base_url=base_url), app


def make_client(settings: Settings, base_url: str = "http://testserver") -> tuple[TestClient, Any]:
    return _client_for_session(settings, AsyncMock(), base_url)


def make_client_with_session(
    settings: Settings, base_url: str = "http://testserver"
) -> tuple[TestClient, Any, AsyncMock]:
    session = AsyncMock()
    client, app = _client_for_session(settings, session, base_url)
    return client, app, session
