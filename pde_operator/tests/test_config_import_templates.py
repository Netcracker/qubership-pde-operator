from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from cryptography.fernet import Fernet
from factories import make_settings

from pde_operator.config import Settings
from pde_operator.db.models.run_template import RunTemplate
from pde_operator.services.config_import_service import ConfigImportService

_TEMPLATE_ID = UUID("11111111-1111-4111-8111-111111111111")

TEMPLATE_YAML = """
apiVersion: v1
kind: SimpleRunTemplate
name: Deploy
description: New description
tags: [deploy, prod]
profile_id: staging
pipeline_data: https://example.com/new.yaml
pipeline_vars: |
  ENV=prod
pipeline_vars_secure: |
  API_TOKEN=new-secret
is_dry_run: true
log_level: DEBUG
env_vars:
  A: "2"
pde_image: "img:2"
"""


TEMPLATE_WITH_ID_YAML = TEMPLATE_YAML.replace("kind: SimpleRunTemplate", f"kind: SimpleRunTemplate\nid: {_TEMPLATE_ID}")


def _settings() -> Settings:
    return make_settings(run_input_encryption_key=Fernet.generate_key().decode("ascii"))


def _existing_template(**overrides) -> RunTemplate:
    now = datetime.now(UTC)
    data = {
        "id": _TEMPLATE_ID,
        "name": "Old name",
        "description": "Old description",
        "tags": ["old"],
        "template_kind": "simple",
        "profile_id": "default",
        "pipeline_data": "https://example.com/old.yaml",
        "pipeline_vars": "ENV=old",
        "pipeline_vars_secure": "API_TOKEN=old-secret",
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


def _session(*, existing: RunTemplate | None = None) -> AsyncMock:
    session = AsyncMock()

    async def get_model(model, key):
        if model is RunTemplate and existing is not None and key == existing.id:
            return existing
        return None

    session.get = AsyncMock(side_effect=get_model)
    session.add = MagicMock()
    session.commit = AsyncMock()
    return session


@pytest.mark.asyncio
async def test_import_simple_template_with_id_updates_existing_in_place() -> None:
    existing = _existing_template()
    session = _session(existing=existing)
    yaml_text = TEMPLATE_WITH_ID_YAML

    await ConfigImportService(session, _settings()).import_config_from_yaml(yaml_text=yaml_text, mode="merge")

    assert session.add.call_args_list == []
    assert existing.name == "Deploy"
    assert existing.description == "New description"
    assert existing.tags == ["deploy", "prod"]
    assert existing.profile_id == "staging"
    assert existing.pipeline_data == "https://example.com/new.yaml"
    assert existing.pipeline_vars == "ENV=prod\n"
    assert existing.pipeline_vars_secure == "API_TOKEN=new-secret\n"
    assert existing.is_dry_run is True
    assert existing.log_level == "DEBUG"
    assert existing.env_vars == {"A": "2"}
    assert existing.pde_image == "img:2"


@pytest.mark.asyncio
async def test_import_simple_template_with_id_creates_when_missing() -> None:
    session = _session()
    yaml_text = TEMPLATE_WITH_ID_YAML

    await ConfigImportService(session, _settings()).import_config_from_yaml(yaml_text=yaml_text, mode="merge")

    templates = [call.args[0] for call in session.add.call_args_list if isinstance(call.args[0], RunTemplate)]
    assert len(templates) == 1
    assert templates[0].id == _TEMPLATE_ID
    assert templates[0].name == "Deploy"
    assert templates[0].pipeline_vars_secure == "API_TOKEN=new-secret\n"


@pytest.mark.asyncio
async def test_import_simple_template_without_id_adds_new_template() -> None:
    session = _session(existing=_existing_template())

    await ConfigImportService(session, _settings()).import_config_from_yaml(yaml_text=TEMPLATE_YAML, mode="merge")

    templates = [call.args[0] for call in session.add.call_args_list if isinstance(call.args[0], RunTemplate)]
    assert len(templates) == 1
    assert templates[0].id != _TEMPLATE_ID


@pytest.mark.asyncio
async def test_import_simple_template_with_id_rejects_declarative_existing_row() -> None:
    existing = _existing_template(template_kind="declarative", declarative_spec={"name": "Deploy", "fields": []})
    session = _session(existing=existing)
    yaml_text = TEMPLATE_WITH_ID_YAML

    with pytest.raises(ValueError, match="it is declarative, not a simple run template"):
        await ConfigImportService(session, _settings()).import_config_from_yaml(yaml_text=yaml_text, mode="merge")

    assert session.add.call_args_list == []
    assert session.commit.await_count == 0
    assert existing.template_kind == "declarative"
