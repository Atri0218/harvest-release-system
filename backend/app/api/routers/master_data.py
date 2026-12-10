from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.core.database import get_db
from app.core.exceptions import AppError
from app.models.business import (
    Alert,
    CropCycle,
    CropVarietyProfile,
    HarvestLot,
    LotStatusLog,
    PesticideRegistration,
    Plot,
    Site,
    SprayEvent,
    SprayItem,
)
from app.models.system import User
from app.schemas.business import (
    CropCycleCreate,
    CropCycleOut,
    CropCycleUpdate,
    CropVarietyProfileCreate,
    CropVarietyProfileOut,
    CropVarietyProfileUpdate,
    PlotOut,
    PlotCreate,
    PlotUpdate,
    RegistrationCreate,
    RegistrationOut,
    RegistrationUpdate,
    RegistrationRevoke,
    SiteCreate,
    SiteUpdate,
    SiteOut,
)
from app.schemas.common import MessageResponse
from app.services.audit_service import write_audit


router = APIRouter(prefix="/master-data", tags=["基础资料"])


def _require_variety_profile(
    db: Session,
    profile_id: int | None,
    crop_code: str,
) -> CropVarietyProfile | None:
    if profile_id is None:
        return None
    profile = db.get(CropVarietyProfile, profile_id)
    if profile is None or profile.status != 1:
        raise AppError("VARIETY_PROFILE_NOT_FOUND", "品种成熟周期档案不存在或已停用", 404)
    if profile.crop_code != crop_code:
        raise AppError("VARIETY_PROFILE_MISMATCH", "品种档案与茬口作物不一致", 422)
    return profile


@router.get("/sites", response_model=list[SiteOut])
def get_sites(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[SiteOut]:
    stmt = select(Site)
    if user.role != "admin":
        stmt = stmt.where(Site.id == user.base_id, Site.status == 1)
    return [SiteOut.model_validate(row) for row in db.scalars(stmt.order_by(Site.base_code)).all()]


@router.post("/sites", response_model=SiteOut)
def create_site(
    payload: SiteCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
) -> SiteOut:
    site = Site(**payload.model_dump())
    db.add(site)
    db.flush()
    write_audit(
        db,
        user,
        action="create_site",
        entity_type="site",
        entity_id=site.id,
        detail=payload.model_dump(),
    )
    db.commit()
    db.refresh(site)
    return SiteOut.model_validate(site)


@router.patch("/sites/{site_id}", response_model=SiteOut)
def update_site(
    site_id: int,
    payload: SiteUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
) -> SiteOut:
    site = db.get(Site, site_id)
    if site is None:
        raise AppError("SITE_NOT_FOUND", "基地不存在", 404)
    values = payload.model_dump(exclude_unset=True)
    for key, value in values.items():
        setattr(site, key, value)
    write_audit(
        db,
        user,
        action="update_site",
        entity_type="site",
        entity_id=site.id,
        detail=values,
    )
    db.commit()
    db.refresh(site)
    return SiteOut.model_validate(site)


@router.delete("/sites/{site_id}", response_model=MessageResponse)
def disable_site(
    site_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
) -> MessageResponse:
    site = db.get(Site, site_id)
    if site is None:
        raise AppError("SITE_NOT_FOUND", "基地不存在", 404)
    site.status = 0
    write_audit(
        db,
        user,
        action="disable_site",
        entity_type="site",
        entity_id=site.id,
    )
    db.commit()
    return MessageResponse(message="基地已停用")


@router.get("/plots", response_model=list[PlotOut])
def get_plots(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[PlotOut]:
    stmt = select(Plot)
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id, Plot.status == 1)
    rows = db.scalars(stmt.order_by(Plot.plot_code)).all()
    return [PlotOut.model_validate(row) for row in rows]


@router.post("/plots", response_model=PlotOut)
def create_plot(
    payload: PlotCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
) -> PlotOut:
    if db.get(Site, payload.base_id) is None:
        raise AppError("SITE_NOT_FOUND", "基地不存在", 404)
    if user.role != "admin" and user.base_id != payload.base_id:
        raise AppError("PERMISSION_DENIED", "不能在未授权基地创建地块", 403)
    plot = Plot(**payload.model_dump())
    db.add(plot)
    db.flush()
    write_audit(
        db,
        user,
        action="create_plot",
        entity_type="plot",
        entity_id=plot.id,
        detail=payload.model_dump(),
    )
    db.commit()
    db.refresh(plot)
    return PlotOut.model_validate(plot)


@router.patch("/plots/{plot_id}", response_model=PlotOut)
def update_plot(
    plot_id: int,
    payload: PlotUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
) -> PlotOut:
    plot = db.get(Plot, plot_id)
    if plot is None or (user.role != "admin" and plot.base_id != user.base_id):
        raise AppError("PLOT_NOT_FOUND", "地块不存在", 404)
    values = payload.model_dump(exclude_unset=True)
    for key, value in values.items():
        setattr(plot, key, value)
    write_audit(
        db,
        user,
        action="update_plot",
        entity_type="plot",
        entity_id=plot.id,
        detail=values,
    )
    db.commit()
    db.refresh(plot)
    return PlotOut.model_validate(plot)


@router.delete("/plots/{plot_id}", response_model=MessageResponse)
def disable_plot(
    plot_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
) -> MessageResponse:
    plot = db.get(Plot, plot_id)
    if plot is None or (user.role != "admin" and plot.base_id != user.base_id):
        raise AppError("PLOT_NOT_FOUND", "地块不存在", 404)
    plot.status = 0
    write_audit(
        db,
        user,
        action="disable_plot",
        entity_type="plot",
        entity_id=plot.id,
    )
    db.commit()
    return MessageResponse(message="地块已停用")


@router.get("/variety-profiles", response_model=list[CropVarietyProfileOut])
def get_variety_profiles(
    crop: str | None = None,
    status: int | None = Query(default=None, ge=0, le=1),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[CropVarietyProfileOut]:
    stmt = select(CropVarietyProfile)
    if crop:
        stmt = stmt.where(
            CropVarietyProfile.crop_name.contains(crop)
            | CropVarietyProfile.crop_code.contains(crop)
        )
    if status is not None:
        stmt = stmt.where(CropVarietyProfile.status == status)
    rows = db.scalars(
        stmt.order_by(
            CropVarietyProfile.crop_name,
            CropVarietyProfile.variety,
            CropVarietyProfile.season,
        )
    ).all()
    return [CropVarietyProfileOut.model_validate(row) for row in rows]


@router.post("/variety-profiles", response_model=CropVarietyProfileOut)
def create_variety_profile(
    payload: CropVarietyProfileCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "data_steward")),
) -> CropVarietyProfileOut:
    profile = CropVarietyProfile(**payload.model_dump())
    db.add(profile)
    db.flush()
    write_audit(
        db,
        user,
        action="create_crop_variety_profile",
        entity_type="crop_variety_profile",
        entity_id=profile.id,
        detail=payload.model_dump(),
    )
    db.commit()
    db.refresh(profile)
    return CropVarietyProfileOut.model_validate(profile)


