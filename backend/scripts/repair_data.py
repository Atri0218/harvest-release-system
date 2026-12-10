"""一次性数据修复：消除体检发现的不一致，可重复执行（幂等）。

用法（在 backend 目录下执行）：
    ./.venv/Scripts/python.exe scripts/repair_data.py
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

import json
from datetime import date, datetime

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.business import (
    Certificate,
    CheckRun,
    CorrectiveTask,
    HarvestLot,
    ResidueTest,
    SprayEvent,
    SprayItem,
)
from app.models.system import User
from app.schemas.business import LotDecisionRequest
from app.services.lot_service import decision_lot, run_check_with_meta

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_DIR.mkdir(exist_ok=True)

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

LEGACY_ISSUE_ALIASES = {"RESIDUE_EXCEEDED": "RESIDUE_TEST_FAILED"}
LEGACY_DISPOSITION_ALIASES = {"retest": "retest_or_dispose", "retest_or_dispose": "retest_or_dispose"}

log: list[str] = []


def note(msg: str) -> None:
    log.append(msg)
    print("-", msg)


db = SessionLocal()
try:
    admin = db.scalar(select(User).where(User.username == "admin"))
    assert admin is not None

    # 1. 已放行批次缺实际采收日：按核查/证面口径补齐，并重跑核查留下新凭证
    for lot in db.scalars(select(HarvestLot).where(HarvestLot.status == "released")).all():
        if lot.actual_harvest_date is not None:
            continue
        cert = db.scalar(
            select(Certificate).where(
                Certificate.lot_id == lot.id, Certificate.status == "issued"
            )
        )
        snap_date = (cert.snapshot_json or {}).get("harvest_date") if cert else None
        target = date.fromisoformat(snap_date) if snap_date else (lot.released_at or datetime.now()).date()
        if target > date.today():
            target = date.today()
        lot.actual_harvest_date = target
        db.commit()
        note(f"批次 {lot.lot_no} 补实际采收日 {target}")

        run, created = run_check_with_meta(db, lot, admin)
        note(
            f"批次 {lot.lot_no} 重新核查 → #{run.id} {run.gate_status}"
            f"（{'新建' if created else '复用'}）"
        )
        if run.gate_status != "allowed":
            note(f"!! 批次 {lot.lot_no} 重跑核查为 {run.gate_status}，需人工确认")

        if cert is not None:
            snapshot = dict(cert.snapshot_json or {})
            if snapshot.get("harvest_date") != target.isoformat():
                snapshot["harvest_date"] = target.isoformat()
                cert.snapshot_json = snapshot
                db.commit()
                note(f"合格证 {cert.cert_no} 证面采收日校正为 {target}")

    # 2. 空壳批次（无数量、无任何证据）：不物理删除，按业务规则取消，保留流水
    for lot in db.scalars(select(HarvestLot).where(HarvestLot.quantity.is_(None))).all():
        refs = {
            "checks": db.scalar(select(CheckRun.id).where(CheckRun.lot_id == lot.id)),
            "certs": db.scalar(select(Certificate.id).where(Certificate.lot_id == lot.id)),
            "tests": db.scalar(select(ResidueTest.id).where(ResidueTest.lot_id == lot.id)),
            "tasks": db.scalar(select(CorrectiveTask.id).where(CorrectiveTask.lot_id == lot.id)),
        }
        if any(refs.values()):
            note(f"批次 {lot.lot_no} 无数量但有关联记录 {refs}，跳过")
            continue
        if lot.status in {"planned", "pending_release"}:
            decision_lot(
                db,
                lot,
                LotDecisionRequest(action="cancel", reason="重复测试建单，无数量且无证据，作废"),
                admin,
            )
            note(f"批次 {lot.lot_no} 无数量无证据，已按业务规则作废（保留状态流水）")

    # 3. 问题代码与处置方式归一到引擎口径
    for run in db.scalars(select(CheckRun)).all():
        issues = [dict(issue) for issue in (run.issues_json or [])]
        changed = False
        for issue in issues:
            code = issue.get("code")
            if code in LEGACY_ISSUE_ALIASES:
                issue["code"] = LEGACY_ISSUE_ALIASES[code]
                changed = True
        if changed:
            # JSON 列没有变更追踪，必须整体赋新对象才会写库
            run.issues_json = issues
            note(f"核查 #{run.id} 问题代码归一为引擎口径")
    db.commit()

    for task in db.scalars(select(CorrectiveTask)).all():
        original_code = task.issue_code
        if original_code in LEGACY_ISSUE_ALIASES:
            task.issue_code = LEGACY_ISSUE_ALIASES[original_code]
        expected = DISPOSITION_MAP.get(task.issue_code)
        if expected and task.disposition_type != expected:
            note(
                f"任务 #{task.id} {task.issue_code} 处置方式 {task.disposition_type} → {expected}"
            )
            task.disposition_type = expected
        elif original_code != task.issue_code:
            note(f"任务 #{task.id} 问题代码 {original_code} → {task.issue_code}")
    db.commit()

    # 4. 检测日期不能晚于今天
    for test in db.scalars(select(ResidueTest)).all():
        if test.tested_at and test.tested_at > date.today():
            old = test.tested_at
            test.tested_at = test.created_at.date() if test.created_at else date.today()
            if test.report_no and old.strftime("%Y%m%d") in test.report_no:
                test.report_no = test.report_no.replace(
                    old.strftime("%Y%m%d"), test.tested_at.strftime("%Y%m%d")
                )
            note(
                f"检测 #{test.id}（批次 {test.lot_id}）检测日 {old} → {test.tested_at}，"
                f"报告号 {test.report_no}"
            )
    db.commit()

    # 6. 证面采收日与批次实际采收日对齐（仅在批次已放行、证面缺失口径时）
    for cert in db.scalars(select(Certificate)).all():
        lot = db.get(HarvestLot, cert.lot_id)
        if lot is None or lot.actual_harvest_date is None:
            continue
        snapshot = dict(cert.snapshot_json or {})
        snap_date = snapshot.get("harvest_date")
        if snap_date and snap_date != lot.actual_harvest_date.isoformat():
            snapshot["harvest_date"] = lot.actual_harvest_date.isoformat()
            cert.snapshot_json = snapshot
            note(
                f"合格证 {cert.cert_no} 证面采收日 {snap_date} → "
                f"{lot.actual_harvest_date}（与批次一致）"
            )
    db.commit()

    # 5. 施药明细：标为 confirmed 却没有登记证快照的，按证号回填
    for item in db.scalars(select(SprayItem).where(SprayItem.status == "confirmed")).all():
        if item.reg_snapshot_id is not None or not item.reg_no_confirmed:
            continue
        event = db.get(SprayEvent, item.spray_event_id)
        if event is None or event.spray_date is None:
            continue
        from app.models.business import PesticideRegistration

        reg = db.scalar(
            select(PesticideRegistration)
            .where(
                PesticideRegistration.registration_no == item.reg_no_confirmed,
                PesticideRegistration.effective_from <= event.spray_date,
                (PesticideRegistration.effective_to.is_(None))
                | (PesticideRegistration.effective_to >= event.spray_date),
            )
            .order_by(PesticideRegistration.effective_from.desc())
        )
        if reg and not reg.revoked_at:
            item.reg_snapshot_id = reg.id
            note(f"明细 #{item.id} 回填登记证快照 {reg.registration_no}/{reg.label_version}")
    db.commit()

    print("\n== 修复完成")
    print(f"共执行 {len(log)} 项操作。")
finally:
    db.close()
