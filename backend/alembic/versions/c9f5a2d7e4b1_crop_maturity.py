"""crop cycle: 品种成熟周期预测字段

Revision ID: c9f5a2d7e4b1
Revises: b8e4f1a2c9d3
Create Date: 2026-11-15 20:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c9f5a2d7e4b1"
down_revision: Union[str, None] = "b8e4f1a2c9d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns() -> set[str]:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns("t_crop_cycle")}


def upgrade() -> None:
    existing = _columns()
    if "maturity_days_min" not in existing:
        op.add_column("t_crop_cycle", sa.Column("maturity_days_min", sa.Integer(), nullable=True))
    if "maturity_days_max" not in existing:
        op.add_column("t_crop_cycle", sa.Column("maturity_days_max", sa.Integer(), nullable=True))
    if "maturity_source" not in existing:
        op.add_column(
            "t_crop_cycle",
            sa.Column("maturity_source", sa.String(length=200), nullable=True),
        )


def downgrade() -> None:
    existing = _columns()
    for column in ("maturity_source", "maturity_days_max", "maturity_days_min"):
        if column in existing:
            op.drop_column("t_crop_cycle", column)
