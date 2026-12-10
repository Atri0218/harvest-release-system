"""align t_agent_run.agent_type with model (length 30 + index)

b7c41d92e8a3 建列时写成 String(40) 且漏了索引，模型却是 String(30) index=True，
导致 `alembic check` 一直报漂移、CI 的迁移检查必挂。这里补齐。

Revision ID: d4a7e13c5b82
Revises: c3d81a4f902e
Create Date: 2026-11-09 21:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4a7e13c5b82"
down_revision: Union[str, None] = "c3d81a4f902e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "t_agent_run"
COLUMN = "agent_type"
INDEX = "ix_t_agent_run_agent_type"


def _column_length() -> int | None:
    bind = op.get_bind()
    for col in sa.inspect(bind).get_columns(TABLE):
        if col["name"] == COLUMN:
            return getattr(col["type"], "length", None)
    return None


def _index_names() -> set[str]:
    bind = op.get_bind()
    return {idx["name"] for idx in sa.inspect(bind).get_indexes(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if TABLE not in insp.get_table_names():
        return
    current = _column_length()
    if current is not None and current != 30:
        # 缩窄前先截断历史脏值，避免 MySQL 因超长数据报错中断迁移
        op.execute(f"UPDATE {TABLE} SET {COLUMN} = LEFT({COLUMN}, 30)")
        op.alter_column(
            TABLE,
            COLUMN,
            existing_type=sa.String(length=current),
            type_=sa.String(length=30),
            existing_nullable=False,
            existing_server_default="supervisor",
        )
    if INDEX not in _index_names():
        op.create_index(INDEX, TABLE, [COLUMN], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if TABLE not in insp.get_table_names():
        return
    if INDEX in _index_names():
        op.drop_index(INDEX, table_name=TABLE)
    if _column_length() == 30:
        op.alter_column(
            TABLE,
            COLUMN,
            existing_type=sa.String(length=30),
            type_=sa.String(length=40),
            existing_nullable=False,
            existing_server_default="supervisor",
        )
