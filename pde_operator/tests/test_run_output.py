import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
import yaml
from auth_helpers import make_client_with_session
from factories import load_entrypoint
from factories import make_run as _run
from factories import make_settings as _settings
from fastapi.testclient import TestClient

from pde_operator.db.models.run import Run
from pde_operator.db.models.run_output import RunOutput
from pde_operator.services.run_service import RunNotFoundError, RunService
from pde_operator.utils.artifact_utils import ArtifactKind, ArtifactUtils


@pytest.fixture
def entrypoint(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    module = load_entrypoint()
    workspace = tmp_path / "workspace"
    output_dir = workspace / "PIPELINE_DIR" / "pipeline_output"
    output_dir.mkdir(parents=True)
    monkeypatch.setattr(module, "OUTPUT_PARAMS", output_dir / "output_params.yaml")
    monkeypatch.setattr(module, "OUTPUT_PARAMS_SECURE", output_dir / "output_params_secure.yaml")
    monkeypatch.setattr(module, "OUTPUT_FILES_DIR", output_dir / "output_files")
    monkeypatch.setattr(module, "OUTPUT_PARAMS_STAGING", workspace / "output_params.yaml")
    monkeypatch.setattr(module, "OUTPUT_PARAMS_SECURE_STAGING", workspace / "output_params_secure.yaml")
    monkeypatch.setattr(module, "OUTPUT_FILES_ZIP", workspace / "output_files.zip")
    return module


def test_stage_output_params_strips_envelope(entrypoint) -> None:
    entrypoint.OUTPUT_PARAMS.write_text(
        "kind: AtlasModuleParamsInsecure\napiVersion: v1\nresult: ok\nnested:\n  count: 2\n",
        encoding="utf-8",
    )

    entrypoint.stage_output_params()

    staged = yaml.safe_load(entrypoint.OUTPUT_PARAMS_STAGING.read_text(encoding="utf-8"))
    assert staged == {"result": "ok", "nested": {"count": 2}}


def test_stage_output_params_skips_empty_envelope(entrypoint) -> None:
    entrypoint.OUTPUT_PARAMS.write_text("kind: AtlasModuleParamsInsecure\napiVersion: v1\n", encoding="utf-8")

    entrypoint.stage_output_params()

    assert not entrypoint.OUTPUT_PARAMS_STAGING.exists()


def test_stage_output_params_secure_masks_values_and_drops_sops(entrypoint) -> None:
    entrypoint.OUTPUT_PARAMS_SECURE.write_text(
        "kind: AtlasModuleParamsSecure\napiVersion: v1\n"
        "token: ENC[AES256_GCM,data:abc]\n"
        "plaintext_secret: supersecret\n"
        "nested:\n  user: admin\n  password: secret\n"
        "list_value:\n  - one\n"
        "empty_value: ''\n"
        "sops:\n  age:\n    - recipient: age1example\n",
        encoding="utf-8",
    )

    entrypoint.stage_output_params_secure()

    staged = yaml.safe_load(entrypoint.OUTPUT_PARAMS_SECURE_STAGING.read_text(encoding="utf-8"))
    assert staged == {
        "token": "[MASKED]",
        "plaintext_secret": "[MASKED]",
        "nested": {"user": "[MASKED]", "password": "[MASKED]"},
        "list_value": "[MASKED]",
        "empty_value": "",
    }


def test_stage_output_params_secure_skips_empty_envelope(entrypoint) -> None:
    entrypoint.OUTPUT_PARAMS_SECURE.write_text(
        "kind: AtlasModuleParamsSecure\napiVersion: v1\nsops:\n  age: []\n",
        encoding="utf-8",
    )

    entrypoint.stage_output_params_secure()

    assert not entrypoint.OUTPUT_PARAMS_SECURE_STAGING.exists()


def test_zip_output_files_only_when_non_empty(entrypoint) -> None:
    entrypoint.OUTPUT_FILES_DIR.mkdir(parents=True)

    entrypoint.zip_output_files()
    assert not entrypoint.OUTPUT_FILES_ZIP.exists()

    (entrypoint.OUTPUT_FILES_DIR / "sub").mkdir()
    (entrypoint.OUTPUT_FILES_DIR / "sub" / "report.txt").write_text("hello", encoding="utf-8")

    entrypoint.zip_output_files()

    assert entrypoint.OUTPUT_FILES_ZIP.is_file()
    with zipfile.ZipFile(entrypoint.OUTPUT_FILES_ZIP) as archive:
        names = {name.replace("\\", "/") for name in archive.namelist()}
        assert "sub/report.txt" in names
        assert archive.read("sub/report.txt") == b"hello"


def test_artifact_candidates_include_outputs(entrypoint) -> None:
    names = [name for name, _ in entrypoint.ARTIFACT_CANDIDATES]
    assert {"output_params", "output_params_secure", "output_files"} <= set(names)


def test_finish_continues_when_output_staging_fails(entrypoint, monkeypatch: pytest.MonkeyPatch) -> None:
    entrypoint.OUTPUT_PARAMS.write_bytes(b"\xff\xfe")
    calls: list[str] = []
    for name in ("stage_x_debug", "stage_pipeline_reports", "archive_once", "zip_x_debug", "upload_artifacts"):
        monkeypatch.setattr(entrypoint, name, lambda name=name: calls.append(name))

    def boom() -> None:
        raise RuntimeError("zip failed")

    monkeypatch.setattr(entrypoint, "zip_output_files", boom)

    entrypoint.finish()

    assert calls == [
        "stage_x_debug",
        "stage_pipeline_reports",
        "archive_once",
        "zip_x_debug",
        "upload_artifacts",
    ]


def test_output_files_artifact_kind_spec() -> None:
    assert ArtifactUtils.filename(ArtifactKind.OUTPUT_FILES) == "output_files.zip"
    assert ArtifactUtils.content_type(ArtifactKind.OUTPUT_FILES) == "application/zip"
    assert ArtifactUtils.parse_artifact_kind("output_files") is ArtifactKind.OUTPUT_FILES


def _fake_session(
    run: Run,
    outputs: dict | None = None,
    session: AsyncMock | None = None,
) -> tuple[AsyncMock, dict]:
    outputs = {} if outputs is None else outputs
    session = session or AsyncMock()

    async def fake_get(model, key):
        if model is Run:
            return run
        if model is RunOutput:
            return outputs.get(key)
        return None

    session.get = AsyncMock(side_effect=fake_get)
    session.add = MagicMock(
        side_effect=lambda obj: outputs.__setitem__(obj.run_id, obj) if isinstance(obj, RunOutput) else None
    )
    return session, outputs


@pytest.mark.asyncio
async def test_upload_artifacts_stores_output_params_and_files_flag() -> None:
    run = _run()
    session, outputs = _fake_session(run)
    artifacts = MagicMock()
    artifacts.put_artifact.side_effect = lambda run_id, kind, data: f"{run_id}/{ArtifactUtils.filename(kind)}"

    service = RunService(session, _settings(), artifacts_service=artifacts)
    result = await service.upload_artifacts(
        run.id,
        output_params=b"result: ok\n",
        output_params_secure=b"token: '[MASKED]'\n",
        output_files=b"ZIP",
    )

    assert result.output_updated_at is not None
    stored = outputs[run.id]
    assert stored.params_yaml == "result: ok\n"
    assert stored.params_secure_yaml == "token: '[MASKED]'\n"
    assert stored.has_output_files is True
    artifacts.put_artifact.assert_called_once_with(run.id, ArtifactKind.OUTPUT_FILES, b"ZIP")


@pytest.mark.asyncio
async def test_upload_artifacts_params_only_updates_existing_output() -> None:
    run = _run()
    existing = RunOutput(run_id=run.id, params_yaml="old: 1\n", params_secure_yaml=None, has_output_files=False)
    session, _ = _fake_session(run, {run.id: existing})
    artifacts = MagicMock()

    service = RunService(session, _settings(), artifacts_service=artifacts)
    result = await service.upload_artifacts(run.id, output_params_secure=b"secret: '[MASKED]'\n")

    assert result.output_updated_at is not None
    assert existing.params_yaml == "old: 1\n"
    assert existing.params_secure_yaml == "secret: '[MASKED]'\n"
    assert existing.has_output_files is False
    artifacts.put_artifact.assert_not_called()
    session.add.assert_not_called()


def _query_result(row) -> MagicMock:
    result = MagicMock()
    result.first.return_value = row
    return result


@pytest.mark.asyncio
async def test_get_run_output_returns_stored_values() -> None:
    run = _run()
    session = AsyncMock()
    session.execute = AsyncMock(
        return_value=_query_result((run.id, "result: ok\n", "token: '[MASKED]'\n", True))
    )
    service = RunService(session, _settings(), artifacts_service=MagicMock())

    response = await service.get_run_output(run.id)

    assert response.params_yaml == "result: ok\n"
    assert response.params_secure_yaml == "token: '[MASKED]'\n"
    assert response.has_output_files is True


@pytest.mark.asyncio
async def test_get_run_output_returns_empty_defaults_without_output() -> None:
    run = _run()
    session = AsyncMock()
    session.execute = AsyncMock(return_value=_query_result((run.id, None, None, None)))
    service = RunService(session, _settings(), artifacts_service=MagicMock())

    response = await service.get_run_output(run.id)

    assert response.params_yaml is None
    assert response.params_secure_yaml is None
    assert response.has_output_files is False


@pytest.mark.asyncio
async def test_get_run_output_raises_for_missing_run() -> None:
    session = AsyncMock()
    session.execute = AsyncMock(return_value=_query_result(None))
    service = RunService(session, _settings(), artifacts_service=MagicMock())

    with pytest.raises(RunNotFoundError):
        await service.get_run_output(uuid4())


def _client_with_session() -> tuple[TestClient, dict[str, str], AsyncMock]:
    settings = _settings(ui_enabled=False, retention_enabled=False, schedules_enabled=False)
    client, _app, session = make_client_with_session(settings)
    return client, {"Authorization": f"Bearer {settings.api_admin_token}"}, session


def test_get_run_output_endpoint_returns_payload() -> None:
    run = _run()
    client, headers, session = _client_with_session()
    session.execute = AsyncMock(
        return_value=_query_result((run.id, "result: ok\n", "token: '[MASKED]'\n", True))
    )

    response = client.get(f"/api/v1/runs/{run.id}/output", headers=headers)

    assert response.status_code == 200
    assert response.json() == {
        "params_yaml": "result: ok\n",
        "params_secure_yaml": "token: '[MASKED]'\n",
        "has_output_files": True,
    }


def test_get_run_output_endpoint_returns_404_for_missing_run() -> None:
    client, headers, session = _client_with_session()
    session.execute = AsyncMock(return_value=_query_result(None))

    response = client.get(f"/api/v1/runs/{uuid4()}/output", headers=headers)

    assert response.status_code == 404


def test_upload_artifacts_endpoint_accepts_output_params() -> None:
    run = _run()
    client, headers, session = _client_with_session()
    session, outputs = _fake_session(run, session=session)

    response = client.post(
        f"/api/v1/runs/{run.id}/artifacts",
        headers=headers,
        files={"output_params": ("output_params.yaml", b"result: ok\n", "application/yaml")},
    )

    assert response.status_code == 200
    assert outputs[run.id].params_yaml == "result: ok\n"
    assert run.output_updated_at is not None
