"""业务 Agent 的可编辑运行配置。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent import AgentConfiguration, ModelService


def get_runtime_config(
    db: Session,
    agent_key: str,
) -> tuple[AgentConfiguration | None, ModelService | None]:
    config = db.scalar(
        select(AgentConfiguration).where(AgentConfiguration.agent_key == agent_key)
    )
    if config is None:
        return None, None
    service = (
        db.get(ModelService, config.model_service_id)
        if config.model_service_id
        else None
    )
    return config, service


__all__ = ["get_runtime_config"]
