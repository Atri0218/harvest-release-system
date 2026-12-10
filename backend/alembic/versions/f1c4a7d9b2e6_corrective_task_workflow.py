"""corrective task field handling and QC review workflow

Revision ID: f1c4a7d9b2e6
Revises: e2b8c4d6f1a3
Create Date: 2026-11-16 10:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f1c4a7d9b2e6"
down_revision: Union[str, None] = "e2b8c4d6f1a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns() -> set[str]:
    return {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns("t_corrective_task")
    }


def upgrade() -> None:
    columns = _columns()
    additions = {
        "handling_result": sa.Column("handling_result", sa.Text(), nullable=True),
        "submitted_by": sa.Column("submitted_by", sa.String(length=40), nullable=True),
        "submitted_at": sa.Column("submitted_at", sa.DATETIME(), nullable=True),
        "reviewed_by": sa.Column("reviewed_by", sa.String(length=40), nullable=True),
        "reviewed_at": sa.Column("reviewed_at", sa.DATETIME(), nullable=True),
        "review_note": sa.Column("review_note", sa.Text(), nullable=True),
    }
    for name, column in additions.items():
        if name not in columns:
            op.add_column("t_corrective_task", column)


def downgrade() -> None:
    columns = _columns()
    for name in (
        "review_note",
        "reviewed_at",
        "reviewed_by",
        "submitted_at",
        "submitted_by",
        "handling_result",
    ):
        if name in columns:
            op.drop_column("t_corrective_task", name)
