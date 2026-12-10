"""replace medication skill with pesticide label review

Revision ID: e1a7c5d3f9b2
Revises: d4f8a2c7e9b3
Create Date: 2026-11-16 22:00:00.000000
"""

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "e1a7c5d3f9b2"
down_revision: Union[str, None] = "d4f8a2c7e9b3"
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
    if "review_pesticide_label" not in tools:
        tools.insert(0, "review_pesticide_label")
    conn.execute(
        sa.text(
            "UPDATE t_agent_configuration SET "
            "system_prompt = :prompt, enabled_tools = :tools WHERE id = :id"
        ),
        {
            "prompt": (
                "你是基地内勤助手，先判意图，再路由到农药标签与适用性审查、"
                "台账处置或客户索证三个 Skill。标签审查必须核对登记证版本、"
                "适用作物、剂量、次数和安全间隔期；客户索证只读。"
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
    tools = [tool for tool in tools if tool != "review_pesticide_label"]
    conn.execute(
        sa.text(
            "UPDATE t_agent_configuration SET enabled_tools = :tools WHERE id = :id"
        ),
        {"tools": json.dumps(tools, ensure_ascii=False), "id": row.id},
    )
