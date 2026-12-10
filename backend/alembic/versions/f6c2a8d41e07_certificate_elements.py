"""certificate: 合格证要素、防伪码与批次数量

Revision ID: f6c2a8d41e07
Revises: e5b93d7a1c64
Create Date: 2026-11-11 14:40:00.000000

背景：原 t_certificate 只存了一个证号，证面上该有的承诺主体、产品、数量、
检测摘要全都没有，批次表也没有数量字段——这样的「合格证」在现实里开不出来。
本次补齐三张表的要素：

- t_base        承诺主体信息（产地、生产者、联系方式、信用代码）
- t_harvest_lot 采收数量（证面必填项）
- t_certificate 证面要素快照 + 扫码防伪码

快照是「开证时点不可变」的保证：之后基地改名或批次数量调整，
已签发证书的证面内容不会被追溯篡改。

历史证书（本次迁移前签发）没有快照来源，只回填防伪码并标记 legacy，
打印时会提示证面要素不完整。
"""
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f6c2a8d41e07"
down_revision: Union[str, None] = "e5b93d7a1c64"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set[str]:
    bind = op.get_bind()
    return {col["name"] for col in sa.inspect(bind).get_columns(table)}


def _indexes(table: str) -> set[str]:
    bind = op.get_bind()
    return {idx["name"] for idx in sa.inspect(bind).get_indexes(table)}


def upgrade() -> None:
    base_cols = _columns("t_base")
    for name, column in (
        ("address", sa.String(length=200)),
        ("contact_name", sa.String(length=40)),
        ("contact_phone", sa.String(length=30)),
        ("credit_code", sa.String(length=32)),
    ):
        if name not in base_cols:
            op.add_column("t_base", sa.Column(name, column, nullable=True))

    lot_cols = _columns("t_harvest_lot")
    if "quantity" not in lot_cols:
        op.add_column("t_harvest_lot", sa.Column("quantity", sa.DECIMAL(12, 2), nullable=True))
    if "quantity_unit" not in lot_cols:
        op.add_column(
            "t_harvest_lot",
            sa.Column("quantity_unit", sa.String(length=10), nullable=False, server_default="公斤"),
        )

    cert_cols = _columns("t_certificate")
    if "snapshot_json" not in cert_cols:
        op.add_column("t_certificate", sa.Column("snapshot_json", sa.JSON(), nullable=True))
    if "verify_code" not in cert_cols:
        op.add_column("t_certificate", sa.Column("verify_code", sa.String(length=32), nullable=True))

    bind = op.get_bind()
    legacy_ids = [
        row[0]
        for row in bind.execute(
            sa.text("SELECT id FROM t_certificate WHERE verify_code IS NULL OR verify_code = ''")
        ).fetchall()
    ]
    for cert_id in legacy_ids:
        bind.execute(
            sa.text("UPDATE t_certificate SET verify_code = :code WHERE id = :id"),
            {"code": uuid.uuid4().hex[:16], "id": cert_id},
        )
    bind.execute(
        sa.text(
            "UPDATE t_certificate SET snapshot_json = :payload "
            "WHERE snapshot_json IS NULL OR JSON_LENGTH(snapshot_json) = 0"
        ),
        {"payload": '{"legacy": true}'},
    )

    op.alter_column(
        "t_certificate",
        "snapshot_json",
        existing_type=sa.JSON(),
        nullable=False,
    )
    op.alter_column(
        "t_certificate",
        "verify_code",
        existing_type=sa.String(length=32),
        nullable=False,
    )
    if "ix_t_certificate_verify_code" not in _indexes("t_certificate"):
        op.create_index("ix_t_certificate_verify_code", "t_certificate", ["verify_code"], unique=True)


def downgrade() -> None:
    if "ix_t_certificate_verify_code" in _indexes("t_certificate"):
        op.drop_index("ix_t_certificate_verify_code", table_name="t_certificate")

    cert_cols = _columns("t_certificate")
    if "verify_code" in cert_cols:
        op.drop_column("t_certificate", "verify_code")
    if "snapshot_json" in cert_cols:
        op.drop_column("t_certificate", "snapshot_json")

    lot_cols = _columns("t_harvest_lot")
    if "quantity_unit" in lot_cols:
        op.drop_column("t_harvest_lot", "quantity_unit")
    if "quantity" in lot_cols:
        op.drop_column("t_harvest_lot", "quantity")

    base_cols = _columns("t_base")
    for name in ("credit_code", "contact_phone", "contact_name", "address"):
        if name in base_cols:
            op.drop_column("t_base", name)
