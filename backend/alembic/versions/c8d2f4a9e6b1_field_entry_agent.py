"""replace inspection agent with field entry and compliance precheck

Revision ID: c8d2f4a9e6b1
Revises: b7e3a9d4c2f1
Create Date: 2026-11-16 18:00:00.000000
"""

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c8d2f4a9e6b1"
down_revision: Union[str, None] = "b7e3a9d4c2f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SYSTEM_PROMPT = """你是「现场农事代录与合规预检」助手。
把现场口述整理为用药记录草稿，先定位地块和茬口，再核对登记证、适用作物、
剂量、使用次数和安全间隔期。缺日期、地块、药剂或剂量时主动追问，不得编造。
信息齐备后生成待确认预览，确认前不得声称已写入。所有数字必须来自用户原话
或工具结果；预检风险要明确提示，但不能篡改原始记录。"""


def upgrade() -> None:
    conn = op.get_bind()
    field_row = conn.execute(
        sa.text(
            "SELECT id FROM t_agent_configuration WHERE agent_key = 'field_entry' LIMIT 1"
        )
    ).first()
    if field_row is not None:
        return
    row = conn.execute(
        sa.text(
            "SELECT id FROM t_agent_configuration WHERE agent_key = 'inspection' LIMIT 1"
        )
    ).first()
    if row is None:
        return
    conn.execute(
        sa.text(
            "UPDATE t_agent_configuration SET "
            "agent_key = 'field_entry', name = '现场农事代录与合规预检', "
            "system_prompt = :prompt, temperature = 0.10, retrieval_enabled = 1, "
            "max_steps = 6, timeout_seconds = 120, enabled_tools = :tools, enabled = 1 "
            "WHERE id = :id"
        ),
        {
            "prompt": SYSTEM_PROMPT,
            "tools": json.dumps(
                [
                    "find_cycles",
                    "list_recent_sprays",
                    "get_pesticide_registration",
                    "search_knowledge",
                    "create_spray_event",
                ],
                ensure_ascii=False,
            ),
            "id": row.id,
        },
    )


def downgrade() -> None:
    conn = op.get_bind()
    row = conn.execute(
        sa.text(
            "SELECT id FROM t_agent_configuration WHERE agent_key = 'field_entry' LIMIT 1"
        )
    ).first()
    if row is None:
        return
    conn.execute(
        sa.text(
            "UPDATE t_agent_configuration SET agent_key = 'inspection', "
            "name = '检测报告批量核验', enabled_tools = :tools WHERE id = :id"
        ),
        {
            "tools": json.dumps(
                [
                    "verify_test_reports",
                    "list_residue_tests",
                    "query_residue_statistics",
                    "list_harvest_lots",
                    "get_lot_check",
                    "list_corrective_tasks",
                    "rerun_lot_check",
                    "search_knowledge",
                ]
            ),
            "id": row.id,
        },
    )
