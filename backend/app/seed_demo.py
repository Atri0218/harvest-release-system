"""演示数据集：在已有种子数据基础上补充一份贴近真实业务的样例数据。

设计原则：
1. 幂等——每条记录按业务唯一键判断是否已存在，重复执行不会产生脏数据。
2. 风格统一——沿用 seed.py 的中文描述、真实农药名称、2026 年茬口与操作人账号。
3. 状态自洽——已放行批次带核查记录与合格证，阻断批次带处置任务与预警。

可单独执行：uv run python -m app.seed_demo
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.core.database import Base, SessionLocal, engine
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
    Site,
    SprayEvent,
    SprayItem,
)

ADMIN = "admin"
QC = "qc"
OPERATOR = "operator"

# --------------------------------------------------------------------------
# 基地与地块
# --------------------------------------------------------------------------
SITES = [
    {
        "base_code": "DEMO-01",
        "base_name": "示范基地",
        "status": 1,
        "address": "浙江省杭州市余杭区良渚街道港南村 88 号",
        "contact_name": "沈建国",
        "contact_phone": "13857123456",
        "credit_code": "91330110MA2CD8XQ7L",
    },
    {
        "base_code": "DEMO-02",
        "base_name": "东部蔬菜基地",
        "status": 1,
        "address": "浙江省杭州市萧山区围垦十五工段",
        "contact_name": "周美凤",
        "contact_phone": "13906567812",
        "credit_code": "91330109MA2GX4TE8K",
    },
    {
        "base_code": "DEMO-03",
        "base_name": "城郊保供基地",
        "status": 1,
        "address": "浙江省嘉兴市南湖区余新镇长秦村",
        "contact_name": "陆志强",
        "contact_phone": "13757320918",
        "credit_code": "91330402MA2CY7NB3R",
    },
]

# (基地编码, 地块编码, 名称, 面积)
PLOTS = [
    ("DEMO-01", "A3-03", "A3-03 棚", "2.50"),
    ("DEMO-01", "A1-01", "A1-01 棚", "3.20"),
    ("DEMO-01", "A2-02", "A2-02 棚", "2.80"),
    ("DEMO-01", "A4-01", "A4-01 露地", "6.00"),
    ("DEMO-02", "B1-01", "B1-01 棚", "3.50"),
    ("DEMO-02", "B1-02", "B1-02 棚", "3.10"),
    ("DEMO-02", "B2-01", "B2-01 露地", "8.40"),
    ("DEMO-02", "B3-01", "B3-01 棚", "2.60"),
    ("DEMO-03", "C1-01", "C1-01 棚", "4.00"),
    ("DEMO-03", "C2-01", "C2-01 露地", "7.20"),
    ("DEMO-03", "C2-02", "C2-02 露地", "5.60"),
    ("DEMO-03", "C3-01", "C3-01 棚", "3.00"),
]

# (地块编码, 作物编码, 作物名, 类别, 品种, 茬口, 播种日, 计划采收)
CYCLES = [
    ("A3-03", "CUCUMBER", "黄瓜", "蔬菜", "津优", "2026 冬春", date(2026, 9, 1), date(2026, 11, 8)),
    ("A1-01", "TOMATO", "番茄", "蔬菜", "合作903", "2026 秋冬", date(2026, 7, 15), date(2026, 11, 12)),
    ("A2-02", "PEPPER", "辣椒", "蔬菜", "湘研15号", "2026 秋冬", date(2026, 7, 28), date(2026, 11, 18)),
    ("A4-01", "LETTUCE", "生菜", "蔬菜", "意大利耐抽薹", "2026 秋", date(2026, 9, 5), date(2026, 11, 5)),
    ("B1-01", "SPINACH", "菠菜", "蔬菜", "尖叶菠菜", "2026 秋", date(2026, 9, 12), date(2026, 11, 6)),
    ("B1-02", "PAKCHOI", "小白菜", "蔬菜", "上海青", "2026 秋", date(2026, 9, 18), date(2026, 11, 2)),
    ("B2-01", "COWPEA", "豇豆", "蔬菜", "之豇28-2", "2026 秋", date(2026, 8, 2), date(2026, 10, 8)),
    ("B3-01", "ZUCCHINI", "西葫芦", "蔬菜", "早青一代", "2026 秋冬", date(2026, 8, 20), date(2026, 10, 15)),
    ("C1-01", "TOMATO", "番茄", "蔬菜", "普罗旺斯", "2026 秋冬", date(2026, 7, 20), date(2026, 11, 20)),
    ("C2-01", "CUCUMBER", "黄瓜", "蔬菜", "中农26号", "2026 秋冬", date(2026, 8, 8), date(2026, 10, 12)),
    ("C2-02", "SPINACH", "菠菜", "蔬菜", "大叶菠菜", "2026 秋", date(2026, 9, 25), date(2026, 11, 22)),
    ("C3-01", "PEPPER", "辣椒", "蔬菜", "螺丝椒", "2026 秋冬", date(2026, 7, 30), date(2026, 11, 25)),
]

# (登记证号, 农药名, 版本, 生效日, 适用作物, 安全间隔期, 每季最多次数, 最大用量, 单位, 条款)
REGISTRATIONS = [
    ("PD20090123", "吡虫啉", "2026-01", date(2026, 1, 1), ["CUCUMBER", "TOMATO"],
     {"CUCUMBER": 7, "TOMATO": 7}, 2, "30.00", "ml/亩", "黄瓜、番茄安全间隔期 7 天，每季最多使用 2 次。"),
    ("PD20110358", "啶虫脒", "2026-01", date(2026, 1, 1), ["CUCUMBER", "PEPPER", "SPINACH"],
     {"CUCUMBER": 5, "PEPPER": 5, "SPINACH": 5}, 2, "20.00", "ml/亩", "黄瓜、辣椒、菠菜安全间隔期 5 天。"),
    ("PD20080716", "高效氯氟氰菊酯", "2026-01", date(2026, 1, 1), ["TOMATO", "PEPPER", "COWPEA"],
     {"TOMATO": 7, "PEPPER": 7, "COWPEA": 7}, 3, "25.00", "ml/亩", "安全间隔期 7 天，每季最多 3 次。"),
    ("PD20120789", "苯醚甲环唑", "2026-01", date(2026, 1, 1), ["CUCUMBER", "TOMATO", "ZUCCHINI"],
     {"CUCUMBER": 10, "TOMATO": 10, "ZUCCHINI": 10}, 3, "40.00", "ml/亩", "安全间隔期 10 天，采收前停止用药。"),
    ("PD20130562", "嘧霉胺", "2026-01", date(2026, 1, 1), ["TOMATO", "CUCUMBER"],
     {"TOMATO": 14, "CUCUMBER": 14}, 2, "60.00", "g/亩", "安全间隔期 14 天，每季最多 2 次。"),
    ("PD20095311", "霜脲氰", "2026-01", date(2026, 1, 1), ["CUCUMBER", "TOMATO", "SPINACH"],
     {"CUCUMBER": 7, "TOMATO": 7, "SPINACH": 7}, 3, "50.00", "g/亩", "黄瓜、番茄、菠菜安全间隔期 7 天。"),
    ("PD20140835", "烯酰吗啉", "2026-01", date(2026, 1, 1), ["CUCUMBER", "ZUCCHINI"],
     {"CUCUMBER": 10, "ZUCCHINI": 10}, 2, "45.00", "g/亩", "安全间隔期 10 天。"),
    ("PD20082654", "多菌灵", "2026-01", date(2026, 1, 1), ["TOMATO", "PEPPER"],
     {"TOMATO": 15, "PEPPER": 15}, 2, "50.00", "g/亩", "安全间隔期 15 天，每季最多 2 次。"),
    ("PD20161102", "阿维菌素", "2026-01", date(2026, 1, 1), ["CUCUMBER", "PEPPER", "COWPEA"],
     {"CUCUMBER": 14, "PEPPER": 14, "COWPEA": 14}, 2, "15.00", "ml/亩", "安全间隔期 14 天，蜜蜂活动期慎用。"),
    ("PD20180207", "甲氨基阿维菌素苯甲酸盐", "2026-01", date(2026, 1, 1),
     ["TOMATO", "COWPEA", "LETTUCE", "PAKCHOI"],
     {"TOMATO": 7, "COWPEA": 7, "LETTUCE": 7, "PAKCHOI": 7}, 2, "10.00", "ml/亩",
     "番茄、豇豆、生菜、小白菜安全间隔期 7 天，每季最多 2 次。"),
]

# (地块编码+作物编码定位茬口, 施药日, 原始记录, 明细)
SPRAYS = [
    ("A3-03", "CUCUMBER", date(2026, 11, 1), "11 月 1 日上午，A3-03 打吡虫啉", [("PD20090123", "25.00", "ml/亩")]),
    ("A1-01", "TOMATO", date(2026, 10, 18), "10 月 18 日番茄棚防治粉虱，用吡虫啉", [("PD20090123", "25.00", "ml/亩")]),
    ("A1-01", "TOMATO", date(2026, 10, 26), "10 月 26 日番茄叶霉病初发，喷嘧霉胺", [("PD20130562", "55.00", "g/亩")]),
    ("A2-02", "PEPPER", date(2026, 10, 20), "10 月 20 日辣椒蚜虫，高效氯氟氰菊酯 20ml", [("PD20080716", "20.00", "ml/亩")]),
    ("A4-01", "LETTUCE", date(2026, 10, 21), "10 月 21 日生菜夜蛾，甲维盐防治", [("PD20180207", "8.00", "ml/亩")]),
    ("B1-01", "SPINACH", date(2026, 10, 15), "10 月 15 日菠菜霜霉病预防，霜脲氰", [("PD20095311", "45.00", "g/亩")]),
    ("B1-02", "PAKCHOI", date(2026, 10, 12), "10 月 12 日小白菜菜青虫，甲维盐 8ml", [("PD20180207", "8.00", "ml/亩")]),
    ("B2-01", "COWPEA", date(2026, 10, 25), "10 月 25 日豇豆豆荚螟，阿维菌素＋氯氟氰菊酯", [("PD20161102", "12.00", "ml/亩"), ("PD20080716", "22.00", "ml/亩")]),
    ("B3-01", "ZUCCHINI", date(2026, 10, 28), "10 月 28 日西葫芦白粉病，苯醚甲环唑", [("PD20120789", "35.00", "ml/亩")]),
    ("C1-01", "TOMATO", date(2026, 10, 30), "10 月 30 日番茄晚疫病，嘧霉胺＋霜脲氰", [("PD20130562", "55.00", "g/亩"), ("PD20095311", "48.00", "g/亩")]),
    ("C2-01", "CUCUMBER", date(2026, 11, 2), "11 月 2 日黄瓜霜霉病，烯酰吗啉 42g", [("PD20140835", "42.00", "g/亩")]),
    ("C2-02", "SPINACH", date(2026, 10, 29), "10 月 29 日菠菜蚜虫，啶虫脒 15ml", [("PD20110358", "15.00", "ml/亩")]),
    ("C3-01", "PEPPER", date(2026, 11, 3), "11 月 3 日辣椒炭疽病，多菌灵 45g", [("PD20082654", "45.00", "g/亩")]),
    ("A2-02", "PEPPER", date(2026, 11, 7), "11 月 7 日辣椒蓟马，阿维菌素 12ml", [("PD20161102", "12.00", "ml/亩")]),
]

# (批次号, 地块编码, 作物编码, 计划采收, 状态, 放行人, 采收日)
# 约定：批次号中的日期即计划采收日，且不早于所在茬口的初收日。
LOTS = [
    ("H-20261102-002", "B1-02", "PAKCHOI", date(2026, 11, 2), "released", QC, date(2026, 11, 2)),
    ("H-20261105-003", "A4-01", "LETTUCE", date(2026, 11, 5), "released", QC, date(2026, 11, 5)),
    ("H-20261106-002", "B1-01", "SPINACH", date(2026, 11, 6), "released", QC, date(2026, 11, 6)),
    ("H-20261108-002", "A3-03", "CUCUMBER", date(2026, 11, 8), "released", QC, date(2026, 11, 8)),
    ("H-20261110-001", "A3-03", "CUCUMBER", date(2026, 11, 10), "released", QC, date(2026, 11, 10)),
    ("H-20261111-001", "B2-01", "COWPEA", date(2026, 11, 11), "pending_release", None, None),
    ("H-20261112-001", "A1-01", "TOMATO", date(2026, 11, 12), "pending_release", None, None),
    ("H-20261114-001", "C2-01", "CUCUMBER", date(2026, 11, 14), "pending_release", None, None),
    ("H-20261119-001", "A2-02", "PEPPER", date(2026, 11, 19), "pending_release", None, None),
    ("H-20261120-001", "C1-01", "TOMATO", date(2026, 11, 20), "pending_release", None, None),
    ("H-20261102-001", "B3-01", "ZUCCHINI", date(2026, 11, 2), "suspended", None, None),
    ("H-20261125-001", "C3-01", "PEPPER", date(2026, 11, 25), "suspended", None, None),
    ("H-20261115-001", "A3-03", "CUCUMBER", date(2026, 11, 15), "planned", None, None),
    ("H-20261122-001", "C2-02", "SPINACH", date(2026, 11, 22), "planned", None, None),
]

# 旧批次号 -> 新批次号（仅用于校正历史库，避免重复建档）
LOT_ALIASES = {
    "H-20261005-001": "H-20261102-002",
    "H-20261012-001": "H-20261105-003",
    "H-20261020-001": "H-20261106-002",
    "H-20261107-001": "H-20261108-002",
    "H-20261103-001": "H-20261112-001",
    "H-20261104-001": "H-20261111-001",
    "H-20261105-001": "H-20261119-001",
    "H-20261106-001": "H-20261120-001",
    "H-20261107-002": "H-20261114-001",
    "H-20261105-002": "H-20261125-001",
    "H-20261108-001": "H-20261110-001",
    "H-20261118-001": "H-20261122-001",
}

# 检测记录：(批次号, 检测日, 项目, 结果, 限值, 单位, 是否合格, 来源, 报告号)
TESTS = [
    ("H-20261102-002", date(2026, 11, 1), "农药残留", "0.008", "0.050", "mg/kg", True, "第三方", "RPT-20261101-01"),
    ("H-20261105-003", date(2026, 11, 4), "农药残留", "0.012", "0.050", "mg/kg", True, "第三方", "RPT-20261104-01"),
    ("H-20261106-002", date(2026, 11, 5), "农药残留", "0.021", "0.050", "mg/kg", True, "第三方", "RPT-20261105-01"),
    ("H-20261108-002", date(2026, 11, 7), "农药残留", "0.010", "0.050", "mg/kg", True, "自检", "RPT-20261107-01"),
    ("H-20261110-001", date(2026, 11, 9), "农药残留", "0.010", "0.050", "mg/kg", True, "自检", "RPT-20261109-05"),
    ("H-20261111-001", date(2026, 11, 9), "农药残留", "0.018", "0.050", "mg/kg", True, "第三方", "RPT-20261109-01"),
    ("H-20261112-001", date(2026, 11, 8), "农药残留", "0.015", "0.050", "mg/kg", True, "第三方", "RPT-20261108-01"),
    ("H-20261114-001", date(2026, 11, 9), "农药残留", "0.009", "0.050", "mg/kg", True, "自检", "RPT-20261109-04"),
    ("H-20261119-001", date(2026, 11, 9), "农药残留", "0.031", "0.050", "mg/kg", True, "自检", "RPT-20261109-02"),
    ("H-20261120-001", date(2026, 11, 9), "农药残留", "0.024", "0.050", "mg/kg", True, "第三方", "RPT-20261109-03"),
    ("H-20261102-001", date(2026, 11, 2), "农药残留", "0.068", "0.050", "mg/kg", False, "第三方", "RPT-20261102-01"),
    ("H-20261125-001", date(2026, 11, 9), "农药残留", "0.055", "0.050", "mg/kg", False, "第三方", "RPT-20261109-07"),
]

# 批次采收量（公斤）：合格证必须载明数量，没有数量的证在现实里开不出来
LOT_QUANTITY = {
    "H-20261102-002": "320.00",
    "H-20261105-003": "180.00",
    "H-20261106-002": "210.00",
    "H-20261108-002": "460.00",
    "H-20261110-001": "380.00",
    "H-20261111-001": "240.00",
    "H-20261112-001": "520.00",
    "H-20261114-001": "410.00",
    "H-20261119-001": "290.00",
    "H-20261120-001": "480.00",
    "H-20261102-001": "350.00",
    "H-20261125-001": "260.00",
    "H-20261115-001": "300.00",
    "H-20261122-001": "150.00",
}

# 已放行批次的合格证
CERTIFICATES = [
    ("QC-20261102-A1B2C3", "H-20261102-002", date(2026, 11, 2)),
    ("QC-20261105-D4E5F6", "H-20261105-003", date(2026, 11, 5)),
    ("QC-20261106-G7H8I9", "H-20261106-002", date(2026, 11, 6)),
    ("QC-20261108-3E48BB", "H-20261108-002", date(2026, 11, 8)),
    ("QC-20261110-368E78", "H-20261110-001", date(2026, 11, 10)),
]

# 阻断批次的处置任务：(批次号, 问题码, 处置类型, 描述, 状态)
TASKS = [
    ("H-20261102-001", "RESIDUE_TEST_FAILED", "retest_or_dispose", "西葫芦残留超标 0.068 mg/kg，需全批扣留并复检", "open"),
    ("H-20261102-001", "PHI_NOT_SATISFIED", "delay", "苯醚甲环唑安全间隔期至 11-07，计划 11-02 采收过早", "open"),
    ("H-20261125-001", "RESIDUE_TEST_FAILED", "retest_or_dispose", "辣椒残留 0.055 mg/kg 接近限值，重新抽样复检", "open"),
]

# 预警：(基地编码, 类型, 级别, 标题, 内容, 实体类型, 实体ID)
ALERTS = [
    ("DEMO-02", "residue_exceeded", "high", "西葫芦批次残留超标",
     "批次 H-20261102-001 农药残留检测 0.068 mg/kg，超过 0.05 mg/kg 限值。", "lot", "H-20261102-001"),
    ("DEMO-03", "residue_exceeded", "high", "辣椒批次残留接近限值",
     "批次 H-20261125-001 检测结果 0.055 mg/kg，已触发阻断复核。", "lot", "H-20261125-001"),
    ("DEMO-01", "phi_not_satisfied", "medium", "黄瓜茬口安全间隔期临界",
     "茬口 A3-03 黄瓜最近施药 11-01，安全间隔期 7 天，最早可采日 11-08。", "cycle", "A3-03"),
    ("DEMO-02", "task_overdue", "low", "处置任务临近到期",
     "批次 H-20261102-001 的复检处置任务将在 3 日内到期，请及时跟进。", "task", "H-20261102-001"),
]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _get_or_create(db, model, lookup: dict, **values):
    obj = db.scalar(select(model).filter_by(**lookup))
    if obj is not None:
        return obj, False
    obj = model(**lookup, **values)
    db.add(obj)
    db.flush()
    return obj, True


def seed_demo(db) -> dict[str, int]:
    """幂等写入演示数据，返回各实体新增数量。"""
    stats: dict[str, int] = {}

    def bump(key: str, created: bool) -> None:
        if created:
            stats[key] = stats.get(key, 0) + 1

    # 基地
    sites: dict[str, Site] = {}
    for item in SITES:
        site, created = _get_or_create(
            db,
            Site,
            {"base_code": item["base_code"]},
            **{key: value for key, value in item.items() if key != "base_code"},
        )
        if not created:
            # 合格证主体信息只在缺失时补齐，不覆盖人工维护过的内容
            for field in ("address", "contact_name", "contact_phone", "credit_code"):
                if not getattr(site, field, None) and item.get(field):
                    setattr(site, field, item[field])
                    bump("sites_profile", True)
        if not created and site.base_name != item["base_name"]:
            site.base_name = item["base_name"]
        sites[item["base_code"]] = site
        bump("sites", created)

    # 地块
    plots: dict[str, Plot] = {}
    for base_code, plot_code, name, area in PLOTS:
        plot, created = _get_or_create(
            db, Plot, {"base_id": sites[base_code].id, "plot_code": plot_code},
            name=name, area_mu=Decimal(area), status=1,
        )
        plots[plot_code] = plot
        bump("plots", created)

    # 登记证
    regs: dict[str, PesticideRegistration] = {}
    for no, name, version, eff, crops, phi, times, dose, unit, clause in REGISTRATIONS:
        reg, created = _get_or_create(
            db, PesticideRegistration,
            {"registration_no": no, "label_version": version, "effective_from": eff},
            pesticide_name=name, approved_crops=crops, phi_days_by_crop=phi,
            max_times_per_season=times, max_dose_per_mu=Decimal(dose), dose_unit=unit,
            clause_text=clause, source="演示登记资料",
        )
        regs[no] = reg
        bump("registrations", created)
        # 已存在的登记证按演示定义校正适用作物与安全间隔期，
        # 避免早期 seed.py 建立的记录（仅含黄瓜）沿用旧范围
        if not created and (
            reg.approved_crops != crops
            or reg.phi_days_by_crop != phi
            or reg.clause_text != clause
        ):
            reg.approved_crops = crops
            reg.phi_days_by_crop = phi
            reg.clause_text = clause
            bump("registrations_fixed", True)

    # 茬口
    cycles: dict[tuple[str, str], CropCycle] = {}
    for plot_code, crop_code, crop_name, category, variety, season, plant, harvest in CYCLES:
        cycle, created = _get_or_create(
            db, CropCycle,
            {"plot_id": plots[plot_code].id, "crop_code": crop_code, "season": season},
            crop_name=crop_name, crop_category=category, variety=variety,
            plant_date=plant, planned_harvest_date=harvest,
        )
        cycles[(plot_code, crop_code)] = cycle
        bump("cycles", created)
        # 已存在的茬口按演示定义校正日期，保证生育期与农艺常识一致
        if not created:
            drift = False
            if cycle.plant_date != plant:
                cycle.plant_date = plant
                drift = True
            if cycle.planned_harvest_date != harvest:
                cycle.planned_harvest_date = harvest
                drift = True
            if drift:
                bump("cycles_fixed", True)

    # 施药记录
    for plot_code, crop_code, spray_date, raw_text, items in SPRAYS:
        cycle = cycles.get((plot_code, crop_code))
        if cycle is None:
            continue
        existing = db.scalar(select(SprayEvent).where(SprayEvent.raw_text == raw_text))
        if existing is not None:
            continue
        event = SprayEvent(
            crop_cycle_id=cycle.id,
            spray_date=spray_date,
            raw_text=raw_text,
            operator=OPERATOR,
            confirmed_by=OPERATOR,
            confirmed_at=datetime.combine(spray_date, datetime.min.time()),
            status="confirmed",
        )
        for reg_no, dose, unit in items:
            reg = regs.get(reg_no)
            event.items.append(
                SprayItem(
                    reg_no_confirmed=reg_no,
                    reg_snapshot_id=reg.id if reg else None,
                    dose=Decimal(dose),
                    dose_unit=unit,
                    status="confirmed",
                    confirmed_by=OPERATOR,
                )
            )
        db.add(event)
        bump("sprays", True)
    db.flush()

    # 批次及其核查痕迹
    for lot_no, plot_code, crop_code, planned, status, release_by, actual in LOTS:
        cycle = cycles.get((plot_code, crop_code))
        if cycle is None:
            continue
        # 历史库中若存在旧编号，就地改名，避免同一批次被重复建档
        for old_no, new_no in LOT_ALIASES.items():
            if new_no != lot_no:
                continue
            legacy = db.scalar(select(HarvestLot).where(HarvestLot.lot_no == old_no))
            if legacy is not None:
                legacy.lot_no = lot_no
                db.flush()
                bump("lots_renamed", True)
                break
        lot, created = _get_or_create(
            db, HarvestLot, {"lot_no": lot_no},
            crop_cycle_id=cycle.id,
            planned_harvest_date=planned,
            actual_harvest_date=actual,
            status=status,
            created_by=ADMIN,
            release_by=release_by,
            released_at=(datetime.combine(actual, datetime.min.time()) if actual else None),
        )
        bump("lots", created)
        quantity = LOT_QUANTITY.get(lot_no)
        if quantity and lot.quantity is None:
            lot.quantity = Decimal(quantity)
            lot.quantity_unit = "公斤"
            bump("lots_quantity", True)
        if not created:
            # 已存在的批次按演示定义校正日期与归属，保证批次号与采收日一致。
            # 注意：实际采收日是业务动作留下的痕迹，不能因为种子定义为空就抹掉，
            # 否则已放行批次会退化成「released 却没有实际采收日」。
            drift = False
            if lot.crop_cycle_id != cycle.id:
                lot.crop_cycle_id = cycle.id
                drift = True
            if lot.planned_harvest_date != planned:
                lot.planned_harvest_date = planned
                drift = True
            if actual is not None and lot.actual_harvest_date != actual:
                lot.actual_harvest_date = actual
                drift = True
            if actual and lot.released_at != datetime.combine(actual, datetime.min.time()):
                lot.released_at = datetime.combine(actual, datetime.min.time())
                drift = True
            if drift:
                bump("lots_fixed", True)
            continue

        # 每个批次一条核查记录，保证详情页有证据
        if status in {"released", "pending_release"}:
            gate, issues = "allowed", []
        elif status == "suspended":
            gate, issues = "blocked", [
                {"code": "RESIDUE_TEST_FAILED", "severity": "blocked",
                 "message": "检测结果超过限量值，批次被阻断", "evidence": {"rule": "residue_limit"}},
            ]
        else:  # planned：尚未核查，等待检测
            gate, issues = "needs_review", []
        run = CheckRun(
            lot_id=lot.id,
            input_hash=_sha(f"{lot_no}-{planned.isoformat()}"),
            gate_status=gate,
            issues_json=issues,
            evidence_json={"lot_no": lot_no, "crop_code": crop_code},
        )
        db.add(run)
        db.flush()
        lot.latest_check_run_id = run.id

        # 阻断批次配套处置任务
        for task_lot, code, dtype, desc, tstatus in TASKS:
            if task_lot != lot_no:
                continue
            db.add(
                CorrectiveTask(
                    lot_id=lot.id,
                    check_run_id=run.id,
                    issue_code=code,
                    disposition_type=dtype,
                    description=desc,
                    due_date=planned + timedelta(days=3),
                    status=tstatus,
                    evidence_json={"source": "演示数据"},
                    closed_by=(QC if tstatus == "closed" else None),
                    closed_at=(datetime.combine(planned, datetime.min.time()) if tstatus == "closed" else None),
                )
            )
            bump("tasks", True)

    # 检测记录
    for lot_no, tested_at, item, result, limit, unit, passed, source, report in TESTS:
        lot = db.scalar(select(HarvestLot).where(HarvestLot.lot_no == lot_no))
        if lot is None:
            continue
        existing = db.scalar(select(ResidueTest).where(
            ResidueTest.lot_id == lot.id, ResidueTest.report_no == report))
        if existing is not None:
            continue
        db.add(
            ResidueTest(
                lot_id=lot.id, tested_at=tested_at, item=item,
                result=Decimal(result), limit_value=Decimal(limit), unit=unit,
                passed=1 if passed else 0, source=source, report_no=report,
            )
        )
        bump("tests", True)

    # 合格证
    for cert_no, lot_no, issued in CERTIFICATES:
        lot = db.scalar(select(HarvestLot).where(HarvestLot.lot_no == lot_no))
        if lot is None:
            continue
        existing = db.scalar(select(Certificate).where(Certificate.cert_no == cert_no))
        if existing is not None:
            continue
        db.add(
            Certificate(
                cert_no=cert_no, lot_id=lot.id, status="issued",
                check_result={"release_by": QC, "gate_status": "allowed"},
                issuer=QC, issued_at=datetime.combine(issued, datetime.min.time()),
            )
        )
        bump("certificates", True)

    # 预警
    for base_code, atype, severity, title, message, entity_type, entity_id in ALERTS:
        dedupe = f"{atype}:{entity_type}:{entity_id}"
        existing = db.scalar(select(Alert).where(Alert.dedupe_key == dedupe))
        if existing is not None:
            continue
        db.add(
            Alert(
                base_id=sites[base_code].id,
                alert_type=atype,
                severity=severity,
                title=title,
                message=message,
                entity_type=entity_type,
                entity_id=entity_id,
                status="open",
                dedupe_key=dedupe,
            )
        )
        bump("alerts", True)

    db.commit()
    return stats


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        stats = seed_demo(db)
        total = sum(stats.values())
        print(f"演示数据补充完成，共新增 {total} 条：")
        labels = {
            "sites": "基地", "plots": "地块", "cycles": "茬口", "registrations": "登记证",
            "sprays": "施药记录", "lots": "批次", "tests": "检测记录",
            "certificates": "合格证", "tasks": "处置任务", "alerts": "预警",
            "cycles_fixed": "茬口日期校正", "registrations_fixed": "登记证范围校正",
            "lots_renamed": "批次号校正", "lots_fixed": "批次日期校正",
        }
        for key, value in stats.items():
            print(f"  {labels.get(key, key):<8} +{value}")
        if not stats:
            print("  （数据已存在，无需补充）")
    finally:
        db.close()


if __name__ == "__main__":
    main()
