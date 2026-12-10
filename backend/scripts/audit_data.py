"""业务数据一致性体检：按业务不变量逐条核对，只读不写。

用法（在 backend 目录下执行）：
    ./.venv/Scripts/python.exe scripts/audit_data.py
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.business import (
    Alert,
    Certificate,
    CheckRun,
    CorrectiveTask,
    CropCycle,
    HarvestLot,
    PesticideRegistration,
    Plot,
    ResidueTest,
    ShipmentRecord,
    Site,
    SprayEvent,
    SprayItem,
)

TODAY = date.today()

DISPOSITION_MAP = {
    "PHI_NOT_SATISFIED": "delay",
    "REGISTRATION_UNCONFIRMED": "supplement_evidence",
    "REGISTRATION_NOT_EFFECTIVE": "supplement_certificate",
    "CROP_NOT_APPROVED": "stop_or_recheck_label",
    "PHI_MISSING": "supplement_certificate",
    "DOSE_MISSING": "supplement_evidence",
    "DOSE_EXCEEDED": "hard_block_review",
    "TIMES_EXCEEDED": "hard_block_review",
    "RESIDUE_TEST_MISSING": "add_test",
    "RESIDUE_TEST_FAILED": "retest_or_dispose",
    "SPRAY_DATE_MISSING": "supplement_evidence",
}

CROP_PAIRS = {
    "CUCUMBER": "黄瓜",
    "TOMATO": "番茄",
    "PEPPER": "辣椒",
    "LETTUCE": "生菜",
    "SPINACH": "菠菜",
    "PAKCHOI": "小白菜",
    "COWPEA": "豇豆",
    "ZUCCHINI": "西葫芦",
}

problems: list[str] = []


def bad(scope: str, msg: str) -> None:
    problems.append(f"[{scope}] {msg}")


db = SessionLocal()
try:
    lots = {lot.id: lot for lot in db.scalars(select(HarvestLot)).all()}
    cycles = {c.id: c for c in db.scalars(select(CropCycle)).all()}
    plots = {p.id: p for p in db.scalars(select(Plot)).all()}
    sites = {s.id: s for s in db.scalars(select(Site)).all()}
    regs = {r.id: r for r in db.scalars(select(PesticideRegistration)).all()}
    checks = {c.id: c for c in db.scalars(select(CheckRun)).all()}
    certs = {c.id: c for c in db.scalars(select(Certificate)).all()}
    tasks = db.scalars(select(CorrectiveTask)).all()
    shipments = db.scalars(select(ShipmentRecord)).all()
    tests = db.scalars(select(ResidueTest)).all()
    events = db.scalars(select(SprayEvent)).all()
    items = db.scalars(select(SprayItem)).all()
    alerts = db.scalars(select(Alert)).all()

    print("== 规模")
    print(
        f"基地 {len(sites)} 地块 {len(plots)} 茬口 {len(cycles)} 登记证 {len(regs)} "
        f"施药 {len(events)}({len(items)}项) 批次 {len(lots)} 核查 {len(checks)} "
        f"任务 {len(tasks)} 检测 {len(tests)} 证书 {len(certs)} 出库 {len(shipments)} 预警 {len(alerts)}"
    )

    # 1. 主数据：作物代码与名称
    for cycle in cycles.values():
        expect = CROP_PAIRS.get(cycle.crop_code)
        if expect and cycle.crop_name != expect:
            bad("主数据", f"茬口#{cycle.id} 作物代码 {cycle.crop_code} 对应「{expect}」，库里写的是「{cycle.crop_name}」")
        if not expect:
            bad("主数据", f"茬口#{cycle.id} 作物代码 {cycle.crop_code} 不在词典内")

    # 2. 登记证：核准作物与间隔期表必须一一对应
    for reg in regs.values():
        approved = set(reg.approved_crops or [])
        phi = set((reg.phi_days_by_crop or {}).keys())
        if approved != phi:
            bad(
                "登记证",
                f"{reg.registration_no} 核准作物 {sorted(approved)} 与间隔期表 {sorted(phi)} 不一致"
                f"（差集 {sorted(approved ^ phi)}）",
            )
        for crop in approved:
            if crop not in CROP_PAIRS:
                bad("登记证", f"{reg.registration_no} 核准作物 {crop} 不在作物词典内")
        if reg.effective_to and reg.effective_to < reg.effective_from:
            bad("登记证", f"{reg.registration_no} 失效日早于生效日")
        if reg.revoked_at and reg.revoked_at < reg.effective_from:
            bad("登记证", f"{reg.registration_no} 撤销日早于生效日")

    # 3. 施药明细：证号、快照、状态
    event_by_id = {e.id: e for e in events}
    for event in events:
        if event.status == "confirmed" and not event.items:
            bad("施药", f"施药#{event.id}「{event.raw_text[:20]}」标为已确认但没有明细")
        if event.spray_date and event.spray_date > TODAY:
            bad("施药", f"施药#{event.id} 日期 {event.spray_date} 在未来")
    for item in items:
        event = event_by_id.get(item.spray_event_id)
        if event is None:
            bad("施药", f"明细#{item.id} 找不到所属施药记录")
            continue
        if item.reg_no_confirmed and item.reg_snapshot_id is None:
            bad("施药", f"明细#{item.id} 填了证号 {item.reg_no_confirmed} 但没绑定快照")
        if item.reg_snapshot_id:
            reg = regs.get(item.reg_snapshot_id)
            if reg is None:
                bad("施药", f"明细#{item.id} 的快照指向不存在的登记证 #{item.reg_snapshot_id}")
            elif item.reg_no_confirmed and reg.registration_no != item.reg_no_confirmed:
                bad(
                    "施药",
                    f"明细#{item.id} 证号 {item.reg_no_confirmed} 与快照证号 {reg.registration_no} 不一致",
                )
            elif event and event.spray_date and not (
                reg.effective_from <= event.spray_date
                and (reg.effective_to is None or reg.effective_to >= event.spray_date)
            ):
                bad(
                    "施药",
                    f"明细#{item.id} 施药日 {event.spray_date} 不在快照版本 "
                    f"{reg.registration_no}/{reg.label_version} 有效期内",
                )
        if item.status == "confirmed" and item.reg_snapshot_id is None:
            bad("施药", f"明细#{item.id} 标为已确认但没有登记证快照")

    # 4. 批次状态与时间
    for lot in lots.values():
        cycle = cycles.get(lot.crop_cycle_id)
        if cycle is None:
            bad("批次", f"{lot.lot_no} 茬口 #{lot.crop_cycle_id} 不存在")
        if lot.quantity is None and lot.status != "cancelled":
            bad("批次", f"{lot.lot_no} 没有数量，开不出合格证")
        if lot.actual_harvest_date and lot.actual_harvest_date > TODAY:
            bad("批次", f"{lot.lot_no} 实际采收日 {lot.actual_harvest_date} 在未来")
        if lot.status in {"released", "harvested", "closed"} and lot.actual_harvest_date is None:
            bad("批次", f"{lot.lot_no} 状态 {lot.status} 但没有实际采收日")
        if lot.status in {"released", "harvested", "closed"} and lot.released_at is None:
            bad("批次", f"{lot.lot_no} 状态 {lot.status} 但没有放行时间")
        if lot.status == "planned" and lot.released_at is not None:
            bad("批次", f"{lot.lot_no} 尚未放行却已写放行时间")
        if lot.latest_check_run_id:
            run = checks.get(lot.latest_check_run_id)
            if run is None:
                bad("批次", f"{lot.lot_no} latest_check_run_id={lot.latest_check_run_id} 指向不存在的核查")
            elif run.lot_id != lot.id:
                bad("批次", f"{lot.lot_no} 最新核查属于别的批次 #{run.lot_id}")
            elif lot.status in {"released", "harvested"} and run.gate_status != "allowed":
                bad("批次", f"{lot.lot_no} 已放行，但最新核查结论是 {run.gate_status}")

    # 5. 核查记录与问题
    for run in checks.values():
        if run.lot_id not in lots:
            bad("核查", f"核查#{run.id} 指向不存在的批次 #{run.lot_id}")
        codes = [i.get("code") for i in (run.issues_json or [])]
        for code in codes:
            if code not in DISPOSITION_MAP:
                bad("核查", f"核查#{run.id} 出现未登记的问题代码 {code}")
        if run.gate_status == "allowed" and codes:
            bad("核查", f"核查#{run.id} 结论 allowed 却带问题 {codes}")

    # 6. 处置任务
    for task in tasks:
        if task.issue_code not in DISPOSITION_MAP:
            bad("处置", f"任务#{task.id} 问题代码 {task.issue_code} 不是引擎产出")
        else:
            expect = DISPOSITION_MAP[task.issue_code]
            if task.disposition_type != expect:
                bad(
                    "处置",
                    f"任务#{task.id} {task.issue_code} 的处置方式应为 {expect}，库中是 {task.disposition_type}",
                )
        run = checks.get(task.check_run_id)
        if run is None:
            bad("处置", f"任务#{task.id} 核查 #{task.check_run_id} 不存在")
        elif run.lot_id != task.lot_id:
            bad("处置", f"任务#{task.id} 批次 {task.lot_id} 与核查所属批次 {run.lot_id} 不一致")
        if task.status == "closed":
            if task.closed_at is None or not task.closed_by:
                bad("处置", f"任务#{task.id} 已关闭但缺关闭人/时间")
            if not (task.evidence_json or {}):
                bad("处置", f"任务#{task.id} 已关闭但没有关闭证据")
        elif task.closed_at is not None:
            bad("处置", f"任务#{task.id} 未关闭却有 closed_at")
        if task.due_date and task.due_date < TODAY and task.status != "closed":
            pass  # 逾期是正常业务态，不报

    # 7. 检测
    seen_reports: dict[str, int] = {}
    for test in tests:
        if test.lot_id not in lots:
            bad("检测", f"检测#{test.id} 指向不存在的批次")
        if test.passed is None:
            bad("检测", f"检测#{test.id} 没有判定结论")
        elif test.passed == 0:
            lot = lots.get(test.lot_id)
            if lot and lot.status in {"released"}:
                bad("检测", f"{lot.lot_no} 有不合格检测，批次却仍是已放行（应暂停）")
        if test.tested_at and test.tested_at > TODAY:
            bad("检测", f"检测#{test.id} 检测日期在未来")
        if test.report_no:
            if test.report_no in seen_reports:
                bad(
                    "检测",
                    f"报告号 {test.report_no} 被检测#{seen_reports[test.report_no]} 与 #{test.id} 重复使用",
                )
            else:
                seen_reports[test.report_no] = test.id

    # 8. 证书
    for cert in certs.values():
        lot = lots.get(cert.lot_id)
        if lot is None:
            bad("证书", f"{cert.cert_no} 指向不存在的批次")
            continue
        if cert.status == "issued" and cert.issued_at is None:
            bad("证书", f"{cert.cert_no} 已签发但没有签发时间")
        snap = cert.snapshot_json or {}
        if lot.quantity is not None and snap.get("quantity") is not None:
            if Decimal(str(snap["quantity"])) != Decimal(str(lot.quantity)):
                bad(
                    "证书",
                    f"{cert.cert_no} 证面数量 {snap['quantity']} 与批次数量 {lot.quantity} 不一致",
                )
        cycle = cycles.get(lot.crop_cycle_id)
        if cycle and snap.get("product_name") and snap["product_name"] != cycle.crop_name:
            bad("证书", f"{cert.cert_no} 证面作物「{snap['product_name']}」与茬口「{cycle.crop_name}」不一致")
        if cycle:
            plot = plots.get(cycle.plot_id)
            site = sites.get(plot.base_id) if plot else None
            if site and snap.get("contact_name") and snap["contact_name"] != site.contact_name:
                bad("证书", f"{cert.cert_no} 证面联系人「{snap['contact_name']}」与基地「{site.contact_name}」不一致")
            if site and snap.get("issuer_org") and snap["issuer_org"] != site.base_name:
                bad("证书", f"{cert.cert_no} 证面主体「{snap['issuer_org']}」与基地名「{site.base_name}」不一致")
            if plot and snap.get("plot_code") and snap["plot_code"] != plot.plot_code:
                bad("证书", f"{cert.cert_no} 证面地块「{snap['plot_code']}」与茬口地块「{plot.plot_code}」不一致")
        if cert.status == "issued" and lot.status == "planned":
            bad("证书", f"{cert.cert_no} 已签发，但批次 {lot.lot_no} 还停在 planned")

    # 9. 出库
    shipped_by_cert: dict[int, Decimal] = defaultdict(lambda: Decimal("0"))
    for ship in shipments:
        lot = lots.get(ship.lot_id)
        cert = certs.get(ship.certificate_id)
        if lot is None or cert is None:
            bad("出库", f"{ship.shipment_no} 关联的批次或证书不存在")
            continue
        if cert.lot_id != ship.lot_id:
            bad("出库", f"{ship.shipment_no} 证书 {cert.cert_no} 属于批次 {cert.lot_id}，单据却写 {ship.lot_id}")
        if ship.shipped_at > TODAY:
            bad("出库", f"{ship.shipment_no} 出库日 {ship.shipped_at} 在未来")
        if lot.actual_harvest_date and ship.shipped_at < lot.actual_harvest_date:
            bad("出库", f"{ship.shipment_no} 出库日早于实际采收日 {lot.actual_harvest_date}")
        if ship.status == "shipped":
            shipped_by_cert[ship.certificate_id] += Decimal(str(ship.quantity))
            if cert.status != "issued":
                bad("出库", f"{ship.shipment_no} 挂在未签发的证书 {cert.cert_no} 上")
        if ship.status == "voided" and not (ship.voided_reason and ship.voided_at):
            bad("出库", f"{ship.shipment_no} 已作废但缺原因或时间")

    for cert in certs.values():
        if cert.status != "issued":
            continue
        total = shipped_by_cert.get(cert.id, Decimal("0"))
        cap = (cert.snapshot_json or {}).get("quantity")
        if cap is None:
            bad("出库", f"{cert.cert_no} 证面没有数量，无法核销")
            continue
        if total > Decimal(str(cap)):
            bad("出库", f"{cert.cert_no} 累计出库 {total} 超过证面 {cap}")
        lot = lots.get(cert.lot_id)
        if lot and total > 0 and total == Decimal(str(cap)) and lot.status != "harvested":
            bad("出库", f"{cert.cert_no} 已出满 {total}，批次 {lot.lot_no} 状态却是 {lot.status}")

    # 10. 预警实体引用
    for alert in alerts:
        if alert.entity_type == "harvest_lot" and alert.entity_id:
            if int(alert.entity_id) not in lots:
                bad("预警", f"预警#{alert.id} 指向不存在的批次 {alert.entity_id}")

    # 11. 合格证公开查询要素
    for cert in certs.values():
        if cert.status != "issued":
            continue
        snap = cert.snapshot_json or {}
        if not cert.verify_code:
            bad("证书", f"{cert.cert_no} 缺防伪码")
        for field in ("product_name", "quantity", "issuer_org", "origin_place", "harvest_date"):
            if not snap.get(field):
                bad("证书", f"{cert.cert_no} 证面缺要素 {field}")

    print("\n== 体检结果")
    if not problems:
        print("全部一致，无问题。")
    else:
        for line in problems:
            print("-", line)
        print(f"\n共 {len(problems)} 条。")
finally:
    db.close()
