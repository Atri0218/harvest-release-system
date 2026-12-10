"""出库去向登记。

合格证只证明「能不能出」，并不能回答货去哪了。真实业务里，
市场索证、监管抽查、召回追溯三条线都会追问同一件事：
这张证下面出了多少货、发给了谁、还剩多少没发。

本服务把出库单挂在证书上，用累计核销守住「出库量不超过证面数量」，
作废保留单据并释放额度，不做物理删除。
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.business import (
    Certificate,
    CropCycle,
    HarvestLot,
    LotStatusLog,
    Plot,
    ShipmentRecord,
    Site,
)
from app.models.mixins import utcnow
from app.models.system import User
from app.schemas.shipment import (
    CertificateLedgerOut,
    PendingShipmentOut,
    ShipmentCreate,
    ShipmentOut,
    ShipmentStats,
    ShipmentVoid,
)
from app.services.audit_service import write_audit


def _dec(value: object) -> Decimal:
    """数据库聚合在 SQLite 下会返回 float，统一走字符串转换保住精度。"""
    if value is None:
        return Decimal("0")
    try:
        return Decimal(str(value))
    except InvalidOperation:  # pragma: no cover - 数据异常兜底
        return Decimal("0")


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def certificate_quantity(certificate: Certificate, lot: HarvestLot) -> Decimal | None:
    """证面数量优先，缺失时退回批次数量。

    开证时快照已经固化数量，这里先读快照是为了「证面写多少就核销多少」，
    台账不能因为批次数量被改而漂移。
    """
    raw = (certificate.snapshot_json or {}).get("quantity")
    if raw not in (None, ""):
        try:
            return Decimal(str(raw))
        except InvalidOperation:  # pragma: no cover - 历史脏数据
            pass
    return lot.quantity


def shipped_quantity(
    db: Session,
    certificate_id: int,
    *,
    exclude_id: int | None = None,
) -> Decimal:
    stmt = select(func.coalesce(func.sum(ShipmentRecord.quantity), 0)).where(
        ShipmentRecord.certificate_id == certificate_id,
        ShipmentRecord.status == "shipped",
    )
    if exclude_id is not None:
        stmt = stmt.where(ShipmentRecord.id != exclude_id)
    return _quantize(_dec(db.scalar(stmt)))


def remaining_quantity(
    db: Session,
    certificate: Certificate,
    lot: HarvestLot,
    *,
    exclude_id: int | None = None,
) -> Decimal | None:
    total = certificate_quantity(certificate, lot)
    if total is None:
        return None
    return _quantize(total - shipped_quantity(db, certificate.id, exclude_id=exclude_id))


def _lot_base_id(db: Session, lot: HarvestLot) -> int | None:
    return db.scalar(
        select(Plot.base_id)
        .join(CropCycle, CropCycle.plot_id == Plot.id)
        .where(CropCycle.id == lot.crop_cycle_id)
    )


def assert_lot_scope(db: Session, lot: HarvestLot, user: User) -> None:
    if user.role == "admin":
        return
    base_id = _lot_base_id(db, lot)
    if user.base_id is None or base_id != user.base_id:
        raise AppError("LOT_NOT_FOUND", "采收批次不存在", 404)


def _new_shipment_no(db: Session) -> str:
    prefix = f"SH-{date.today():%Y%m%d}-"
    for _ in range(5):
        candidate = f"{prefix}{uuid.uuid4().hex[:4].upper()}"
        if db.scalar(select(ShipmentRecord.id).where(ShipmentRecord.shipment_no == candidate)):
            continue
        return candidate
    raise AppError("SHIPMENT_NO_CONFLICT", "出库单号生成失败，请重试", 409)


def _shipment_out(db: Session, record: ShipmentRecord) -> ShipmentOut:
    """把出库单补齐证书号、批次号、作物与基地。"""
    certificate = db.get(Certificate, record.certificate_id)
    lot = db.get(HarvestLot, record.lot_id)
    cycle = db.get(CropCycle, lot.crop_cycle_id) if lot else None
    site = None
    if cycle is not None:
        plot = db.get(Plot, cycle.plot_id)
        site = db.get(Site, plot.base_id) if plot else None
    return ShipmentOut.model_validate(
        {
            **{
                key: getattr(record, key)
                for key in (
                    "id",
                    "shipment_no",
                    "certificate_id",
                    "lot_id",
                    "shipped_at",
                    "quantity",
                    "quantity_unit",
                    "consignee_name",
                    "consignee_type",
                    "consignee_contact",
                    "consignee_phone",
                    "destination",
                    "transport_no",
                    "status",
                    "voided_reason",
                    "voided_by",
                    "voided_at",
                    "operator",
                    "remark",
                    "created_at",
                    "updated_at",
                )
            },
            "cert_no": certificate.cert_no if certificate else None,
            "lot_no": lot.lot_no if lot else None,
            "crop_name": cycle.crop_name if cycle else None,
            "base_name": site.base_name if site else None,
        }
    )


def _advance_lot_if_fully_shipped(
    db: Session,
    lot: HarvestLot,
    certificate: Certificate,
    user: User,
) -> None:
    """货全部发完后把批次推进到「已采收」。

    released → harvested 是状态机允许的转移，人工闭环还差最后一步 close。
    这里不改证书，只推进批次，避免出现「货卖完了批次还挂在已放行」的怪状态。
    """
    total = certificate_quantity(certificate, lot)
    if total is None:
        return
    if lot.status != "released":
        return
    if shipped_quantity(db, certificate.id) < total:
        return
    previous = lot.status
    lot.status = "harvested"
    db.add(
        LotStatusLog(
            lot_id=lot.id,
            from_status=previous,
            to_status="harvested",
            reason=f"证面数量已全部出库（{total}），批次自动归档为已采收",
            operator=user.username,
        )
    )


def _rollback_lot_if_under_shipped(
    db: Session,
    lot: HarvestLot,
    certificate: Certificate,
    user: User,
) -> None:
    """出库单作废后额度回退，批次也要跟着回到已放行。"""
    total = certificate_quantity(certificate, lot)
    if total is None or lot.status != "harvested":
        return
    if shipped_quantity(db, certificate.id) >= total:
        return
    lot.status = "released"
    db.add(
        LotStatusLog(
            lot_id=lot.id,
            from_status="harvested",
            to_status="released",
            reason="出库单作废，出库量回退，批次恢复为已放行",
            operator=user.username,
        )
    )


def create_shipment(db: Session, payload: ShipmentCreate, user: User) -> ShipmentOut:
    certificate = db.get(Certificate, payload.certificate_id)
    if certificate is None:
        raise AppError("CERTIFICATE_NOT_FOUND", "合格证不存在", 404)
    lot = db.get(HarvestLot, certificate.lot_id)
    if lot is None:
        raise AppError("LOT_NOT_FOUND", "采收批次不存在", 404)
    assert_lot_scope(db, lot, user)

    if certificate.status != "issued":
        raise AppError("CERTIFICATE_NOT_VALID", "只有已签发的合格证才能登记出库", 409)
    if lot.status in {"planned", "pending_release"}:
        raise AppError("LOT_NOT_RELEASED", "批次尚未放行，不能出库", 409)
    if lot.status == "suspended":
        raise AppError("LOT_SUSPENDED", "批次放行已暂停，冻结出库", 409)
    if lot.status == "cancelled":
        raise AppError("LOT_CANCELLED", "批次已取消，不能出库", 409)

    # 出库日必须落在「已采收 ~ 今天」之间：货没采不可能发车，日期穿越也不可能。
    # 只认实际采收日：计划日是给排产用的，可以提前采；
    # 历史批次实际采收日为空时不拦，否则老证永远发不出货。
    if payload.shipped_at > date.today():
        raise AppError("SHIPMENT_DATE_INVALID", "出库日期不能晚于今天", 409)
    if lot.actual_harvest_date and payload.shipped_at < lot.actual_harvest_date:
        raise AppError(
            "SHIPMENT_DATE_INVALID",
            f"出库日期早于实际采收日期（{lot.actual_harvest_date}），请核对",
            409,
        )

    total = certificate_quantity(certificate, lot)
    if total is None:
        raise AppError("CERTIFICATE_QUANTITY_MISSING", "合格证没有载明数量，无法核销出库", 409)
    already = shipped_quantity(db, certificate.id)
    remaining = _quantize(total - already)
    quantity = _quantize(payload.quantity)
    if quantity > remaining:
        raise AppError(
            "SHIPMENT_QUANTITY_EXCEEDED",
            f"超出可出库量：证面 {total}{lot.quantity_unit}，已出 {already}，剩余 {remaining}",
            409,
            {
                "certificate_quantity": str(total),
                "shipped_quantity": str(already),
                "remaining_quantity": str(remaining),
            },
        )

    record = ShipmentRecord(
        shipment_no=_new_shipment_no(db),
        certificate_id=certificate.id,
        lot_id=lot.id,
        shipped_at=payload.shipped_at,
        quantity=quantity,
        quantity_unit=payload.quantity_unit or lot.quantity_unit,
        consignee_name=payload.consignee_name.strip(),
        consignee_type=payload.consignee_type,
        consignee_contact=payload.consignee_contact,
        consignee_phone=payload.consignee_phone,
        destination=payload.destination,
        transport_no=payload.transport_no,
        status="shipped",
        operator=user.username,
        remark=payload.remark,
    )
    db.add(record)
    db.flush()
    write_audit(
        db,
        user,
        action="create_shipment",
        entity_type="certificate",
        entity_id=certificate.cert_no,
        detail={
            "shipment_no": record.shipment_no,
            "lot_id": lot.id,
            "quantity": str(quantity),
            "consignee_name": record.consignee_name,
            "consignee_type": record.consignee_type,
        },
    )
    _advance_lot_if_fully_shipped(db, lot, certificate, user)
    db.commit()
    db.refresh(record)
    return _shipment_out(db, record)


def void_shipment(
    db: Session,
    record: ShipmentRecord,
    payload: ShipmentVoid,
    user: User,
) -> ShipmentOut:
    if record.status != "shipped":
        raise AppError("SHIPMENT_STATUS_CONFLICT", "该出库单已作废", 409)
    lot = db.get(HarvestLot, record.lot_id)
    certificate = db.get(Certificate, record.certificate_id)
    if lot is None or certificate is None:
        raise AppError("SHIPMENT_NOT_FOUND", "出库单关联数据缺失", 404)
    assert_lot_scope(db, lot, user)

    record.status = "voided"
    record.voided_reason = payload.reason
    record.voided_by = user.username
    record.voided_at = utcnow()
    # 作废后立即 flush，后面判断「剩余量」读到的才是回退后的值
    db.flush()
    write_audit(
        db,
        user,
        action="void_shipment",
        entity_type="certificate",
        entity_id=certificate.cert_no,
        detail={"shipment_no": record.shipment_no, "reason": payload.reason},
    )
    _rollback_lot_if_under_shipped(db, lot, certificate, user)
    db.commit()
    db.refresh(record)
    return _shipment_out(db, record)


def _scoped_shipment_statement(user: User):
    stmt = (
        select(ShipmentRecord)
        .join(HarvestLot, HarvestLot.id == ShipmentRecord.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
    return stmt


def list_shipments(
    db: Session,
    user: User,
    *,
    page: int,
    page_size: int,
    status: str | None = None,
    certificate_id: int | None = None,
    lot_id: int | None = None,
    base_id: int | None = None,
    consignee_keyword: str | None = None,
    consignee_type: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> tuple[list[ShipmentOut], int]:
    base = _scoped_shipment_statement(user)
    count_base = (
        select(func.count(ShipmentRecord.id))
        .join(HarvestLot, HarvestLot.id == ShipmentRecord.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    filters = []
    if user.role != "admin":
        filters.append(Plot.base_id == user.base_id)
    elif base_id:
        filters.append(Plot.base_id == base_id)
    if status:
        filters.append(ShipmentRecord.status == status)
    if certificate_id:
        filters.append(ShipmentRecord.certificate_id == certificate_id)
    if lot_id:
        filters.append(ShipmentRecord.lot_id == lot_id)
    if consignee_keyword:
        filters.append(ShipmentRecord.consignee_name.like(f"%{consignee_keyword.strip()}%"))
    if consignee_type:
        filters.append(ShipmentRecord.consignee_type == consignee_type)
    if start_date:
        filters.append(ShipmentRecord.shipped_at >= start_date)
    if end_date:
        filters.append(ShipmentRecord.shipped_at <= end_date)
    if filters:
        base = base.where(*filters)
        count_base = count_base.where(*filters)
    total = int(db.scalar(count_base) or 0)
    rows = db.scalars(
        base.order_by(ShipmentRecord.shipped_at.desc(), ShipmentRecord.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return [_shipment_out(db, row) for row in rows], total


def list_pending_certificates(
    db: Session,
    user: User,
    *,
    base_id: int | None = None,
) -> list[PendingShipmentOut]:
    """已签发但还没出完的证，供出库登记挑选用。"""
    totals = (
        select(
            ShipmentRecord.certificate_id.label("certificate_id"),
            func.coalesce(func.sum(ShipmentRecord.quantity), 0).label("shipped"),
            func.count(ShipmentRecord.id).label("cnt"),
        )
        .where(ShipmentRecord.status == "shipped")
        .group_by(ShipmentRecord.certificate_id)
        .subquery()
    )
    stmt = (
        select(Certificate, HarvestLot, CropCycle, Plot, Site, totals.c.shipped, totals.c.cnt)
        .join(HarvestLot, HarvestLot.id == Certificate.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .join(Site, Site.id == Plot.base_id)
        .outerjoin(totals, totals.c.certificate_id == Certificate.id)
        .where(Certificate.status == "issued")
        .where(HarvestLot.status.in_(["released", "harvested"]))
    )
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
    elif base_id:
        stmt = stmt.where(Plot.base_id == base_id)
    rows = db.execute(stmt.order_by(Certificate.id.desc())).all()

    items: list[PendingShipmentOut] = []
    for certificate, lot, cycle, plot, site, shipped, count in rows:
        total = certificate_quantity(certificate, lot)
        already = _quantize(_dec(shipped))
        remaining = _quantize(total - already) if total is not None else None
        if remaining is not None and remaining <= 0:
            continue
        items.append(
            PendingShipmentOut(
                certificate_id=certificate.id,
                cert_no=certificate.cert_no,
                verify_code=certificate.verify_code,
                lot_id=lot.id,
                lot_no=lot.lot_no,
                crop_name=cycle.crop_name,
                plot_code=plot.plot_code,
                base_name=site.base_name,
                issued_at=certificate.issued_at,
                quantity=total,
                quantity_unit=lot.quantity_unit,
                shipped_quantity=already,
                remaining_quantity=remaining,
                shipment_count=int(count or 0),
                lot_status=lot.status,
            )
        )
    return items


def certificate_ledger(db: Session, certificate: Certificate, user: User) -> CertificateLedgerOut:
    lot = db.get(HarvestLot, certificate.lot_id)
    if lot is None:
        raise AppError("LOT_NOT_FOUND", "采收批次不存在", 404)
    assert_lot_scope(db, lot, user)
    cycle = db.get(CropCycle, lot.crop_cycle_id)
    plot = db.get(Plot, cycle.plot_id) if cycle else None
    site = db.get(Site, plot.base_id) if plot else None

    records = db.scalars(
        select(ShipmentRecord)
        .where(ShipmentRecord.certificate_id == certificate.id)
        .order_by(ShipmentRecord.shipped_at.desc(), ShipmentRecord.id.desc())
    ).all()
    total = certificate_quantity(certificate, lot)
    already = _quantize(
        _dec(sum((row.quantity for row in records if row.status == "shipped"), Decimal("0")))
    )
    summary: dict[str, Decimal] = {}
    for row in records:
        if row.status != "shipped":
            continue
        summary[row.consignee_name] = summary.get(row.consignee_name, Decimal("0")) + _dec(
            row.quantity
        )
    return CertificateLedgerOut(
        certificate_id=certificate.id,
        cert_no=certificate.cert_no,
        verify_code=certificate.verify_code,
        status=certificate.status,
        issuer=certificate.issuer,
        issued_at=certificate.issued_at,
        lot_id=lot.id,
        lot_no=lot.lot_no,
        crop_name=cycle.crop_name if cycle else None,
        base_name=site.base_name if site else None,
        quantity=total,
        quantity_unit=lot.quantity_unit,
        shipped_quantity=already,
        remaining_quantity=_quantize(total - already) if total is not None else None,
        shipment_count=len([row for row in records if row.status == "shipped"]),
        consignee_summary=[
            {"consignee_name": name, "quantity": str(_quantize(value))}
            for name, value in sorted(summary.items(), key=lambda kv: kv[1], reverse=True)
        ],
        shipments=[_shipment_out(db, row) for row in records],
    )


def shipment_stats(db: Session, user: User) -> ShipmentStats:
    today = date.today()
    scope_filters = []
    if user.role != "admin":
        scoped = _scoped_shipment_statement(user).with_only_columns(ShipmentRecord.id)
        scope_filters.append(ShipmentRecord.id.in_(scoped))

    today_count = int(
        db.scalar(
            select(func.count(ShipmentRecord.id)).where(
                ShipmentRecord.status == "shipped",
                ShipmentRecord.shipped_at == today,
                *scope_filters,
            )
        )
        or 0
    )
    today_quantity = _quantize(
        _dec(
            db.scalar(
                select(func.coalesce(func.sum(ShipmentRecord.quantity), 0)).where(
                    ShipmentRecord.status == "shipped",
                    ShipmentRecord.shipped_at == today,
                    *scope_filters,
                )
            )
        )
    )
    total_shipped = _quantize(
        _dec(
            db.scalar(
                select(func.coalesce(func.sum(ShipmentRecord.quantity), 0)).where(
                    ShipmentRecord.status == "shipped",
                    *scope_filters,
                )
            )
        )
    )
    type_rows = db.execute(
        select(
            ShipmentRecord.consignee_type,
            func.coalesce(func.sum(ShipmentRecord.quantity), 0),
        )
        .where(ShipmentRecord.status == "shipped", *scope_filters)
        .group_by(ShipmentRecord.consignee_type)
    ).all()
    pending = list_pending_certificates(db, user)
    return ShipmentStats(
        today_count=today_count,
        today_quantity=today_quantity,
        pending_certificates=len(pending),
        total_shipped=total_shipped,
        consignee_types=[
            {"consignee_type": row[0], "quantity": str(_quantize(_dec(row[1])))}
            for row in type_rows
        ],
    )


__all__ = [
    "assert_lot_scope",
    "certificate_ledger",
    "certificate_quantity",
    "create_shipment",
    "list_pending_certificates",
    "list_shipments",
    "remaining_quantity",
    "shipment_stats",
    "shipped_quantity",
    "void_shipment",
]