@router.put("/variety-profiles/{profile_id}", response_model=CropVarietyProfileOut)
def update_variety_profile(
    profile_id: int,
    payload: CropVarietyProfileUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "data_steward")),
) -> CropVarietyProfileOut:
    profile = db.get(CropVarietyProfile, profile_id)
    if profile is None:
        raise AppError("VARIETY_PROFILE_NOT_FOUND", "品种成熟周期档案不存在", 404)
    values = payload.model_dump()
    if values["crop_code"] != profile.crop_code:
        referenced = db.scalar(
            select(CropCycle.id)
            .where(CropCycle.variety_profile_id == profile.id)
            .limit(1)
        )
        if referenced:
            raise AppError(
                "VARIETY_PROFILE_IN_USE",
                "该品种档案已被茬口引用，不能修改作物编码；请停用后新建档案",
                409,
            )
    for key, value in values.items():
        setattr(profile, key, value)
    write_audit(
        db,
        user,
        action="update_crop_variety_profile",
        entity_type="crop_variety_profile",
        entity_id=profile.id,
        detail=values,
    )
    db.commit()
    db.refresh(profile)
    return CropVarietyProfileOut.model_validate(profile)


@router.delete("/variety-profiles/{profile_id}", response_model=MessageResponse)
def disable_variety_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "data_steward")),
) -> MessageResponse:
    profile = db.get(CropVarietyProfile, profile_id)
    if profile is None:
        raise AppError("VARIETY_PROFILE_NOT_FOUND", "品种成熟周期档案不存在", 404)
    profile.status = 0
    write_audit(
        db,
        user,
        action="disable_crop_variety_profile",
        entity_type="crop_variety_profile",
        entity_id=profile.id,
    )
    db.commit()
    return MessageResponse(message="品种成熟周期档案已停用")


