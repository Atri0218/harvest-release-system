"""在 QC 所属基地下补齐 20 种作物的完整演示业务链。

包含地块、品种档案、茬口、登记证、用药记录、采收批次和检测报告。
该脚本使用幂等业务键，可重复运行。成熟周期、登记资料和检测结果均为系统
联调演示范围，正式使用前必须由 data_steward 替换为真实业务资料。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
import sys

from sqlalchemy import select

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal
from app.core.settings import settings
from app.models.business import (
    CropCycle,
    CropVarietyProfile,
    HarvestLot,
    PesticideRegistration,
    Plot,
    ResidueTest,
    ResidueTestReport,
    Site,
    SprayEvent,
    SprayItem,
)
from app.models.system import User


CROPS = [
    ("CUCUMBER", "黄瓜", "演示黄瓜品种", "transplant", 30, 45, "continuous"),
    ("TOMATO", "番茄", "演示番茄品种", "transplant", 60, 90, "continuous"),
    ("PEPPER", "辣椒", "演示辣椒品种", "transplant", 60, 90, "continuous"),
    ("EGGPLANT", "茄子", "演示茄子品种", "transplant", 60, 85, "continuous"),
    ("LETTUCE", "生菜", "演示生菜品种", "sowing", 30, 50, "single"),
    ("SPINACH", "菠菜", "演示菠菜品种", "sowing", 25, 40, "single"),
    ("PAKCHOI", "小白菜", "演示小白菜品种", "sowing", 20, 35, "single"),
    ("CABBAGE", "甘蓝", "演示甘蓝品种", "transplant", 60, 90, "single"),
    ("BROCCOLI", "西兰花", "演示西兰花品种", "transplant", 60, 90, "single"),
    ("CAULIFLOWER", "花椰菜", "演示花椰菜品种", "transplant", 60, 90, "single"),
    ("CELERY", "芹菜", "演示芹菜品种", "transplant", 70, 100, "single"),
    ("CHIVES", "韭菜", "演示韭菜品种", "sowing", 60, 90, "continuous"),
    ("COWPEA", "豇豆", "演示豇豆品种", "sowing", 45, 60, "continuous"),
    ("ZUCCHINI", "西葫芦", "演示西葫芦品种", "sowing", 35, 50, "continuous"),
    ("RADISH", "萝卜", "演示萝卜品种", "sowing", 30, 60, "single"),
    ("CARROT", "胡萝卜", "演示胡萝卜品种", "sowing", 70, 100, "single"),
    ("ONION", "洋葱", "演示洋葱品种", "transplant", 90, 140, "single"),
    ("GARLIC", "大蒜", "演示大蒜品种", "sowing", 150, 210, "single"),
    ("OKRA", "秋葵", "演示秋葵品种", "sowing", 50, 70, "continuous"),
    ("STRAWBERRY", "草莓", "演示草莓品种", "transplant", 90, 120, "continuous"),
]

# 明确标记为演示登记资料，避免把联调数据误当成真实农药登记依据。
DEMO_REGISTRATIONS = [
    ("DEMO-INS-01", "演示杀虫剂A（吡虫啉复配）", 7, "20.00", "ml/亩"),
    ("DEMO-FUN-01", "演示杀菌剂B（苯醚甲环唑复配）", 10, "40.00", "g/亩"),
    ("DEMO-BIO-01", "演示生物杀虫剂C（苏云金杆菌示例）", 3, "30.00", "ml/亩"),
]
DEMO_ASOF_DATE = date(2026, 11, 12)


def _target_site(db) -> Site:
    qc = db.scalar(select(User).where(User.username == "qc"))
    if qc is not None and qc.base_id is not None:
        site = db.get(Site, qc.base_id)
        if site is None:
            raise RuntimeError(f"QC 绑定的基地 id={qc.base_id} 不存在")
        return site
    site = db.scalar(select(Site).where(Site.base_code == "DEMO-01"))
    if site is None:
        site = Site(
            base_code="DEMO-01",
            base_name="太和县蔬菜示范基地",
            status=1,
            address="安徽省阜阳市太和县",
        )
        db.add(site)
        db.flush()
    if qc is not None:
        qc.base_id = site.id
    return site


def _demo_pdf(lines: list[str]) -> bytes:
    """生成可直接打开的最小 PDF，用于验证原始报告附件下载。"""
    escaped = [
        line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        for line in lines
    ]
    content_lines = ["BT", "/F1 12 Tf", "72 760 Td"]
    for index, line in enumerate(escaped):
        if index:
            content_lines.append("0 -24 Td")
        content_lines.append(f"({line}) Tj")
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
        + stream
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode("ascii"))
        pdf.extend(body)
        pdf.extend(b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(pdf)


def _report_attachment_dir() -> Path:
    path = settings.resolve_path(settings.upload_dir) / "test-reports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _ensure_registrations(db) -> int:
    created = 0
    approved_crops = [crop[0] for crop in CROPS]
    for registration_no, pesticide_name, phi_days, max_dose, dose_unit in DEMO_REGISTRATIONS:
        existing = db.scalar(
            select(PesticideRegistration).where(
                PesticideRegistration.registration_no == registration_no,
                PesticideRegistration.label_version == "demo-v1",
                PesticideRegistration.effective_from == date(2026, 1, 1),
            )
        )
        if existing is not None:
            continue
        db.add(
            PesticideRegistration(
                registration_no=registration_no,
                pesticide_name=pesticide_name,
                label_version="demo-v1",
                effective_from=date(2026, 1, 1),
                approved_crops=approved_crops,
                phi_days_by_crop={crop: phi_days for crop in approved_crops},
                max_times_per_season=3,
                max_dose_per_mu=Decimal(max_dose),
                dose_unit=dose_unit,
                clause_text=(
                    f"演示资料：安全间隔期按 {phi_days} 天联调，"
                    "不能替代中国农药信息网登记标签。"
                ),
                source="系统演示种子数据（不可作为真实登记依据）",
            )
        )
        created += 1
    db.flush()
    return created


def seed() -> dict[str, int]:
    db = SessionLocal()
    try:
        site = _target_site(db)
        stats: dict[str, int] = {
            "plots": 0,
            "cycles": 0,
            "profiles": 0,
            "registrations": _ensure_registrations(db),
            "sprays": 0,
            "lots": 0,
            "reports": 0,
            "report_items": 0,
            "attachments": 0,
        }
        registrations = {
            row.registration_no: row
            for row in db.scalars(
                select(PesticideRegistration).where(
                    PesticideRegistration.registration_no.in_(
                        [item[0] for item in DEMO_REGISTRATIONS]
                    )
                )
            ).all()
        }
        for index, (crop_code, crop_name, variety, basis, days_min, days_max, harvest_type) in enumerate(
            CROPS, start=1
        ):
            plot_code = f"D{index:02d}"
            plot = db.scalar(
                select(Plot).where(
                    Plot.base_id == site.id,
                    Plot.plot_code == plot_code,
                )
            )
            if plot is None:
                plot = Plot(
                    base_id=site.id,
                    plot_code=plot_code,
                    name=f"{plot_code} · {crop_name}示范棚",
                    area_mu=round(1.2 + (index % 5) * 0.35, 2),
                    status=1,
                )
                db.add(plot)
                db.flush()
                stats["plots"] += 1

            profile = db.scalar(
                select(CropVarietyProfile).where(
                    CropVarietyProfile.crop_code == crop_code,
                    CropVarietyProfile.variety == variety,
                    CropVarietyProfile.source_version == "demo-v1",
                )
            )
            if profile is None:
                profile = CropVarietyProfile(
                    crop_code=crop_code,
                    crop_name=crop_name,
                    variety=variety,
                    cultivation_type="greenhouse",
                    maturity_basis=basis,
                    maturity_days_min=days_min,
                    maturity_days_max=days_max,
                    harvest_type=harvest_type,
                    season="2026秋冬演示",
                    region="安徽省太和县",
                    source_doc="系统演示数据，待替换为真实品种资料",
                    source_page=None,
                    source_version="demo-v1",
                    status=1,
                    notes="仅用于系统联调，不能作为实际农艺成熟期依据。",
                )
                db.add(profile)
                db.flush()
                stats["profiles"] += 1

            planned_date = date(2026, 11, 18) + timedelta(days=index // 2)
            cycle = db.scalar(
                select(CropCycle).where(
                    CropCycle.plot_id == plot.id,
                    CropCycle.season == "2026秋冬演示",
                )
            )
            if cycle is None:
                cycle = CropCycle(
                    plot_id=plot.id,
                    variety_profile_id=profile.id,
                    crop_code=crop_code,
                    crop_name=crop_name,
                    crop_category="蔬菜",
                    variety=variety,
                    season="2026秋冬演示",
                    plant_date=planned_date - timedelta(days=days_max),
                    planned_harvest_date=planned_date,
                )
                db.add(cycle)
                db.flush()
                stats["cycles"] += 1
            else:
                cycle.variety_profile_id = profile.id
                cycle.crop_code = crop_code
                cycle.crop_name = crop_name
                cycle.variety = variety

            registration = registrations[DEMO_REGISTRATIONS[(index - 1) % 3][0]]
            phi_days = int(registration.phi_days_by_crop[crop_code])
            # 所有演示施药都必须发生在演示数据截止日之前，避免出现未来用药记录。
            spray_date = min(
                planned_date - timedelta(days=phi_days + (index % 4) + 1),
                DEMO_ASOF_DATE - timedelta(days=2 + index % 3),
            )

            def ensure_spray(
                event_date: date,
                dose: Decimal,
                label: str,
            ) -> None:
                raw_text = (
                    f"{event_date.month}月{event_date.day}日{plot_code}"
                    f"{crop_name}{label}，使用{registration.pesticide_name}"
                )
                existing_event = db.scalar(
                    select(SprayEvent).where(
                        SprayEvent.crop_cycle_id == cycle.id,
                        SprayEvent.raw_text.contains(label),
                    )
                )
                if existing_event is not None:
                    existing_event.spray_date = event_date
                    existing_event.raw_text = raw_text
                    existing_event.confirmed_at = datetime.combine(
                        event_date,
                        datetime.min.time(),
                    )
                    if existing_event.items:
                        existing_event.items[0].dose = dose
                        existing_event.items[0].confirmed_at = datetime.combine(
                            event_date,
                            datetime.min.time(),
                        )
                    return
                event = SprayEvent(
                    crop_cycle_id=cycle.id,
                    spray_date=event_date,
                    raw_text=raw_text,
                    operator="operator",
                    confirmed_by="operator",
                    confirmed_at=datetime.combine(event_date, datetime.min.time()),
                    status="confirmed",
                )
                event.items.append(
                    SprayItem(
                        reg_no_confirmed=registration.registration_no,
                        reg_snapshot_id=registration.id,
                        dose=dose,
                        dose_unit=registration.dose_unit,
                        status="confirmed",
                        confirmed_by="operator",
                        confirmed_at=datetime.combine(event_date, datetime.min.time()),
                    )
                )
                db.add(event)
                stats["sprays"] += 1

            dose = registration.max_dose_per_mu or Decimal("20.00")
            ensure_spray(spray_date, dose, "例行病虫害防治")
            if index in {5, 10, 15, 20}:
                ensure_spray(
                    spray_date - timedelta(days=12),
                    (dose * Decimal("0.85")).quantize(Decimal("0.01")),
                    "早期病虫害预防",
                )
            db.flush()

            lot = db.scalar(
                select(HarvestLot)
                .where(
                    HarvestLot.crop_cycle_id == cycle.id,
                    HarvestLot.status != "cancelled",
                )
                .order_by(HarvestLot.id.desc())
            )
            if lot is None:
                lot = HarvestLot(
                    lot_no=f"H-{planned_date.strftime('%Y%m%d')}-{crop_code[:6]}",
                    crop_cycle_id=cycle.id,
                    planned_harvest_date=planned_date,
                    quantity=Decimal(str(120 + index * 18)),
                    quantity_unit="公斤",
                    status="planned",
                    created_by="operator",
                )
                db.add(lot)
                db.flush()
                stats["lots"] += 1
            elif lot.quantity is None:
                lot.quantity = Decimal(str(120 + index * 18))
                lot.quantity_unit = "公斤"

            formal_sampled_at = datetime.combine(
                spray_date + timedelta(days=2),
                datetime.min.time().replace(hour=8, minute=30),
            )
            preliminary_sampled_at = formal_sampled_at - timedelta(days=3)
            approved = index % 3 != 2
            report_specs = [
                {
                    "report_no": f"DEMO-RPT-2026-{plot_code}-PRE",
                    "sample_no": f"SP-2026-{plot_code}-PRE",
                    "lab_name": "基地快筛实验室（演示）",
                    "sampled_at": preliminary_sampled_at,
                    "received_at": preliminary_sampled_at + timedelta(hours=1),
                    "reported_at": preliminary_sampled_at + timedelta(hours=4),
                    "source_type": "rapid",
                    "status": "approved",
                    "result_scale": Decimal("0.70"),
                    "remarks": "采收前现场快检，用于初步筛查。",
                },
                {
                    "report_no": f"DEMO-RPT-2026-{plot_code}",
                    "sample_no": f"SP-2026-{plot_code}-LAB",
                    "lab_name": (
                        "太和县农产品质量安全检测中心（演示）"
                        if index % 2
                        else "基地快筛实验室（演示）"
                    ),
                    "sampled_at": formal_sampled_at,
                    "received_at": formal_sampled_at + timedelta(hours=2),
                    "reported_at": formal_sampled_at + timedelta(days=1, hours=6),
                    "source_type": "lab" if index % 2 else "rapid",
                    "status": "approved" if approved else "pending_review",
                    "result_scale": Decimal("1.00"),
                    "remarks": "采收前正式检测报告，作为 QC 放行复核依据。",
                },
            ]
            for report_spec in report_specs:
                report_no = str(report_spec["report_no"])
                sample_no = str(report_spec["sample_no"])
                sampled_at = report_spec["sampled_at"]
                received_at = report_spec["received_at"]
                reported_at = report_spec["reported_at"]
                report_status = str(report_spec["status"])
                existing_report = db.scalar(
                    select(ResidueTestReport).where(
                        ResidueTestReport.lot_id == lot.id,
                        ResidueTestReport.report_no == report_no,
                    )
                )
                if existing_report is not None:
                    existing_report.lab_name = str(report_spec["lab_name"])
                    existing_report.sample_no = sample_no
                    existing_report.sampled_at = sampled_at
                    existing_report.received_at = received_at
                    existing_report.reported_at = reported_at
                    existing_report.source_type = str(report_spec["source_type"])
                    existing_report.remarks = str(report_spec["remarks"])
                    existing_report.submitted_at = reported_at + timedelta(minutes=30)
                    if existing_report.status == "approved":
                        existing_report.reviewed_by = "qc"
                        existing_report.reviewed_at = reported_at + timedelta(hours=2)
                        existing_report.review_note = "项目齐全，结果均低于演示限量值。"
                    elif existing_report.status == "pending_review":
                        existing_report.reviewed_by = None
                        existing_report.reviewed_at = None
                        existing_report.review_note = None
                    for item in existing_report.items:
                        item.tested_at = reported_at.date()
                    continue

                report = ResidueTestReport(
                    lot_id=lot.id,
                    report_no=report_no,
                    lab_name=str(report_spec["lab_name"]),
                    sample_no=sample_no,
                    sampled_at=sampled_at,
                    sampled_by="data_steward",
                    sample_location=f"{plot_code} · {crop_name}示范棚",
                    sampling_method="五点随机取样，混匀后四分法缩分",
                    received_at=received_at,
                    reported_at=reported_at,
                    source_type=str(report_spec["source_type"]),
                    attachment_name=f"{report_no}.pdf",
                    attachment_path=f"{report_no}.pdf",
                    attachment_size=0,
                    remarks=str(report_spec["remarks"]),
                    status=report_status,
                    submitted_by="data_steward",
                    submitted_at=reported_at + timedelta(minutes=30),
                    reviewed_by="qc" if report_status == "approved" else None,
                    reviewed_at=(
                        reported_at + timedelta(hours=2)
                        if report_status == "approved"
                        else None
                    ),
                    review_note=(
                        "项目齐全，结果均低于演示限量值。"
                        if report_status == "approved"
                        else None
                    ),
                )
                result_scale = report_spec["result_scale"]
                item_values = [
                    (
                        "吡虫啉",
                        None,
                        Decimal("0.50"),
                        Decimal("0.01"),
                        True,
                        "GB 23200.121",
                    ),
                    (
                        "啶虫脒",
                        (
                            Decimal("0.018") + Decimal(index) * Decimal("0.002")
                        )
                        * result_scale,
                        Decimal("1.00"),
                        None,
                        False,
                        "GB 23200.121",
                    ),
                    (
                        "苯醚甲环唑",
                        (
                            Decimal("0.012") + Decimal(index) * Decimal("0.001")
                        )
                        * result_scale,
                        Decimal("0.50"),
                        None,
                        False,
                        "GB 23200.113",
                    ),
                ]
                for (
                    item_name,
                    result,
                    limit_value,
                    detection_limit,
                    below_detection,
                    method,
                ) in item_values:
                    report.items.append(
                        ResidueTest(
                            lot_id=lot.id,
                            tested_at=reported_at.date(),
                            item=item_name,
                            result=result,
                            limit_value=limit_value,
                            detection_limit=detection_limit,
                            unit="mg/kg",
                            passed=1,
                            below_detection=1 if below_detection else 0,
                            method=method,
                            source=report.source_type,
                            report_no=report_no,
                        )
                    )
                attachment = _report_attachment_dir() / f"{report_no}.pdf"
                if not attachment.exists():
                    attachment.write_bytes(
                        _demo_pdf(
                            [
                                "DEMO ONLY - NOT FOR REGULATORY USE",
                                f"Report No: {report_no}",
                                f"Sample No: {sample_no}",
                                f"Sample: {plot_code} / {crop_code}",
                                "Items: Imidacloprid, Acetamiprid, Difenoconazole",
                                "Conclusion: All demo results are below demo limits.",
                            ]
                        )
                    )
                    stats["attachments"] += 1
                report.attachment_size = attachment.stat().st_size
                db.add(report)
                stats["reports"] += 1
                stats["report_items"] += len(item_values)
                db.flush()

        db.commit()
        return stats
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    result = seed()
    print("演示业务数据补充完成：")
    for key, value in result.items():
        print(f"  {key}=+{value}")
