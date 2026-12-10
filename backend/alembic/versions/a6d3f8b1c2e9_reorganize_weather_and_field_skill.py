"""move field entry into steward and replace second agent with weather

Revision ID: a6d3f8b1c2e9
Revises: e1a7c5d3f9b2
Create Date: 2026-11-17 02:00:00.000000
"""

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "a6d3f8b1c2e9"
down_revision: Union[str, None] = "e1a7c5d3f9b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    field_row = conn.execute(
        sa.text(
            "SELECT id FROM t_agent_configuration "
            "WHERE agent_key = 'field_entry' LIMIT 1"
        )
    ).first()
    weather_row = conn.execute(
        sa.text(
            "SELECT id FROM t_agent_configuration "
            "WHERE agent_key = 'weather' LIMIT 1"
        )
    ).first()
    if field_row is not None and weather_row is None:
        conn.execute(
            sa.text(
                "UPDATE t_agent_configuration SET "
                "agent_key = 'weather', name = '天气风险研判', "
                "system_prompt = :prompt, temperature = 0.10, "
                "retrieval_enabled = 0, max_steps = 3, timeout_seconds = 60, "
                "enabled_tools = :tools, enabled = 1 WHERE id = :id"
            ),
            {
                "prompt": (
                    "你是天气风险研判助手。查询默认研判地点未来 1～14 天天气，"
                    "解释降雨、大风、高温和低温对施药、采收、运输及大棚设施的影响。"
                    "必须区分大棚与露地，不得编造天气，不得直接修改采收计划或放行批次。"
                ),
                "tools": json.dumps(["get_weather_forecast"], ensure_ascii=False),
                "id": field_row.id,
            },
        )

    steward = conn.execute(
        sa.text(
            "SELECT id, enabled_tools FROM t_agent_configuration "
            "WHERE agent_key = 'steward' LIMIT 1"
        )
    ).first()
    if steward is not None:
        raw = steward.enabled_tools
        tools = json.loads(raw) if isinstance(raw, str) else list(raw or [])
        for tool in ("list_blocked_harvest_lots", "create_spray_event"):
            if tool not in tools:
                tools.append(tool)
        conn.execute(
            sa.text(
                "UPDATE t_agent_configuration SET "
                "system_prompt = :prompt, max_steps = GREATEST(max_steps, 8), "
                "enabled_tools = :tools WHERE id = :id"
            ),
            {
                "prompt": (
                    "你是基地内勤助手，先判意图，再路由到现场农事代录与标签合规、"
                    "采收批次阻断清单或客户索证三个 Skill。现场代录必须定位茬口、"
                    "核对标签并生成待确认用药草稿；阻断清单只读并生成 CSV；"
                    "客户材料不得包含内部任务和工作人员账号。"
                ),
                "tools": json.dumps(tools, ensure_ascii=False),
                "id": steward.id,
            },
        )


def downgrade() -> None:
    conn = op.get_bind()
    weather = conn.execute(
        sa.text(
            "SELECT id FROM t_agent_configuration "
            "WHERE agent_key = 'weather' LIMIT 1"
        )
    ).first()
    if weather is not None:
        conn.execute(
            sa.text(
                "UPDATE t_agent_configuration SET agent_key = 'field_entry', "
                "name = '现场农事代录与合规预检', enabled_tools = :tools "
                "WHERE id = :id"
            ),
            {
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
                "id": weather.id,
            },
        )
