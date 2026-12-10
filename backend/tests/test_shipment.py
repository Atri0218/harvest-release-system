from datetime import date
from decimal import Decimal

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.core.database import Base
from app.core.exceptions import AppError
from app.models.business import (
    Certificate,
    CropCycle,
    HarvestLot,
    Plot,
    ShipmentRecord,
    Site,
)
from app.models.mixins import utcnow
from app.models.system import User
from app.schemas.shipment import ShipmentCreate, ShipmentVoid
from app.schemas.business import ResidueTestCreate
from app.services.release_service import add_residue_test
from app.services.shipment_service import (
    certificate_ledger,
    create_shipment,
    list_pending_certificates,
    remaining_quantity,
    shipment_stats,
    void_shipment,
)


@compiles(TINYINT, "sqlite")
def _tinyint(_: TINYINT, __: object, **___: object) -> str:
    return "INTEGER"


@compiles(BigInteger, "sqlite")
def _bigint(_: BigInteger, __: object, **___: object) -> str:
    return "INTEGER"


def _seed(db: Session, *, quantity: str = "320.00", lot_status: str = "released"):
    site = Site(
        base_code="S-01",
        base_name="出库测试基地",
        status=1,
        address="测试省测试市测试村",
        contact_name="张三",
        contact_phone="13800000000",
    )
    db.add(site)
    db.flush()
    plot = Plot(base_id=site.id, plot_code="S-A01", name="一号棚", status=1)
    db.add(plot)
    db.flush()
    cycle = CropCycle(plot_id=plot.id, crop_code="TOMATO", crop_name="番茄", season="秋冬")
    db.add(cycle)
    db.flush()
    user = User(
        username="admin",
        display_name="管理员",
        password_hash="unused",
        role="admin",
        base_id=site.id,
        status=1,
    )
    db.add(user)
    db.flush()
    lot = HarvestLot(
        lot_no="H-S-001",
        crop_cycle_id=cycle.id,
        planned_harvest_date=date(2026, 11, 8),
        actual_harvest_date=date(2026, 11, 8),
        quantity=Decimal(quantity),
        quantity_unit="公斤",
        status=lot_status,
        release_by="qc",
        released_at=utcnow(),
    )
    db.add(lot)
    db.flush()
    certificate = Certificate(
        cert_no="QC-20261108-TEST01",
        lot_id=lot.id,
        status="issued",
        check_result={},
        snapshot_json={"quantity": quantity, "quantity_unit": "公斤"},
        verify_code="shipverify000001",
        issuer="qc",
        issued_at=utcnow(),
    )
    db.add(certificate)
    db.commit()
    return user, lot, certificate


def _payload(certificate_id: int, quantity: str, **kwargs) -> ShipmentCreate:
    data = {
        "certificate_id": certificate_id,
        "shipped_at": date(2026, 11, 9),
        "quantity": Decimal(quantity),
        "consignee_name": "城北农产品批发市场",
        "consignee_type": "wholesale_market",
        "destination": "测试市城北市场 A12 档",
    }
    data.update(kwargs)
    return ShipmentCreate(**data)


def _fresh_engine():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def test_shipment_deducts_quantity_and_blocks_overflow() -> None:
    engine = _fresh_engine()
    with Session(engine) as db:
        user, lot, certificate = _seed(db)

        first = create_shipment(db, _payload(certificate.id, "200"), user)
        assert first.shipment_no.startswith("SH-")
        assert first.quantity == Decimal("200.00")
        assert first.cert_no == certificate.cert_no
        assert first.lot_no == lot.lot_no
        assert remaining_quantity(db, certificate, lot) == Decimal("120.00")

        # 超量必须被拦住，且错误里带上剩余额度方便现场改单
        try:
            create_shipment(db, _payload(certificate.id, "150"), user)
        except AppError as exc:
            assert exc.code == "SHIPMENT_QUANTITY_EXCEEDED"
            assert exc.details["remaining_quantity"] == "120.00"
        else:  # pragma: no cover
            raise AssertionError("超量出库未被拦截")

        second = create_shipment(db, _payload(certificate.id, "120"), user)
        assert second.quantity == Decimal("120.00")
        db.refresh(lot)
        # 证面数量出满，批次自动推进为已采收，避免「货卖完还挂在已放行」
        assert lot.status == "harvested"


