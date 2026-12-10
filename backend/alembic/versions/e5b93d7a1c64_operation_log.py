"""operation log: 用户行为流水

Revision ID: e5b93d7a1c64
Revises: d4a7e13c5b82
Create Date: 2026-11-10 11:30:00.000000

与 t_audit_log 的分工：这张表按请求记录「谁访问了什么、结果如何」，
写入频率高、按时间淘汰；t_audit_log 记录业务对象的变更内容，长期保留。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5b93d7a1c64"
down_revision: Union[str, None] = "d4a7e13c5b82"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set[str]:
    bind = op.get_bind()
    return set(sa.inspect(bind).get_table_names())


def upgrade() -> None:
    if "t_operation_log" in _tables():
        return
    op.create_table(
        "t_operation_log",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("request_id", sa.String(length=40), nullable=True),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("username", sa.String(length=50), nullable=True),
        sa.Column("role", sa.String(length=20), nullable=True),
        sa.Column("action", sa.String(length=60), nullable=False),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=False),
        sa.Column("query", sa.String(length=500), nullable=True),
        sa.Column("status_code", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("result", sa.String(length=20), nullable=False, server_default="success"),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("client_ip", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("entity_type", sa.String(length=40), nullable=True),
        sa.Column("entity_id", sa.String(length=64), nullable=True),
        sa.Column("detail_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_oplog_created", "t_operation_log", ["created_at"])
    op.create_index("ix_oplog_user_created", "t_operation_log", ["user_id", "created_at"])
    op.create_index("ix_oplog_action_created", "t_operation_log", ["action", "created_at"])
    op.create_index("ix_oplog_result_created", "t_operation_log", ["result", "created_at"])
    op.create_index("ix_oplog_request", "t_operation_log", ["request_id"])


def downgrade() -> None:
    if "t_operation_log" in _tables():
        op.drop_table("t_operation_log")
