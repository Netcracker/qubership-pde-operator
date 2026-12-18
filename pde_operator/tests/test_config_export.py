from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
import yaml
from auth_helpers import make_client_with_session
from cryptography.fernet import Fernet
from factories import make_settings
from fastapi.testclient import TestClient

from pde_operator.auth.sessions import SESSION_COOKIE_NAME, create_session_token
from pde_operator.db.models.profile import Profile
from pde_operator.db.models.run_template import RunTemplate
from pde_operator.db.models.scheduled_run import ScheduledRun
from pde_operator.schemas.run_input import RunInputPayload
from pde_operator.services.config_export_service import ConfigExportService
from pde_operator.services.config_import_service import ConfigImportService
from pde_operator.services.run_input_storage import RunInputStorage
from pde_operator.utils.input_crypto_utils import MASKED_VALUE


def _profile(**overrides) -> Profile:
    now = datetime.now(UTC)
    data = {
        "id": "default",
        "pde_image": "img:1",
        "env_vars": {},
        "resources": {},
        "created_at": now,
        "updated_at": now,
    }
    data.update(overrides)
    return Profile(**data)


def _template(**overrides) -> RunTemplate:
    now = datetime.now(UTC)
    data = {
        "id": uuid4(),
        "name": "Deploy",
        "description": "Deploy pipeline",
        "tags": ["deploy"],
        "template_kind": "simple",
        "profile_id": "default",
        "pipeline_data": "https://example.com/pipeline.yaml",
        "pipeline_vars": "ENV=dev\n",
        "pipeline_vars_secure": "API_TOKEN=template-secret",
        "is_dry_run": False,
        "log_level": "INFO",
        "env_vars": {"A": "1"},
        "pde_image": None,
        "declarative_spec": None,
        "created_at": now,
        "updated_at": now,
    }
    data.update(overrides)
    return RunTemplate(**data)


def _schedule(**overrides) -> ScheduledRun:
    now = datetime.now(UTC)
    data = {
        "id": uuid4(),
        "name": "Nightly",
        "description": "Nightly deploy",
        "cron_expression": "30 2 * * *",
        "timezone": "Europe/Berlin",
        "enabled": True,
        "overlap_policy": "allow",
        "profile_id": "default",
        "pde_image": None,
        "pipeline_data": "https://example.com/deploy.yaml",
        "pipeline_vars": "ENV=dev\n",
        "pipeline_vars_secure": f"API_TOKEN={MASKED_VALUE}",
        "is_dry_run": False,
        "log_level": "INFO",
        "env_vars": None,
        "created_from_template_id": uuid4(),
        "next_fire_at": now,
        "last_fire_at": now,
        "last_fire_status": "success",
        "last_fire_error": None,
        "last_run_id": uuid4(),
        "created_at": now,
        "updated_at": now,
    }
    data.update(overrides)
    return ScheduledRun(**data)


def _result(*, rows=None) -> MagicMock:
    result = MagicMock()
    result.scalars.return_value.all.return_value = rows or []
    return result


def _export_session(*, profiles=None, templates=None, schedules=None) -> AsyncMock:
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[
        _result(rows=profiles),
        _result(rows=templates),
        _result(rows=schedules),
    ])
    return session


@pytest.fixture(autouse=True)
def _stub_input_storage(monkeypatch):
    monkeypatch.setattr(RunInputStorage, "load", MagicMock(return_value=RunInputPayload(
        pipeline_data="https://example.com/deploy.yaml",
        pipeline_vars="ENV=dev",
        pipeline_vars_secure=None,
        is_dry_run=False,
        log_level="INFO",
    )))
    monkeypatch.setattr(RunInputStorage, "store", AsyncMock())
    monkeypatch.setattr(RunInputStorage, "delete", AsyncMock(return_value=1))


@pytest.mark.asyncio
async def test_export_yaml_emits_profiles_simple_templates_and_schedules_in_order() -> None:
    template = _template()
    schedule = _schedule()
    session = _export_session(profiles=[_profile()], templates=[template], schedules=[schedule])

    yaml_text = await ConfigExportService(session).export_yaml()

    docs = list(yaml.safe_load_all(yaml_text))
    assert [doc["kind"] for doc in docs] == ["Profile", "SimpleRunTemplate", "ScheduledRun"]
    assert docs[0] == {
        "apiVersion": "v1",
        "kind": "Profile",
        "id": "default",
        "pde_image": "img:1",
        "env_vars": {},
        "resources": {},
    }
    assert docs[1] == {
        "apiVersion": "v1",
        "kind": "SimpleRunTemplate",
        "id": str(template.id),
        "name": "Deploy",
        "description": "Deploy pipeline",
        "tags": ["deploy"],
        "profile_id": "default",
        "pipeline_data": "https://example.com/pipeline.yaml",
        "pipeline_vars": "ENV=dev\n",
        "pipeline_vars_secure": "API_TOKEN=template-secret",
        "is_dry_run": False,
        "log_level": "INFO",
        "env_vars": {"A": "1"},
    }
    assert docs[2] == {
        "apiVersion": "v1",
        "kind": "ScheduledRun",
        "id": str(schedule.id),
        "name": "Nightly",
        "description": "Nightly deploy",
        "cron_expression": "30 2 * * *",
        "timezone": "Europe/Berlin",
        "enabled": True,
        "overlap_policy": "allow",
        "profile_id": "default",
        "pipeline_data": "https://example.com/deploy.yaml",
        "pipeline_vars": "ENV=dev\n",
        "pipeline_vars_secure": f"API_TOKEN={MASKED_VALUE}",
        "is_dry_run": False,
        "log_level": "INFO",
    }