@router.get("/cycles", response_model=list[CropCycleOut])
def get_cycles(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[CropCycleOut]:
    stmt = (
        select(CropCycle, Plot, Site)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .join(Site, Site.id == Plot.base_id)
    )
    if user.role != "admin":
        if user.base_id is None:
            return []
        stmt = stmt.where(Plot.base_id == user.base_id)
    rows = db.execute(stmt.order_by(CropCycle.id.desc())).all()
    return [
        CropCycleOut(
            **CropCycleOut.model_validate(cycle).model_dump(
                exclude={"plot_code", "plot_name", "base_name"}
            ),
            plot_code=plot.plot_code,
            plot_name=plot.name,
            base_name=site.base_name,
        )
        for cycle, plot, site in rows
    ]


@router.post("/cycles", response_model=CropCycleOut)
def post_cycle(
    payload: CropCycleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
) -> CropCycleOut:
    plot = db.get(Plot, payload.plot_id)
    if plot is None or (user.role != "admin" and plot.base_id != user.base_id):
        raise AppError("PLOT_NOT_FOUND", "地块不存在", 404)
    _require_variety_profile(db, payload.variety_profile_id, payload.crop_code)
    cycle = CropCycle(**payload.model_dump())
    db.add(cycle)
    db.commit()
    db.refresh(cycle)
    site = db.get(Site, plot.base_id)
    return CropCycleOut(
        **CropCycleOut.model_validate(cycle).model_dump(
            exclude={"plot_code", "plot_name", "base_name"}
        ),
        plot_code=plot.plot_code,
        plot_name=plot.name,
        base_name=site.base_name if site else None,
    )


@router.patch("/cycles/{cycle_id}", response_model=CropCycleOut)
def update_cycle(
    cycle_id: int,
    payload: CropCycleUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
) -> CropCycleOut:
    cycle = db.get(CropCycle, cycle_id)
    if cycle is None:
        raise AppError("CROP_CYCLE_NOT_FOUND", "种植茬口不存在", 404)
    plot = db.get(Plot, cycle.plot_id)
    if plot is None or (user.role != "admin" and plot.base_id != user.base_id):
        raise AppError("CROP_CYCLE_NOT_FOUND", "种植茬口不存在", 404)
    values = payload.model_dump(exclude_unset=True)
    crop_code = str(values.get("crop_code") or cycle.crop_code)
    profile_id = values.get("variety_profile_id", cycle.variety_profile_id)
    _require_variety_profile(db, profile_id, crop_code)
    for key, value in values.items():
        setattr(cycle, key, value)
    write_audit(
        db,
        user,
        action="update_crop_cycle",
        entity_type="crop_cycle",
        entity_id=cycle.id,
        detail=values,
    )
    db.commit()
    db.refresh(cycle)
    site = db.get(Site, plot.base_id)
    return CropCycleOut(
        **CropCycleOut.model_validate(cycle).model_dump(
            exclude={"plot_code", "plot_name", "base_name"}
        ),
        plot_code=plot.plot_code,
        plot_name=plot.name,
        base_name=site.base_name if site else None,
    )


@router.delete("/cycles/{cycle_id}", response_model=MessageResponse)
def delete_cycle(
    cycle_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
) -> MessageResponse:
    cycle = db.get(CropCycle, cycle_id)
    if cycle is None:
        raise AppError("CROP_CYCLE_NOT_FOUND", "种植茬口不存在", 404)
    plot = db.get(Plot, cycle.plot_id)
    if plot is None or (user.role != "admin" and plot.base_id != user.base_id):
        raise AppError("CROP_CYCLE_NOT_FOUND", "种植茬口不存在", 404)
    if db.scalar(select(HarvestLot.id).where(HarvestLot.crop_cycle_id == cycle.id).limit(1)):
        raise AppError("CYCLE_HAS_LOTS", "茬口已有关联批次，不能删除", 409)
    write_audit(
        db,
        user,
        action="delete_crop_cycle",
        entity_type="crop_cycle",
        entity_id=cycle.id,
    )
    db.delete(cycle)
    db.commit()
    return MessageResponse(message="种植茬口已删除")


@router.get("/registrations", response_model=list[RegistrationOut])
def get_registrations(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[RegistrationOut]:
    rows = db.scalars(
        select(PesticideRegistration).order_by(
            PesticideRegistration.registration_no,
            PesticideRegistration.effective_from.desc(),
        )
    ).all()
    return [RegistrationOut.model_validate(row) for row in rows]


@router.post("/registrations", response_model=RegistrationOut)
def post_registration(
    payload: RegistrationCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "data_steward")),
) -> RegistrationOut:
    registration = PesticideRegistration(**payload.model_dump())
    db.add(registration)
    db.commit()
    db.refresh(registration)
    return RegistrationOut.model_validate(registration)


