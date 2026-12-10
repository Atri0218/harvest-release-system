"""agent artifacts: 报告与导出文件的归属登记

Revision ID: c3d81a4f902e
Revises: b7c41d92e8a3
Create Date: 2026-11-09 21:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3d81a4f902e"
down_revision: Union[str, None] = "b7c41d92e8a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set[str]:
    bind = op.get_bind()
    return set(sa.inspect(bind).get_table_names())


def upgrade() -> None:
    if "t_agent_artifact" in _tables():
        return
    op.create_table(
        "t_agent_artifact",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False, server_default="report"),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_t_agent_artifact_filename", "t_agent_artifact", ["filename"], unique=True)
    op.create_index("ix_t_agent_artifact_run_id", "t_agent_artifact", ["run_id"])
    op.create_index("ix_t_agent_artifact_user_id", "t_agent_artifact", ["user_id"])


def downgrade() -> None:
    if "t_agent_artifact" in _tables():
        op.drop_table("t_agent_artifact")
