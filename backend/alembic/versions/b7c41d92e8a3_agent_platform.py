"""agent platform: run type, trace url, pending actions

Revision ID: b7c41d92e8a3
Revises: 27df611a5049
Create Date: 2026-11-09 15:55:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7c41d92e8a3"
down_revision: Union[str, None] = "27df611a5049"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set[str]:
    bind = op.get_bind()
    return {col["name"] for col in sa.inspect(bind).get_columns(table)}


def _tables() -> set[str]:
    bind = op.get_bind()
    return set(sa.inspect(bind).get_table_names())


def upgrade() -> None:
    existing = _columns("t_agent_run")
    if "agent_type" not in existing:
        op.add_column(
            "t_agent_run",
            sa.Column("agent_type", sa.String(length=40), nullable=False, server_default="supervisor"),
        )
    if "trace_url" not in existing:
        op.add_column("t_agent_run", sa.Column("trace_url", sa.String(length=255), nullable=True))

    if "t_agent_pending_action" not in _tables():
        op.create_table(
            "t_agent_pending_action",
            sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column("token", sa.String(length=64), nullable=False),
            sa.Column("run_id", sa.BigInteger(), nullable=True),
            sa.Column("user_id", sa.BigInteger(), nullable=False),
            sa.Column("tool_name", sa.String(length=80), nullable=False),
            sa.Column("action_type", sa.String(length=40), nullable=False),
            sa.Column("target_type", sa.String(length=40), nullable=False),
            sa.Column("target_id", sa.String(length=64), nullable=False),
            sa.Column("payload_json", sa.JSON(), nullable=False),
            sa.Column("preview_json", sa.JSON(), nullable=False),
            sa.Column("undo_json", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=True),
            sa.Column("executed_at", sa.DateTime(), nullable=True),
            sa.Column("executed_by", sa.String(length=50), nullable=True),
            sa.Column("undone_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_t_agent_pending_action_token", "t_agent_pending_action", ["token"], unique=True)
        op.create_index("ix_t_agent_pending_action_run_id", "t_agent_pending_action", ["run_id"])
        op.create_index("ix_t_agent_pending_action_user_id", "t_agent_pending_action", ["user_id"])


def downgrade() -> None:
    if "t_agent_pending_action" in _tables():
        op.drop_table("t_agent_pending_action")
    existing = _columns("t_agent_run")
    if "trace_url" in existing:
        op.drop_column("t_agent_run", "trace_url")
    if "agent_type" in existing:
        op.drop_column("t_agent_run", "agent_type")
