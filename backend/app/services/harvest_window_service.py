"""采收窗口预测清单。

排产每天要回答：哪块地即将成熟、预计哪天进入采收窗口。
系统先用定植日和品种成熟周期得到理论窗口，再与农药安全间隔期取更晚者，
得到综合最早可采日。预测只用于生成候选，不能代替现场成熟度确认和 QC 放行。

证据不完整时一律给「证据不足」：缺定植日、成熟周期、未确认登记证版本、
登记证缺本作物间隔期，都不能猜一个日期。
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.business import (
    CropCycle,
    CropVarietyProfile,
    HarvestLot,
    Plot,
    Site,
    SprayEvent,
    SprayItem,
)
from app.models.system import User
from app.schemas.harvest_window import (
    HarvestWindowItem,
    HarvestWindowOut,
    HarvestWindowSummary,
)

STATUS_TEXT = {
    "ready": "可采收",
    "waiting": "待间隔期",
    "conflict": "计划冲突",
    "unknown": "证据不足",
}

# 历史茬口不再进入排产清单：既没有活跃批次，计划日又早于这个窗口的，
# 基本是已经收完没归档的地块
STALE_WINDOW_DAYS = 60


def _cycle_phi_facts(db: Session, cycle: CropCycle) -> tuple[list[tuple[date, int, str]], int, int]:
    """返回 (可判定明细, 未确认明细数, 缺间隔期明细数)。"""
    events = db.scalars(
        select(SprayEvent)
        .where(SprayEvent.crop_cycle_id == cycle.id)
        .options(selectinload(SprayEvent.items).selectinload(SprayItem.registration))
        .order_by(SprayEvent.spray_date)
    ).all()

    facts: list[tuple[date, int, str]] = []
    unconfirmed = 0
    missing_phi = 0
    for event in events:
        for item in event.items:
            registration = item.registration
            if event.spray_date is None or not item.reg_no_confirmed or registration is None:
                unconfirmed += 1
                continue
            phi_days = registration.phi_days_by_crop.get(cycle.crop_code)
            if phi_days is None:
                missing_phi += 1
                continue
            facts.append((event.spray_date, int(phi_days), registration.pesticide_name))
    return facts, unconfirmed, missing_phi


def _active_lot(db: Session, cycle_id: int) -> HarvestLot | None:
    return db.scalar(
        select(HarvestLot)
        .where(
            HarvestLot.crop_cycle_id == cycle_id,
            HarvestLot.status.notin_(["cancelled", "closed"]),
        )
        .order_by(HarvestLot.id.desc())
        .limit(1)
    )


def build_harvest_window(
    db: Session,
    user: User,
    *,
    base_id: int | None = None,
    status_filter: str | None = None,
    horizon_days: int = 30,
    today: date | None = None,
) -> HarvestWindowOut:
    today = today or date.today()
    stmt = (
        select(CropCycle, Plot, Site, CropVarietyProfile)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .join(Site, Site.id == Plot.base_id)
        .outerjoin(
            CropVarietyProfile,
            CropVarietyProfile.id == CropCycle.variety_profile_id,
        )
    )
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
    elif base_id:
        stmt = stmt.where(Plot.base_id == base_id)
    rows = db.execute(stmt.order_by(Site.base_name, Plot.plot_code, CropCycle.id)).all()

    items: list[HarvestWindowItem] = []
    stale_before = today - timedelta(days=STALE_WINDOW_DAYS)
    for cycle, plot, site, profile in rows:
        lot = _active_lot(db, cycle.id)
        if lot is None and cycle.planned_harvest_date and cycle.planned_harvest_date < stale_before:
            continue

        facts, unconfirmed, missing_phi = _cycle_phi_facts(db, cycle)
        phi_clear: date | None = None
        phi_days: int | None = None
        blocking: str | None = None
        latest_spray: date | None = None
        for spray_date, days, name in facts:
            allowed = spray_date + timedelta(days=days)
            if phi_clear is None or allowed > phi_clear:
                phi_clear = allowed
                phi_days = days
                blocking = f"{name}（{spray_date} 施药，间隔期 {days} 天）"
            if latest_spray is None or spray_date > latest_spray:
                latest_spray = spray_date

        active_profile = (
            profile
            if profile
            and profile.status == 1
            and profile.crop_code == cycle.crop_code
            else None
        )
        maturity_start = (
            cycle.plant_date + timedelta(days=active_profile.maturity_days_min)
            if cycle.plant_date and active_profile
            else None
        )
        maturity_end = (
            cycle.plant_date + timedelta(days=active_profile.maturity_days_max)
            if cycle.plant_date and active_profile
            else None
        )
        dates = [value for value in (maturity_start, phi_clear) if value is not None]
        earliest = max(dates) if dates else None
        if maturity_start and (phi_clear is None or maturity_start >= phi_clear):
            blocking = (
                f"预测成熟窗口从 {maturity_start} 开始"
                f"（{active_profile.maturity_days_min}-{active_profile.maturity_days_max} 天）"
            )
        remaining = (earliest - today).days if earliest else None
        planned = cycle.planned_harvest_date
        missing_maturity = (
            cycle.plant_date is None
            or active_profile is None
        )
        basis_parts = []
        if maturity_start and maturity_end:
            basis_parts.append(
                f"定植 {cycle.plant_date} + 成熟周期 "
                f"{active_profile.maturity_days_min}-{active_profile.maturity_days_max} 天"
            )
        if phi_clear:
            basis_parts.append(f"安全间隔期结束日 {phi_clear}")
        prediction_basis = "；".join(basis_parts) or None

        if unconfirmed or missing_phi or missing_maturity:
            status = "unknown"
            reasons = []
            if unconfirmed:
                reasons.append(f"{unconfirmed} 条施药明细未确认登记证版本")
            if missing_phi:
                reasons.append(f"{missing_phi} 条明细缺本作物间隔期")
            if missing_maturity:
                reasons.append(
                    "茬口缺定植日或未关联有效的品种成熟周期档案"
                )
            note = "；".join(reasons) + "，暂不能给出可采日"
            earliest = None
            remaining = None
        elif earliest is None:
            status = "unknown"
            note = "无法计算成熟窗口"
        elif planned and planned < earliest:
            status = "conflict"
            note = (
                f"计划采收日 {planned} 早于最早可采日 {earliest}，"
                "按计划采收不满足成熟或安全间隔期要求"
            )
        elif remaining is not None and remaining <= 0:
            status = "ready"
            note = (
                f"已超过预测成熟窗口结束日 {maturity_end}"
                if maturity_end and today > maturity_end
                else "成熟窗口已到且已过安全间隔期"
            )
        else:
            status = "waiting"
            note = f"还需等待 {remaining} 天"

        if lot is not None and lot.status == "suspended":
            note = f"批次 {lot.lot_no} 放行已暂停；" + note

        item = HarvestWindowItem(
            cycle_id=cycle.id,
            base_id=site.id,
            base_name=site.base_name,
            plot_id=plot.id,
            plot_code=plot.plot_code,
            plot_name=plot.name,
            crop_code=cycle.crop_code,
            crop_name=cycle.crop_name,
            variety=active_profile.variety if active_profile else cycle.variety,
            season=cycle.season,
            variety_profile_id=active_profile.id if active_profile else cycle.variety_profile_id,
            plant_date=cycle.plant_date,
            planned_harvest_date=planned,
            maturity_days_min=active_profile.maturity_days_min if active_profile else None,
            maturity_days_max=active_profile.maturity_days_max if active_profile else None,
            maturity_basis=active_profile.maturity_basis if active_profile else None,
            harvest_type=active_profile.harvest_type if active_profile else None,
            maturity_source=(
                f"{active_profile.source_doc}"
                f"{' 第' + active_profile.source_page + '页' if active_profile.source_page else ''}"
                f"（{active_profile.source_version}）"
                if active_profile
                else None
            ),
            maturity_start_date=maturity_start,
            maturity_end_date=maturity_end,
            latest_spray_date=latest_spray,
            phi_days=phi_days,
            phi_clear_date=phi_clear,
            earliest_harvest_date=earliest,
            remaining_days=remaining,
            status=status,
            status_text=STATUS_TEXT[status],
            blocking_item=blocking,
            unconfirmed_items=unconfirmed,
            missing_phi_items=missing_phi,
            prediction_basis=prediction_basis,
            active_lot_id=lot.id if lot else None,
            active_lot_no=lot.lot_no if lot else None,
            note=note,
        )
        if status_filter and item.status != status_filter:
            continue
        # horizon 只用于收窄「还要等」的地块，可采和冲突的地块始终要露出来
        if (
            horizon_days
            and item.status == "waiting"
            and item.remaining_days is not None
            and item.remaining_days > horizon_days
        ):
            continue
        items.append(item)

    order = {"ready": 0, "conflict": 1, "waiting": 2, "unknown": 3}
    far_future = date(2099, 1, 1)
    items.sort(
        key=lambda row: (
            order[row.status],
            row.planned_harvest_date or far_future,
            row.earliest_harvest_date or far_future,
            row.plot_code,
        )
    )

    summary = HarvestWindowSummary(
        ready=sum(row.status == "ready" for row in items),
        waiting=sum(row.status == "waiting" for row in items),
        conflict=sum(row.status == "conflict" for row in items),
        unknown=sum(row.status == "unknown" for row in items),
    )
    return HarvestWindowOut(
        generated_at=today,
        horizon_days=horizon_days,
        items=items,
        summary=summary,
    )


__all__ = ["build_harvest_window"]
