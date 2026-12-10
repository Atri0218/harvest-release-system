"""enable deterministic report verification for inspection agent

Revision ID: b7e3a9d4c2f1
Revises: f1c4a7d9b2e6
Create Date: 2026-11-16 14:00:00.000000
"""

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "b7e3a9d4c2f1"
down_revision: Union[str, None] = "f1c4a7d9b2e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    row = conn.execute(
        sa.text(
            "SELECT id, enabled_tools FROM t_agent_configuration "
            "WHERE agent_key = 'inspection' LIMIT 1"
        )
    ).first()
    if row is None:
        return
    raw_tools = row.enabled_tools
    if isinstance(raw_tools, str):
        try:
            tools = json.loads(raw_tools)
        except json.JSONDecodeError:
            tools = []
    else:
        tools = list(raw_tools or [])
    if "verify_test_reports" not in tools:
        tools.insert(0, "verify_test_reports")
    conn.execute(
        sa.text(
            "UPDATE t_agent_configuration "
            "SET enabled_tools = :tools, max_steps = GREATEST(max_steps, 4) "
            "WHERE id = :id"
        ),
        {"tools": json.dumps(tools, ensure_ascii=False), "id": row.id},
    )


def downgrade() -> None:
    conn = op.get_bind()
    row = conn.execute(
        sa.text(
            "SELECT id, enabled_tools FROM t_agent_configuration "
            "WHERE agent_key = 'inspection' LIMIT 1"
        )
    ).first()
    if row is None:
        return
    raw_tools = row.enabled_tools
    tools = json.loads(raw_tools) if isinstance(raw_tools, str) else list(raw_tools or [])
    tools = [tool for tool in tools if tool != "verify_test_reports"]
    conn.execute(
        sa.text(
            "UPDATE t_agent_configuration SET enabled_tools = :tools WHERE id = :id"
        ),
        {"tools": json.dumps(tools, ensure_ascii=False), "id": row.id},
    )
