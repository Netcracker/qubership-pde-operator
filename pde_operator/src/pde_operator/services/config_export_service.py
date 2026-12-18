from __future__ import annotations

from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pde_operator.db.models.profile import Profile
from pde_operator.db.models.run_template import RunTemplate
from pde_operator.db.models.scheduled_run import ScheduledRun

API_VERSION = "v1"


class _ConfigDumper(yaml.SafeDumper):
    pass


def _represent_str(dumper: yaml.SafeDumper, data: str) -> yaml.ScalarNode:
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_ConfigDumper.add_representer(str, _represent_str)


class ConfigExportService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def export_yaml(self) -> str:
        profiles = (await self._session.execute(select(Profile).order_by(Profile.id))).scalars().all()
        templates = (
            await self._session.execute(
                select(RunTemplate)
                .where(RunTemplate.template_kind == "simple")
                .order_by(RunTemplate.name, RunTemplate.id)
            )
        ).scalars().all()
        schedules = (
            await self._session.execute(select(ScheduledRun).order_by(ScheduledRun.name, ScheduledRun.id))
        ).scalars().all()

        docs = [self._profile_doc(profile) for profile in profiles]
        docs.extend(self._simple_template_doc(template) for template in templates)
        docs.extend(self._schedule_doc(schedule) for schedule in schedules)
        return yaml.dump_all(
            docs,
            Dumper=_ConfigDumper,
            sort_keys=False,
            default_flow_style=False,
            allow_unicode=True,
            width=4096,
        )

    @staticmethod
    def _profile_doc(profile: Profile) -> dict[str, Any]:
        return {
            "apiVersion": API_VERSION,
            "kind": "Profile",
            "id": profile.id,
            "pde_image": profile.pde_image,
            "env_vars": profile.env_vars or {},
            "resources": profile.resources or {},
        }

    @staticmethod
    def _compact(doc: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in doc.items() if value is not None}

    @staticmethod
    def _simple_template_doc(template: RunTemplate) -> dict[str, Any]:
        return ConfigExportService._compact({
            "apiVersion": API_VERSION,
            "kind": "SimpleRunTemplate",
            "id": str(template.id),
            "name": template.name,
            "description": template.description,
            "tags": list(template.tags) if template.tags else None,
            "profile_id": template.profile_id,
            "pipeline_data": template.pipeline_data,
            "pipeline_vars": template.pipeline_vars,
            "pipeline_vars_secure": template.pipeline_vars_secure,
            "is_dry_run": template.is_dry_run,
            "log_level": template.log_level,
            "env_vars": template.env_vars,
            "pde_image": template.pde_image,
        })

    @staticmethod
    def _schedule_doc(schedule: ScheduledRun) -> dict[str, Any]:
        return ConfigExportService._compact({
            "apiVersion": API_VERSION,
            "kind": "ScheduledRun",
            "id": str(schedule.id),
            "name": schedule.name,
            "description": schedule.description,
            "cron_expression": schedule.cron_expression,
            "timezone": schedule.timezone,
            "enabled": schedule.enabled,
            "overlap_policy": schedule.overlap_policy,
            "profile_id": schedule.profile_id,
            "pde_image": schedule.pde_image,
            "pipeline_data": schedule.pipeline_data,
            "pipeline_vars": schedule.pipeline_vars,
            "pipeline_vars_secure": schedule.pipeline_vars_secure,
            "is_dry_run": schedule.is_dry_run,
            "log_level": schedule.log_level,
            "env_vars": schedule.env_vars,
        })
