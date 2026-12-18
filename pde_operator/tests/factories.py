import importlib.util
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pde_operator.config import Settings
from pde_operator.db.models.run import Run, RunStatus

CHART_ENTRYPOINT = Path(__file__).resolve().parents[1] / "charts" / "pde-operator" / "files" / "job-entrypoint.py"


def load_entrypoint():
    spec = importlib.util.spec_from_file_location("pde_job_entrypoint", CHART_ENTRYPOINT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_settings(**overrides) -> Settings:
    data = {
        "k8s_job_creation_enabled": False,
        "minio_enabled": True,
        "minio_endpoint": "http://localhost:9000",
        "minio_access_key": "pde",
        "minio_secret_key": "pdepdepde",
        "minio_bucket": "pde-artifacts",
    }
    data.update(overrides)
    return Settings(**data)


def make_run(**overrides) -> Run:
    now = datetime.now(UTC)
    data = {
        "id": uuid4(),
        "profile_id": "default",
        "status": RunStatus.IN_PROGRESS,
        "pde_image": "ghcr.io/example/pde:1",
        "pipeline_data": "https://example.com/pipeline.yaml",
        "created_at": now,
        "started_at": now,
    }
    data.update(overrides)
    return Run(**data)
