"""residue test reports: 报告主表、样品、附件与 QC 复核

Revision ID: b8e4f1a2c9d3
Revises: a7d3e15c9b42
Create Date: 2026-11-15 18:00:00.000000
"""

from typing import Sequence, Union
import uuid

import sqlalchemy as sa
from alembic import op


revision: str = "b8e4f1a2c9d3"
down_revision: Union[str, None] = "a7d3e15c9b42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set[str]:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table)}


def _indexes(table: str) -> set[str]:
    return {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    if "t_residue_test_report" not in _tables():
        op.create_table(
            "t_residue_test_report",
            sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column("lot_id", sa.BigInteger(), nullable=False),
            sa.Column("report_no", sa.String(length=64), nullable=False),
            sa.Column("lab_name", sa.String(length=120), nullable=True),
            sa.Column("sample_no", sa.String(length=64), nullable=False),
            sa.Column("sampled_at", sa.DATETIME(), nullable=True),
            sa.Column("sampled_by", sa.String(length=80), nullable=True),
            sa.Column("sample_location", sa.String(length=120), nullable=True),
            sa.Column("sampling_method", sa.String(length=120), nullable=True),
            sa.Column("received_at", sa.DATETIME(), nullable=True),
            sa.Column("reported_at", sa.DATETIME(), nullable=True),
            sa.Column(
                "source_type",
                sa.String(length=20),
                nullable=False,
                server_default="lab",
            ),
            sa.Column("attachment_name", sa.String(length=255), nullable=True),
            sa.Column("attachment_path", sa.String(length=500), nullable=True),
            sa.Column("attachment_size", sa.Integer(), nullable=True),
            sa.Column("remarks", sa.Text(), nullable=True),
            sa.Column(
                "status",
                sa.String(length=20),
                nullable=False,
                server_default="pending_review",
            ),
            sa.Column("submitted_by", sa.String(length=50), nullable=True),
            sa.Column("submitted_at", sa.DATETIME(), nullable=False),
            sa.Column("reviewed_by", sa.String(length=50), nullable=True),
            sa.Column("reviewed_at", sa.DATETIME(), nullable=True),
            sa.Column("review_note", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DATETIME(), nullable=False),
            sa.Column("updated_at", sa.DATETIME(), nullable=False),
            sa.ForeignKeyConstraint(["lot_id"], ["t_harvest_lot.id"], ondelete="RESTRICT"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "lab_name",
                "report_no",
                name="uq_residue_report_lab_no",
            ),
        )
    if "ix_residue_report_lot_status" not in _indexes("t_residue_test_report"):
        op.create_index(
            "ix_residue_report_lot_status",
            "t_residue_test_report",
            ["lot_id", "status"],
        )
    if "ix_residue_report_sample" not in _indexes("t_residue_test_report"):
        op.create_index(
            "ix_residue_report_sample",
            "t_residue_test_report",
            ["sample_no"],
        )
    if "ix_t_residue_test_report_lot_id" not in _indexes("t_residue_test_report"):
        op.create_index(
            "ix_t_residue_test_report_lot_id",
            "t_residue_test_report",
            ["lot_id"],
        )

    residue_columns = _columns("t_residue_test")
    if "report_id" not in residue_columns:
        op.add_column("t_residue_test", sa.Column("report_id", sa.BigInteger(), nullable=True))
    if "detection_limit" not in residue_columns:
        op.add_column(
            "t_residue_test",
            sa.Column("detection_limit", sa.DECIMAL(12, 4), nullable=True),
        )
    if "below_detection" not in residue_columns:
        op.add_column(
            "t_residue_test",
            sa.Column(
                "below_detection",
                sa.SmallInteger(),
                nullable=False,
                server_default="0",
            ),
        )
    if "method" not in residue_columns:
        op.add_column(
            "t_residue_test",
            sa.Column("method", sa.String(length=120), nullable=True),
        )
    if "ix_t_residue_test_report_id" not in _indexes("t_residue_test"):
        op.create_index("ix_t_residue_test_report_id", "t_residue_test", ["report_id"])

    bind = op.get_bind()
    legacy_rows = bind.execute(
        sa.text(
            "SELECT id, lot_id, tested_at, item, source, report_no, created_at "
            "FROM t_residue_test WHERE report_id IS NULL"
        )
    ).mappings()
    for row in legacy_rows:
        created_at = row["created_at"] or sa.func.now()
        report_no = f"LEGACY-{row['id']}-{uuid.uuid4().hex[:8].upper()}"
        result = bind.execute(
            sa.text(
                "INSERT INTO t_residue_test_report "
                "(lot_id, report_no, lab_name, sample_no, sampled_at, source_type, status, "
                "submitted_by, submitted_at, reviewed_by, reviewed_at, review_note, "
                "remarks, created_at, updated_at) "
                "VALUES (:lot_id, :report_no, :lab_name, :sample_no, :sampled_at, "
                ":source_type, 'approved', 'migration', :submitted_at, 'migration', "
                ":reviewed_at, '历史检测记录自动迁移', :remarks, :created_at, :updated_at)"
            ),
            {
                "lot_id": row["lot_id"],
                "report_no": report_no,
                "lab_name": row["source"] or "历史检测记录",
                "sample_no": f"LEGACY-SAMPLE-{row['id']}",
                "sampled_at": row["tested_at"],
                "source_type": "rapid" if row["source"] == "rapid" else "lab",
                "submitted_at": created_at,
                "reviewed_at": created_at,
                "remarks": (
                    f"原报告号：{row['report_no']}；原检测项目：{row['item']}"
                    if row["report_no"]
                    else f"原检测项目：{row['item']}"
                ),
                "created_at": created_at,
                "updated_at": created_at,
            },
        )
        bind.execute(
            sa.text(
                "UPDATE t_residue_test SET report_id = :report_id WHERE id = :test_id"
            ),
            {
                "report_id": result.lastrowid,
                "test_id": row["id"],
            },
        )

    foreign_keys = {
        fk.get("name") for fk in sa.inspect(bind).get_foreign_keys("t_residue_test")
    }
    if "fk_t_residue_test_report_id" not in foreign_keys:
        op.create_foreign_key(
            "fk_t_residue_test_report_id",
            "t_residue_test",
            "t_residue_test_report",
            ["report_id"],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    foreign_keys = {
        fk.get("name") for fk in sa.inspect(op.get_bind()).get_foreign_keys("t_residue_test")
    }
    if "fk_t_residue_test_report_id" in foreign_keys:
        op.drop_constraint(
            "fk_t_residue_test_report_id",
            "t_residue_test",
            type_="foreignkey",
        )
    if "ix_t_residue_test_report_id" in _indexes("t_residue_test"):
        op.drop_index("ix_t_residue_test_report_id", table_name="t_residue_test")
    for column in ("method", "below_detection", "detection_limit", "report_id"):
        if column in _columns("t_residue_test"):
            op.drop_column("t_residue_test", column)
    if "t_residue_test_report" in _tables():
        op.drop_table("t_residue_test_report")