@router.put("/registrations/{registration_id}", response_model=RegistrationOut)
def create_registration_version(
    registration_id: int,
    payload: RegistrationUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "data_steward")),
) -> RegistrationOut:
    current = db.get(PesticideRegistration, registration_id)
    if current is None:
        raise AppError("REGISTRATION_NOT_FOUND", "登记证版本不存在", 404)
    values = payload.model_dump()
    duplicate = db.scalar(
        select(PesticideRegistration.id).where(
            PesticideRegistration.registration_no == values["registration_no"],
            PesticideRegistration.label_version == values["label_version"],
            PesticideRegistration.effective_from == values["effective_from"],
        )
    )
    if duplicate:
        raise AppError("REGISTRATION_VERSION_EXISTS", "该登记证版本已存在", 409)
    version = PesticideRegistration(**values)
    db.add(version)
    db.flush()
    write_audit(
        db,
        user,
        action="create_registration_version",
        entity_type="pesticide_registration",
        entity_id=version.id,
        detail={"from_id": current.id, **values},
    )
    db.commit()
    db.refresh(version)
    return RegistrationOut.model_validate(version)


@router.post("/registrations/{registration_id}/revoke", response_model=RegistrationOut)
def revoke_registration(
    registration_id: int,
    payload: RegistrationRevoke,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "data_steward")),
) -> RegistrationOut:
    registration = db.get(PesticideRegistration, registration_id)
    if registration is None:
        raise AppError("REGISTRATION_NOT_FOUND", "登记证版本不存在", 404)
    if registration.revoked_at:
        raise AppError("REGISTRATION_ALREADY_REVOKED", "登记证版本已经撤销", 409)
    registration.revoked_at = payload.revoked_at
    cycle_ids = db.scalars(
        select(SprayEvent.crop_cycle_id)
        .join(SprayItem, SprayItem.spray_event_id == SprayEvent.id)
        .where(SprayItem.reg_snapshot_id == registration.id)
        .distinct()
    ).all()
    for cycle_id in cycle_ids:
        lots = db.scalars(
            select(HarvestLot).where(
                HarvestLot.crop_cycle_id == cycle_id,
                HarvestLot.status.notin_(["cancelled", "closed"]),
            )
        ).all()
        plot_base_id = db.scalar(
            select(Plot.base_id)
            .join(CropCycle, CropCycle.plot_id == Plot.id)
            .where(CropCycle.id == cycle_id)
        )
        for lot in lots:
            if lot.status == "released":
                db.add(
                    LotStatusLog(
                        lot_id=lot.id,
                        from_status="released",
                        to_status="suspended",
                        reason="登记证版本撤销，自动暂停原放行",
                        operator=user.username,
                    )
                )
                lot.status = "suspended"
            lot.latest_check_run_id = None
            key = f"registration_revoked_lot:{lot.id}:{registration.id}"
            if not db.scalar(select(Alert.id).where(Alert.dedupe_key == key)):
                db.add(
                    Alert(
                        base_id=plot_base_id,
                        alert_type="registration_revoked",
                        severity="critical",
                        title=f"登记证撤销影响批次 {lot.lot_no}",
                        message=f"{registration.registration_no} {registration.label_version} 已撤销，需要重新核查。",
                        entity_type="harvest_lot",
                        entity_id=str(lot.id),
                        dedupe_key=key,
                    )
                )
    write_audit(
        db,
        user,
        action="revoke_registration",
        entity_type="pesticide_registration",
        entity_id=registration.id,
        detail=payload.model_dump(),
    )
    db.commit()
    db.refresh(registration)
    return RegistrationOut.model_validate(registration)


@router.delete("/registrations/{registration_id}", response_model=MessageResponse)
def delete_registration(
    registration_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "data_steward")),
) -> MessageResponse:
    registration = db.get(PesticideRegistration, registration_id)
    if registration is None:
        raise AppError("REGISTRATION_NOT_FOUND", "登记证版本不存在", 404)
    if db.scalar(select(SprayItem.id).where(SprayItem.reg_snapshot_id == registration.id).limit(1)):
        raise AppError("REGISTRATION_IN_USE", "登记证版本已被施药证据引用，不能删除", 409)
    write_audit(
        db,
        user,
        action="delete_registration",
        entity_type="pesticide_registration",
        entity_id=registration.id,
    )
    db.delete(registration)
    db.commit()
    return MessageResponse(message="登记证版本已删除")
