from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.core.database import get_db
from app.core.exceptions import AppError
from app.models.business import Certificate, HarvestLot, ShipmentRecord
from app.models.system import User
from app.schemas.common import Page
from app.schemas.shipment import (
    CertificateLedgerOut,
    PendingShipmentOut,
    ShipmentCreate,
    ShipmentOut,
    ShipmentStats,
    ShipmentVoid,
)
from app.services.shipment_service import (
    assert_lot_scope,
    certificate_ledger,
    create_shipment,
    list_pending_certificates,
    list_shipments,
    shipment_stats,
    void_shipment,
)


router = APIRouter(prefix="/shipments", tags=["出库去向"])


@router.get("", response_model=Page[ShipmentOut])
def get_shipments(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = None,
    certificate_id: int | None = None,
    lot_id: int | None = None,
    base_id: int | None = None,
    consignee_keyword: str | None = None,
    consignee_type: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page[ShipmentOut]:
    items, total = list_shipments(
        db,
        user,
        page=page,
        page_size=page_size,
        status=status,
        certificate_id=certificate_id,
        lot_id=lot_id,
        base_id=base_id,
        consignee_keyword=consignee_keyword,
        consignee_type=consignee_type,
        start_date=start_date,
        end_date=end_date,
    )
    return Page(items=items, total=total, page=page, page_size=page_size)


@router.get("/stats", response_model=ShipmentStats)
def get_shipment_stats(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ShipmentStats:
    return shipment_stats(db, user)


@router.get("/pending", response_model=list[PendingShipmentOut])
def get_pending_certificates(
    base_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[PendingShipmentOut]:
    return list_pending_certificates(db, user, base_id=base_id)


@router.get("/certificates/{certificate_id}/ledger", response_model=CertificateLedgerOut)
def get_certificate_ledger(
    certificate_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CertificateLedgerOut:
    certificate = db.get(Certificate, certificate_id)
    if certificate is None:
        raise AppError("CERTIFICATE_NOT_FOUND", "合格证不存在", 404)
    return certificate_ledger(db, certificate, user)


@router.post("", response_model=ShipmentOut)
def post_shipment(
    payload: ShipmentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "qc", "operator")),
) -> ShipmentOut:
    return create_shipment(db, payload, user)


@router.post("/{shipment_id}/void", response_model=ShipmentOut)
def post_void_shipment(
    shipment_id: int,
    payload: ShipmentVoid,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "qc")),
) -> ShipmentOut:
    record = db.get(ShipmentRecord, shipment_id)
    if record is None:
        raise AppError("SHIPMENT_NOT_FOUND", "出库单不存在", 404)
    lot = db.get(HarvestLot, record.lot_id)
    if lot is not None:
        # 基地隔离在服务层统一处理，这里先做一次快速校验，避免越权读到单号
        assert_lot_scope(db, lot, user)
    return void_shipment(db, record, payload, user)
