"""replace policy skill with customer traceability skill

Revision ID: d4f8a2c7e9b3
Revises: c8d2f4a9e6b1
Create Date: 2026-11-16 20:00:00.000000
"""

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "d4f8a2c7e9b3"
down_revision: Union[str, None] = "c8d2f4a9e6b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    row = conn.execute(
        sa.text(
            "SELECT id, enabled_tools FROM t_agent_configuration "
            "WHERE agent_key = 'steward' LIMIT 1"
        )
    ).first()
    if row is None:
        return
    raw = row.enabled_tools
    tools = json.loads(raw) if isinstance(raw, str) else list(raw or [])
    tools = [tool for tool in tools if tool != "read_sop_document"]
    if "build_traceability_dossier" not in tools:
        tools.append("build_traceability_dossier")
    conn.execute(
        sa.text(
            "UPDATE t_agent_configuration SET "
            "system_prompt = :prompt, max_steps = GREATEST(max_steps, 6), "
            "enabled_tools = :tools WHERE id = :id"
        ),
        {
            "prompt": (
                "你是基地内勤助手，先判意图，再路由到用药合规、台账处置或"
                "客户索证三个 Skill。客户索证只读，不能修改业务数据；"
                "客户材料不得包含内部处置任务和工作人员账号。"
            ),
            "tools": json.dumps(tools, ensure_ascii=False),
            "id": row.id,
        },
    )


def downgrade() -> None:
    conn = op.get_bind()
    row = conn.execute(
        sa.text(
            "SELECT id, enabled_tools FROM t_agent_configuration "
            "WHERE agent_key = 'steward' LIMIT 1"
        )
    ).first()
    if row is None:
        return
    raw = row.enabled_tools
    tools = json.loads(raw) if isinstance(raw, str) else list(raw or [])
    tools = [tool for tool in tools if tool != "build_traceability_dossier"]
    if "read_sop_document" not in tools:
        tools.append("read_sop_document")
    conn.execute(
        sa.text(
            "UPDATE t_agent_configuration SET enabled_tools = :tools WHERE id = :id"
        ),
        {"tools": json.dumps(tools, ensure_ascii=False), "id": row.id},
    )
