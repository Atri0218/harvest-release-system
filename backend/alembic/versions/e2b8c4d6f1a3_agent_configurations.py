"""agent configurations: 每个业务 Agent 独立编排

Revision ID: e2b8c4d6f1a3
Revises: d1a4c7e9f2b6
Create Date: 2026-11-15 23:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "e2b8c4d6f1a3"
down_revision: Union[str, None] = "d1a4c7e9f2b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns() -> set[str]:
    return {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns("t_agent_configuration")
    }


def _indexes() -> set[str]:
    return {
        index["name"]
        for index in sa.inspect(op.get_bind()).get_indexes("t_agent_configuration")
    }


def upgrade() -> None:
    if "agent_key" not in _columns():
        op.add_column(
            "t_agent_configuration",
            sa.Column(
                "agent_key",
                sa.String(length=40),
                nullable=False,
                server_default="supervisor",
            ),
        )
    if "enabled" not in _columns():
        op.add_column(
            "t_agent_configuration",
            sa.Column("enabled", sa.Integer(), nullable=False, server_default="1"),
        )
    op.execute(
        "UPDATE t_agent_configuration SET agent_key = 'supervisor' "
        "WHERE agent_key IS NULL OR agent_key = ''"
    )
    if "ix_t_agent_configuration_agent_key" not in _indexes():
        op.create_index(
            "ix_t_agent_configuration_agent_key",
            "t_agent_configuration",
            ["agent_key"],
            unique=True,
        )

    definitions = [
        (
            "harvest",
            "采收批次预测与上报",
            "你是采收批次预测与上报助手。只使用已关联成熟周期档案和已确认用药记录。"
            "普通预测查询候选后直接总结；写批次前必须预览并由生产统计员确认。"
            "不得猜测成熟日期，不得自动放行。",
            '["list_harvest_candidates","create_harvest_lot_from_forecast"]',
            0.1,
            0,
            5,
            60,
        ),
        (
            "inspection",
            "检测报告批量核验",
            "你是检测核验助手。按计划查询检测、批次和处置事实，识别超标和缺失证据，"
            "生成报告时只能使用工具返回的真实数据。",
            '["list_residue_tests","query_residue_statistics","list_harvest_lots",'
            '"get_lot_check","list_corrective_tasks","rerun_lot_check","search_knowledge"]',
            0.1,
            1,
            8,
            90,
        ),
        (
            "steward",
            "基地内勤助手",
            "你是基地内勤助手。先判断问题属于用药合规、台账处置还是制度问答，"
            "再使用对应 Skill；制度回答必须有真实知识库依据。",
            '["find_cycles","list_recent_sprays","get_pesticide_registration",'
            '"search_knowledge","list_harvest_lots","get_lot_check",'
            '"list_corrective_tasks","read_sop_document"]',
            0.1,
            1,
            6,
            60,
        ),
    ]
    bind = op.get_bind()
    for key, name, prompt, tools_json, temperature, retrieval, max_steps, timeout in definitions:
        bind.execute(
            sa.text(
                "INSERT INTO t_agent_configuration "
                "(agent_key, name, system_prompt, model_service_id, temperature, "
                "retrieval_enabled, max_steps, timeout_seconds, enabled_tools, "
                "enabled, is_default, created_at, updated_at) "
                "SELECT :agent_key, :name, :prompt, "
                "(SELECT id FROM t_model_service WHERE enabled = 1 "
                " ORDER BY is_default DESC, id LIMIT 1), "
                ":temperature, :retrieval, :max_steps, :timeout, :tools_json, 1, 0, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP "
                "WHERE NOT EXISTS (SELECT 1 FROM t_agent_configuration "
                "WHERE agent_key = :agent_key)"
            ),
            {
                "agent_key": key,
                "name": name,
                "prompt": prompt,
                "temperature": temperature,
                "retrieval": retrieval,
                "max_steps": max_steps,
                "timeout": timeout,
                "tools_json": tools_json,
            },
        )


def downgrade() -> None:
    if "ix_t_agent_configuration_agent_key" in _indexes():
        op.drop_index(
            "ix_t_agent_configuration_agent_key",
            table_name="t_agent_configuration",
        )
    if "agent_key" in _columns():
        op.drop_column("t_agent_configuration", "agent_key")
    if "enabled" in _columns():
        op.drop_column("t_agent_configuration", "enabled")
