"""crop variety profiles: 品种成熟周期主数据

Revision ID: d1a4c7e9f2b6
Revises: c9f5a2d7e4b1
Create Date: 2026-11-15 22:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "d1a4c7e9f2b6"
down_revision: Union[str, None] = "c9f5a2d7e4b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set[str]:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table)}


def _indexes(table: str) -> set[str]:
    return {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    if "t_crop_variety_profile" not in _tables():
        op.create_table(
            "t_crop_variety_profile",
            sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column("crop_code", sa.String(length=40), nullable=False),
            sa.Column("crop_name", sa.String(length=40), nullable=False),
            sa.Column("variety", sa.String(length=40), nullable=False),
            sa.Column(
                "cultivation_type",
                sa.String(length=20),
                nullable=False,
                server_default="greenhouse",
            ),
            sa.Column(
                "maturity_basis",
                sa.String(length=20),
                nullable=False,
                server_default="transplant",
            ),
            sa.Column("maturity_days_min", sa.Integer(), nullable=False),
            sa.Column("maturity_days_max", sa.Integer(), nullable=False),
            sa.Column(
                "harvest_type",
                sa.String(length=20),
                nullable=False,
                server_default="single",
            ),
            sa.Column("season", sa.String(length=40), nullable=False, server_default="不限"),
            sa.Column(
                "region",
                sa.String(length=80),
                nullable=False,
                server_default="安徽省太和县",
            ),
            sa.Column("source_doc", sa.String(length=255), nullable=False),
            sa.Column("source_page", sa.String(length=40), nullable=True),
            sa.Column(
                "source_version",
                sa.String(length=40),
                nullable=False,
                server_default="v1",
            ),
            sa.Column("status", sa.SmallInteger(), nullable=False, server_default="1"),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DATETIME(), nullable=False),
            sa.Column("updated_at", sa.DATETIME(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "crop_code",
                "variety",
                "cultivation_type",
                "season",
                "region",
                "source_version",
                name="uq_crop_variety_profile",
            ),
        )
    if "ix_crop_variety_profile_crop" not in _indexes("t_crop_variety_profile"):
        op.create_index(
            "ix_crop_variety_profile_crop",
            "t_crop_variety_profile",
            ["crop_code", "status"],
        )

    cycle_columns = _columns("t_crop_cycle")
    if "variety_profile_id" not in cycle_columns:
        op.add_column(
            "t_crop_cycle",
            sa.Column("variety_profile_id", sa.BigInteger(), nullable=True),
        )
    if "ix_t_crop_cycle_variety_profile_id" not in _indexes("t_crop_cycle"):
        op.create_index(
            "ix_t_crop_cycle_variety_profile_id",
            "t_crop_cycle",
            ["variety_profile_id"],
        )

    bind = op.get_bind()
    legacy = bind.execute(
        sa.text(
            "SELECT id, crop_code, crop_name, variety, season, plant_date, "
            "maturity_days_min, maturity_days_max, maturity_source, created_at "
            "FROM t_crop_cycle "
            "WHERE variety_profile_id IS NULL "
            "AND maturity_days_min IS NOT NULL AND maturity_days_max IS NOT NULL"
        )
    ).mappings()
    for row in legacy:
        created_at = row["created_at"] or sa.func.now()
        inserted = bind.execute(
            sa.text(
                "INSERT INTO t_crop_variety_profile "
                "(crop_code, crop_name, variety, cultivation_type, maturity_basis, "
                "maturity_days_min, maturity_days_max, harvest_type, season, region, "
                "source_doc, source_version, status, notes, created_at, updated_at) "
                "VALUES (:crop_code, :crop_name, :variety, 'greenhouse', 'transplant', "
                ":min_days, :max_days, 'single', :season, '安徽省太和县', "
                ":source_doc, :source_version, 1, :notes, :created_at, :updated_at)"
            ),
            {
                "crop_code": row["crop_code"],
                "crop_name": row["crop_name"],
                "variety": row["variety"] or "通用",
                "min_days": row["maturity_days_min"],
                "max_days": row["maturity_days_max"],
                "season": row["season"] or "不限",
                "source_doc": row["maturity_source"] or "历史茬口迁移",
                "source_version": f"legacy-cycle-{row['id']}",
                "notes": "由茬口级历史成熟周期字段迁移，耕地方式与生育起点待复核",
                "created_at": created_at,
                "updated_at": created_at,
            },
        )
        bind.execute(
            sa.text(
                "UPDATE t_crop_cycle SET variety_profile_id = :profile_id WHERE id = :cycle_id"
            ),
            {"profile_id": inserted.lastrowid, "cycle_id": row["id"]},
        )

    foreign_keys = {
        fk.get("name") for fk in sa.inspect(bind).get_foreign_keys("t_crop_cycle")
    }
    if "fk_t_crop_cycle_variety_profile" not in foreign_keys:
        op.create_foreign_key(
            "fk_t_crop_cycle_variety_profile",
            "t_crop_cycle",
            "t_crop_variety_profile",
            ["variety_profile_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    foreign_keys = {
        fk.get("name") for fk in sa.inspect(op.get_bind()).get_foreign_keys("t_crop_cycle")
    }
    if "fk_t_crop_cycle_variety_profile" in foreign_keys:
        op.drop_constraint(
            "fk_t_crop_cycle_variety_profile",
            "t_crop_cycle",
            type_="foreignkey",
        )
    if "ix_t_crop_cycle_variety_profile_id" in _indexes("t_crop_cycle"):
        op.drop_index("ix_t_crop_cycle_variety_profile_id", table_name="t_crop_cycle")
    if "variety_profile_id" in _columns("t_crop_cycle"):
        op.drop_column("t_crop_cycle", "variety_profile_id")
    if "t_crop_variety_profile" in _tables():
        op.drop_table("t_crop_variety_profile")
