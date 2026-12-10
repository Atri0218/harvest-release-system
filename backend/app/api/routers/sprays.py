from datetime import datetime
from datetime import date as date_type

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user, require_roles
from app.core.database import get_db
from app.core.exceptions import AppError
from app.models.business import (
    Alert,
    CropCycle,
    HarvestLot,
    LotStatusLog,
    PesticideRegistration,
    Plot,
    SprayEvent,
    SprayItem,
)
from app.models.system import User
from app.schemas.business import SprayEventCreate, SprayEventOut, SprayItemOut
from app.schemas.common import MessageResponse
from app.services.audit_service import write_audit


router = APIRouter(prefix="/sprays", tags=["用药记录"])


def _get_event_for_user(db: Session, event_id: int, user: User) -> SprayEvent:
    event = db.scalar(
        select(SprayEvent)
        .join(CropCycle, CropCycle.id == SprayEvent.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .options(selectinload(SprayEvent.items))
        .where(SprayEvent.id == event_id)
    )
    if event is None:
        raise AppError("SPRAY_EVENT_NOT_FOUND", "施药记录不存在", 404)
    cycle = db.get(CropCycle, event.crop_cycle_id)
    plot = db.get(Plot, cycle.plot_id) if cycle else None
    if user.role != "admin" and (plot is None or plot.base_id != user.base_id):
        raise AppError("SPRAY_EVENT_NOT_FOUND", "施药记录不存在", 404)
    return event


def _handle_affected_lots(db: Session, cycle_id: int, operator: str) -> None:
    lots = db.scalars(
        select(HarvestLot).where(
            HarvestLot.crop_cycle_id == cycle_id,
            HarvestLot.status.notin_(["cancelled", "closed"]),
        )
    ).all()
    for lot in lots:
        if lot.status == "released":
            previous = lot.status
            lot.status = "suspended"
            db.add(
                LotStatusLog(
                    lot_id=lot.id,
                    from_status=previous,
                    to_status="suspended",
                    reason="用药证据修正，自动暂停原放行",
                    operator=operator,
                )
            )
        lot.latest_check_run_id = None
        dedupe_key = f"spray_changed:{lot.id}:{date_type.today().isoformat()}"
        if not db.scalar(select(Alert.id).where(Alert.dedupe_key == dedupe_key)):
            db.add(
                Alert(
                    base_id=db.scalar(
                        select(Plot.base_id)
                        .join(CropCycle, CropCycle.plot_id == Plot.id)
                        .where(CropCycle.id == cycle_id)
                    ),
                    alert_type="spray_evidence_changed",
                    severity="warning",
                    title="用药证据变更，需要重新核查",
                    message=f"批次 {lot.lot_no} 关联的用药证据发生修正或删除。",
                    entity_type="harvest_lot",
                    entity_id=str(lot.id),
                    dedupe_key=dedupe_key,
                )
            )


@router.get("", response_model=list[SprayEventOut])
def get_sprays(
    crop_cycle_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[SprayEventOut]:
    stmt = (
        select(SprayEvent)
        .join(CropCycle, CropCycle.id == SprayEvent.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .options(selectinload(SprayEvent.items))
    )
    if crop_cycle_id:
        stmt = stmt.where(SprayEvent.crop_cycle_id == crop_cycle_id)
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
    rows = db.scalars(stmt.order_by(SprayEvent.spray_date.desc(), SprayEvent.id.desc())).all()
    return [
        SprayEventOut(
            id=row.id,
            crop_cycle_id=row.crop_cycle_id,
            spray_date=row.spray_date,
            raw_text=row.raw_text,
            operator=row.operator,
            status=row.status,
            created_at=row.created_at,
            items=[SprayItemOut.model_validate(item) for item in row.items],
        )
        for row in rows
    ]


@router.post("", response_model=SprayEventOut)
def post_spray(
    payload: SprayEventCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator", "qc")),
) -> SprayEventOut:
    cycle = db.scalar(
        select(CropCycle)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .where(CropCycle.id == payload.crop_cycle_id)
    )
    if cycle is None:
        raise AppError("CROP_CYCLE_NOT_FOUND", "种植茬口不存在", 404)
    plot = db.get(Plot, cycle.plot_id)
    if user.role != "admin" and (plot is None or plot.base_id != user.base_id):
        raise AppError("CROP_CYCLE_NOT_FOUND", "种植茬口不存在", 404)
    event = SprayEvent(
        crop_cycle_id=payload.crop_cycle_id,
        spray_date=payload.spray_date,
        raw_text=payload.raw_text,
        operator=payload.operator or user.username,
        status="confirmed" if payload.spray_date and payload.items else "incomplete",
        confirmed_by=user.username if payload.spray_date and payload.items else None,
        confirmed_at=datetime.now() if payload.spray_date and payload.items else None,
    )
    for item_payload in payload.items:
        registration = None
        if item_payload.reg_no_confirmed and payload.spray_date:
            registration = db.scalar(
                select(PesticideRegistration)
                .where(
                    PesticideRegistration.registration_no == item_payload.reg_no_confirmed,
                    PesticideRegistration.effective_from <= payload.spray_date,
                    (
                        PesticideRegistration.effective_to.is_(None)
                        | (PesticideRegistration.effective_to >= payload.spray_date)
                    ),
                )
                .order_by(PesticideRegistration.effective_from.desc())
            )
        event.items.append(
            SprayItem(
                reg_no_confirmed=item_payload.reg_no_confirmed,
                reg_snapshot_id=registration.id if registration else None,
                dose=item_payload.dose,
                dose_unit=item_payload.dose_unit,
                status="confirmed" if registration else "pending",
                confirmed_by=user.username if registration else None,
            )
        )
    db.add(event)
    db.commit()
    db.refresh(event)
    return SprayEventOut(
        id=event.id,
        crop_cycle_id=event.crop_cycle_id,
        spray_date=event.spray_date,
        raw_text=event.raw_text,
        operator=event.operator,
        status=event.status,
        created_at=event.created_at,
        items=[SprayItemOut.model_validate(item) for item in event.items],
    )


@router.patch("/{event_id}", response_model=SprayEventOut)
def update_spray(
    event_id: int,
    payload: SprayEventCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator", "qc")),
) -> SprayEventOut:
    event = _get_event_for_user(db, event_id, user)
    if payload.crop_cycle_id != event.crop_cycle_id:
        target_cycle = db.get(CropCycle, payload.crop_cycle_id)
        target_plot = db.get(Plot, target_cycle.plot_id) if target_cycle else None
        if target_plot is None or (
            user.role != "admin" and target_plot.base_id != user.base_id
        ):
            raise AppError("CROP_CYCLE_NOT_FOUND", "种植茬口不存在", 404)
    before = {
        "crop_cycle_id": event.crop_cycle_id,
        "spray_date": event.spray_date.isoformat() if event.spray_date else None,
        "raw_text": event.raw_text,
        "operator": event.operator,
        "items": [
            {
                "reg_no_confirmed": item.reg_no_confirmed,
                "dose": str(item.dose) if item.dose is not None else None,
                "dose_unit": item.dose_unit,
            }
            for item in event.items
        ],
    }
    old_cycle_id = event.crop_cycle_id
    event.crop_cycle_id = payload.crop_cycle_id
    event.spray_date = payload.spray_date
    event.raw_text = payload.raw_text
    event.operator = payload.operator or user.username
    event.status = "confirmed" if payload.spray_date and payload.items else "incomplete"
    event.confirmed_by = user.username if event.status == "confirmed" else None
    event.confirmed_at = datetime.now() if event.status == "confirmed" else None
    event.items.clear()
    for item_payload in payload.items:
        registration = None
        if item_payload.reg_no_confirmed and payload.spray_date:
            registration = db.scalar(
                select(PesticideRegistration)
                .where(
                    PesticideRegistration.registration_no == item_payload.reg_no_confirmed,
                    PesticideRegistration.effective_from <= payload.spray_date,
                    (
                        PesticideRegistration.effective_to.is_(None)
                        | (PesticideRegistration.effective_to >= payload.spray_date)
                    ),
                )
                .order_by(PesticideRegistration.effective_from.desc())
            )
        event.items.append(
            SprayItem(
                reg_no_confirmed=item_payload.reg_no_confirmed,
                reg_snapshot_id=registration.id if registration else None,
                dose=item_payload.dose,
                dose_unit=item_payload.dose_unit,
                status="confirmed" if registration else "pending",
                confirmed_by=user.username if registration else None,
            )
        )
    _handle_affected_lots(db, old_cycle_id, user.username)
    if payload.crop_cycle_id != old_cycle_id:
        _handle_affected_lots(db, payload.crop_cycle_id, user.username)
    write_audit(
        db,
        user,
        action="update_spray",
        entity_type="spray_event",
        entity_id=event.id,
        detail={"before": before, "after": payload.model_dump(mode="json")},
    )
    db.commit()
    db.refresh(event)
    return SprayEventOut(
        id=event.id,
        crop_cycle_id=event.crop_cycle_id,
        spray_date=event.spray_date,
        raw_text=event.raw_text,
        operator=event.operator,
        status=event.status,
        created_at=event.created_at,
        items=[SprayItemOut.model_validate(item) for item in event.items],
    )


@router.delete("/{event_id}", response_model=MessageResponse)
def delete_spray(
    event_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator", "qc")),
) -> MessageResponse:
    event = _get_event_for_user(db, event_id, user)
    before = {
        "spray_date": event.spray_date.isoformat() if event.spray_date else None,
        "raw_text": event.raw_text,
        "items": [
            {
                "reg_no_confirmed": item.reg_no_confirmed,
                "dose": str(item.dose) if item.dose is not None else None,
            }
            for item in event.items
        ],
    }
    cycle_id = event.crop_cycle_id
    _handle_affected_lots(db, cycle_id, user.username)
    write_audit(
        db,
        user,
        action="delete_spray",
        entity_type="spray_event",
        entity_id=event.id,
        detail={"deleted": before},
    )
    db.delete(event)
    db.commit()
    return MessageResponse(message="施药记录已删除，相关批次需要重新核查")