def test_shipment_void_releases_quota_and_reopens_lot() -> None:
    engine = _fresh_engine()
    with Session(engine) as db:
        user, lot, certificate = _seed(db, quantity="100.00")
        record = create_shipment(db, _payload(certificate.id, "100"), user)
        db.refresh(lot)
        assert lot.status == "harvested"

        voided = void_shipment(
            db,
            db.get(ShipmentRecord, record.id),
            ShipmentVoid(reason="收货方临时取消"),
            user,
        )
        assert voided.status == "voided"
        assert voided.voided_by == "admin"
        db.refresh(lot)
        assert lot.status == "released"
        assert remaining_quantity(db, certificate, lot) == Decimal("100.00")


def test_shipment_rejects_suspended_lot_and_bad_date() -> None:
    engine = _fresh_engine()
    with Session(engine) as db:
        user, _lot, certificate = _seed(db, lot_status="suspended")
        try:
            create_shipment(db, _payload(certificate.id, "10"), user)
        except AppError as exc:
            assert exc.code == "LOT_SUSPENDED"
        else:  # pragma: no cover
            raise AssertionError("暂停批次仍可出库")

    engine = _fresh_engine()
    with Session(engine) as db:
        user, _lot, certificate = _seed(db)
        try:
            create_shipment(db, _payload(certificate.id, "10", shipped_at=date(2026, 11, 1)), user)
        except AppError as exc:
            assert exc.code == "SHIPMENT_DATE_INVALID"
        else:  # pragma: no cover
            raise AssertionError("出库日期早于采收日仍被接受")


def test_failed_test_freezes_lot_even_after_full_shipment() -> None:
    """货出完了才抽检出不合格：批次必须能冻结，这是召回的前提。"""
    engine = _fresh_engine()
    with Session(engine) as db:
        user, lot, certificate = _seed(db, quantity="100.00")
        create_shipment(db, _payload(certificate.id, "100"), user)
        db.refresh(lot)
        assert lot.status == "harvested"

        add_residue_test(
            db,
            lot,
            ResidueTestCreate(
                tested_at=date(2026, 11, 10),
                item="毒死蜱",
                result=Decimal("0.80"),
                limit_value=Decimal("0.50"),
                unit="mg/kg",
                passed=False,
                report_no="BG-2026-1110",
            ),
            user,
        )
        db.refresh(lot)
        assert lot.status == "suspended"
        # 已出库单据不动：那是已发生的事实，冻结的是后续流程
        assert remaining_quantity(db, certificate, lot) == Decimal("0.00")


def test_pending_certificates_and_ledger() -> None:
    engine = _fresh_engine()
    with Session(engine) as db:
        user, _lot, certificate = _seed(db, quantity="300.00")
        create_shipment(db, _payload(certificate.id, "100"), user)

        pending = list_pending_certificates(db, user)
        assert len(pending) == 1
        assert pending[0].remaining_quantity == Decimal("200.00")
        assert pending[0].shipped_quantity == Decimal("100.00")

        ledger = certificate_ledger(db, certificate, user)
        assert ledger.quantity == Decimal("300.00")
        assert ledger.shipped_quantity == Decimal("100.00")
        assert ledger.remaining_quantity == Decimal("200.00")
        assert ledger.consignee_summary[0]["consignee_name"] == "城北农产品批发市场"
        assert len(ledger.shipments) == 1

        stats = shipment_stats(db, user)
        assert stats.total_shipped == Decimal("100.00")
        assert stats.pending_certificates == 1
        assert remaining_quantity(db, certificate, _lot) == Decimal("200.00")
