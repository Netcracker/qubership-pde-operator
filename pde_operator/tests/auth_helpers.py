from typing import Any
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient

from pde_operator.app import create_app
from pde_operator.config import Settings


def make_client(settings: Settings, base_url: str = "http://testserver") -> tuple[TestClient, Any]:
    app = create_app(settings)
    session = AsyncMock()
    session_cm = MagicMock()
    session_cm.__aenter__ = AsyncMock(return_value=session)
    session_cm.__aexit__ = AsyncMock(return_value=None)
    app.state.session_factory = MagicMock(return_value=session_cm)
    return TestClient(app, base_url=base_url), app
