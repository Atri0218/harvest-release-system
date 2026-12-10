"""shipment: 出库去向登记表

Revision ID: a7d3e15c9b42
Revises: f6c2a8d41e07
Create Date: 2026-11-11 16:10:00.000000

背景：合格证解决的是「能不能出」，但监管核查、市场索证、召回追溯
问的是「出了多少、发给谁、去了哪」。缺了这段，链路在开证那一刻就断了。

本表把出库单挂在证书下面：
- quantity 累计不得超过证面数量（应用层核销，作废即释放额度）
- status 只区分 shipped / voided，作废保留单据，不做物理删除
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7d3e15c9b42"
down_revision: Union[str, None] = "f6c2a8d41e07"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    if "t_shipment" in _tables():
        return
    op.create_table(
        "t_shipment",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("shipment_no", sa.String(length=32), nullable=False),
        sa.Column("certificate_id", sa.BigInteger(), nullable=False),
        sa.Column("lot_id", sa.BigInteger(), nullable=False),
        sa.Column("shipped_at", sa.DATE(), nullable=False),
        sa.Column("quantity", sa.DECIMAL(12, 2), nullable=False),
        sa.Column("quantity_unit", sa.String(length=10), nullable=False, server_default="公斤"),
        sa.Column("consignee_name", sa.String(length=120), nullable=False),
        sa.Column("consignee_type", sa.String(length=20), nullable=False, server_default="other"),
        sa.Column("consignee_contact", sa.String(length=40), nullable=True),
        sa.Column("consignee_phone", sa.String(length=30), nullable=True),
        sa.Column("destination", sa.String(length=200), nullable=True),
        sa.Column("transport_no", sa.String(length=40), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="shipped"),
        sa.Column("voided_reason", sa.String(length=255), nullable=True),
        sa.Column("voided_by", sa.String(length=40), nullable=True),
        sa.Column("voided_at", sa.DATETIME(), nullable=True),
        sa.Column("operator", sa.String(length=40), nullable=True),
        sa.Column("remark", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DATETIME(), nullable=False),
        sa.Column("updated_at", sa.DATETIME(), nullable=False),
        sa.ForeignKeyConstraint(["certificate_id"], ["t_certificate.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["lot_id"], ["t_harvest_lot.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("shipment_no"),
    )
    op.create_index("ix_t_shipment_certificate_id", "t_shipment", ["certificate_id"])
    op.create_index("ix_t_shipment_lot_id", "t_shipment", ["lot_id"])
    op.create_index("ix_shipment_cert_status", "t_shipment", ["certificate_id", "status"])
    op.create_index("ix_shipment_date_status", "t_shipment", ["shipped_at", "status"])


def downgrade() -> None:
    if "t_shipment" not in _tables():
        return
    for name in (
        "ix_shipment_date_status",
        "ix_shipment_cert_status",
        "ix_t_shipment_lot_id",
        "ix_t_shipment_certificate_id",
    ):
        op.drop_index(name, table_name="t_shipment")
    op.drop_table("t_shipment")