@pytest.mark.asyncio
async def test_export_renders_multiline_values_as_literal_blocks() -> None:
    session = _export_session(schedules=[_schedule(pipeline_vars="ENV=dev\nFOO=bar\n")])

    yaml_text = await ConfigExportService(session).export_yaml()

    assert "pipeline_vars: |\n  ENV=dev\n  FOO=bar\n" in yaml_text


@pytest.mark.asyncio
async def test_export_queries_only_simple_templates() -> None:
    session = _export_session()

    await ConfigExportService(session).export_yaml()

    template_query = session.execute.call_args_list[1].args[0]
    assert "run_templates.template_kind = :template_kind_1" in str(template_query)
    assert template_query.compile().params == {"template_kind_1": "simple"}


@pytest.mark.asyncio
async def test_exported_yaml_round_trips_through_import() -> None:
    profile = _profile()
    template = _template()
    schedule = _schedule()
    yaml_text = await ConfigExportService(
        _export_session(profiles=[profile], templates=[template], schedules=[schedule])
    ).export_yaml()

    session = AsyncMock()

    async def get_model(model, key):
        if model is Profile and key == "default":
            return profile
        return None

    session.get = AsyncMock(side_effect=get_model)
    session.add = MagicMock()
    session.commit = AsyncMock()
    settings = make_settings(run_input_encryption_key=Fernet.generate_key().decode("ascii"))
    await ConfigImportService(session, settings).import_config_from_yaml(yaml_text=yaml_text, mode="merge")

    added = [call.args[0] for call in session.add.call_args_list]
    imported_templates = [item for item in added if isinstance(item, RunTemplate)]
    imported_schedules = [item for item in added if isinstance(item, ScheduledRun)]
    assert len(imported_templates) == 1
    assert imported_templates[0].id == template.id
    assert imported_templates[0].pipeline_vars_secure == "API_TOKEN=template-secret"
    assert len(imported_schedules) == 1
    assert imported_schedules[0].id == schedule.id
    assert imported_schedules[0].pipeline_vars_secure == f"API_TOKEN={MASKED_VALUE}"
    stored_id, payload = RunInputStorage.store.call_args.args
    assert stored_id == schedule.id
    assert payload.pipeline_vars_secure == f"API_TOKEN={MASKED_VALUE}"


def _api_client() -> tuple[TestClient, dict[str, str], AsyncMock, Any]:
    settings = make_settings(ui_enabled=False, retention_enabled=False, schedules_enabled=False)
    client, app, session = make_client_with_session(settings)
    return client, {"Authorization": f"Bearer {settings.api_admin_token}"}, session, app


def test_export_endpoint_returns_yaml_download() -> None:
    client, headers, session, _app = _api_client()
    template = _template()
    session.execute = AsyncMock(side_effect=[_result(rows=[_profile()]), _result(rows=[template]), _result(rows=[])])

    response = client.post("/api/v1/manage/config/export", headers=headers)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/yaml")
    assert response.headers["content-disposition"] == 'attachment; filename="pde-config.yaml"'
    docs = list(yaml.safe_load_all(response.text))
    assert [doc["kind"] for doc in docs] == ["Profile", "SimpleRunTemplate"]
    assert docs[1]["id"] == str(template.id)


def test_export_endpoint_requires_auth() -> None:
    client, headers, _session, _app = _api_client()

    assert client.post("/api/v1/manage/config/export").status_code == 401
    assert client.get("/api/v1/manage/config/export", headers=headers).status_code == 405


def test_export_endpoint_denies_read_only_session() -> None:
    client, _headers, _session, app = _api_client()
    token = create_session_token(
        state=app.state.auth,
        username=app.state.auth.admin_username,
        provider="local",
        can_write=False,
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)

    response = client.post(
        "/api/v1/manage/config/export",
        headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "write_forbidden"}
