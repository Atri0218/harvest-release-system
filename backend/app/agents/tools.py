"""工具实现：真正读写数据库的函数集合。

约定：每个 handler 接收 (db, user, args)，返回
    {"summary": 一句话结果, "data": 结构化结果, "evidence": 证据引用, "warnings": 提示}
写工具的 handler 只会在用户确认后执行（见 gateway）。
"""

from __future__ import annotations

import csv
import io
import re
import time
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppError
from app.core.settings import settings
from app.engine.phi import dose_exceeds
from app.models.business import (
    Alert,
    Certificate,
    CheckRun,
    CropCycle,
    CorrectiveTask,
    HarvestLot,
    LotStatusLog,
    PesticideRegistration,
    Plot,
    ResidueTest,
    ResidueTestReport,
    ShipmentRecord,
    Site,
    SprayEvent,
    SprayItem,
)
from app.models.system import User
from app.schemas.business import HarvestLotCreate
from app.services import artifact_service, operations_service, pesticide_lexicon, retrieval_service
from app.services.audit_service import write_audit
from app.services.harvest_window_service import build_harvest_window
from app.services.lot_service import create_lot, delete_lot, run_check_with_meta

EXPORT_DIR = Path(__file__).resolve().parents[2] / "exports"
_WEATHER_CACHE: dict[tuple[str, int], tuple[float, dict[str, Any]]] = {}


# ---------------------------------------------------------------- 公共工具
def _scoped_cycle(db: Session, user: User, cycle_id: int) -> tuple[CropCycle, Plot, Site]:
    cycle = db.get(CropCycle, cycle_id)
    if cycle is None:
        raise AppError("CROP_CYCLE_NOT_FOUND", f"茬口 {cycle_id} 不存在", 404)
    plot = db.get(Plot, cycle.plot_id)
    if plot is None:
        raise AppError("CROP_CYCLE_NOT_FOUND", f"茬口 {cycle_id} 没有关联地块", 404)
    if user.role != "admin" and plot.base_id != user.base_id:
        # 越权访问一律按“不存在”处理，不泄露其他基地数据是否存在
        raise AppError("CROP_CYCLE_NOT_FOUND", f"茬口 {cycle_id} 不存在", 404)
    site = db.get(Site, plot.base_id)
    return cycle, plot, site


def _scoped_lot(db: Session, user: User, lot_no: str) -> tuple[HarvestLot, CropCycle, Plot]:
    lot = db.scalar(select(HarvestLot).where(HarvestLot.lot_no == lot_no))
    if lot is None:
        raise AppError("LOT_NOT_FOUND", f"批次 {lot_no} 不存在", 404)
    cycle = db.get(CropCycle, lot.crop_cycle_id)
    plot = db.get(Plot, cycle.plot_id) if cycle else None
    if plot is None or (user.role != "admin" and plot.base_id != user.base_id):
        raise AppError("LOT_NOT_FOUND", f"批次 {lot_no} 不存在", 404)
    return lot, cycle, plot


def _base_code_of(db: Session, plot: Plot) -> str | None:
    site = db.get(Site, plot.base_id)
    return site.base_code if site else None


# ---------------------------------------------------------------- 只读工具
def list_harvest_candidates(
    db: Session,
    user: User,
    args: dict[str, Any],
) -> dict[str, Any]:
    horizon_days = max(0, min(int(args.get("horizon_days") or 30), 365))
    limit = max(1, min(int(args.get("limit") or 20), 100))
    crop = str(args.get("crop") or "").strip()
    window = build_harvest_window(
        db,
        user,
        horizon_days=horizon_days,
    )
    items = [
        item.model_dump(mode="json")
        for item in window.items
        if not crop or crop in item.crop_name or crop in (item.variety or "")
    ][:limit]
    return {
        "summary": f"未来 {horizon_days} 天找到 {len(items)} 个采收候选",
        "data": {
            "generated_at": window.generated_at.isoformat(),
            "horizon_days": horizon_days,
            "summary": window.summary.model_dump(),
            "items": items,
        },
        "evidence": [f"cycle:{item['cycle_id']}" for item in items],
        "warnings": (
            ["存在缺少定植日、成熟周期或登记证证据的地块，未知项不会生成批次"]
            if any(item["status"] == "unknown" for item in items)
            else []
        ),
    }


def get_weather_forecast(
    _db: Session,
    _user: User,
    args: dict[str, Any],
) -> dict[str, Any]:
    if settings.weather_provider not in {"open_meteo", "amap"}:
        raise AppError(
            "WEATHER_PROVIDER_UNSUPPORTED",
            f"暂不支持的天气供应商：{settings.weather_provider}",
            422,
        )
    days = max(1, min(int(args.get("days") or 7), 14))
    now = time.monotonic()
    cache_key = (settings.weather_provider, days)
    cached = _WEATHER_CACHE.get(cache_key)
    if cached and now - cached[0] < settings.weather_cache_minutes * 60:
        return cached[1]
    if settings.weather_provider == "amap":
        if not settings.amap_weather_api_key:
            raise AppError(
                "WEATHER_KEY_MISSING",
                "未配置 AMAP_WEATHER_API_KEY，无法查询高德天气",
                503,
            )
        try:
            response = httpx.get(
                "https://restapi.amap.com/v3/weather/weatherInfo",
                params={
                    "city": settings.weather_city_adcode,
                    "extensions": "all",
                    "key": settings.amap_weather_api_key,
                },
                timeout=min(settings.tool_timeout_seconds, 10),
                follow_redirects=True,
            )
            response.raise_for_status()
            payload = response.json()
            if payload.get("status") != "1":
                raise AppError(
                    "WEATHER_PROVIDER_ERROR",
                    f"高德天气返回异常：{payload.get('info') or payload.get('infocode')}",
                    503,
                )
            casts = (payload.get("forecasts") or [{}])[0].get("casts") or []
        except (httpx.HTTPError, ValueError, IndexError) as exc:
            raise AppError(
                "WEATHER_UNAVAILABLE",
                "天气服务暂时不可用，请稍后重试",
                503,
            ) from exc
        risk_labels = {"none": 0, "low": 1, "medium": 2, "high": 3}
        forecasts = []
        overall_risk = "none"
        for cast in casts[:days]:
            weather_text = f"{cast.get('dayweather') or ''}/{cast.get('nightweather') or ''}"
            risks: list[dict[str, str]] = []
            if any(keyword in weather_text for keyword in ("暴雨", "大雨", "雷阵雨")):
                risks.append(
                    {
                        "type": "rain",
                        "level": "high",
                        "message": "预报有明显降雨或雷雨，露地施药和采收需调整",
                    }
                )
            elif any(keyword in weather_text for keyword in ("中雨", "小雨", "阵雨")):
                risks.append(
                    {
                        "type": "rain",
                        "level": "medium",
                        "message": "有降雨，露地喷药窗口和采收安排需现场确认",
                    }
                )
            try:
                wind_max = max(
                    int(value)
                    for value in re.findall(r"\d+", str(cast.get("daypower") or "0"))
                )
            except ValueError:
                wind_max = 0
            if wind_max >= 6:
                risks.append(
                    {
                        "type": "wind",
                        "level": "high",
                        "message": "风力较大，不宜喷药，并需检查大棚设施",
                    }
                )
            elif wind_max >= 4:
                risks.append(
                    {
                        "type": "wind",
                        "level": "medium",
                        "message": "风力偏高，喷药可能发生漂移",
                    }
                )
            day_risk = "none"
            for risk in risks:
                if risk_labels[risk["level"]] > risk_labels[day_risk]:
                    day_risk = risk["level"]
            if risk_labels[day_risk] > risk_labels[overall_risk]:
                overall_risk = day_risk
            forecasts.append(
                {
                    "date": cast.get("date"),
                    "weather": weather_text,
                    "temperature_max": cast.get("daytemp"),
                    "temperature_min": cast.get("nighttemp"),
                    "precipitation_mm": None,
                    "precipitation_probability": None,
                    "wind_speed_max_kmh": None,
                    "wind_power": cast.get("daypower"),
                    "risk_level": day_risk,
                    "risks": risks,
                }
            )
        result = {
            "summary": (
                f"{settings.weather_location_name}未来 {len(forecasts)} 天天气已获取，"
                f"综合风险 {overall_risk}"
            ),
            "data": {
                "mode": "weather_forecast",
                "location": settings.weather_location_name,
                "timezone": "Asia/Shanghai",
                "days": len(forecasts),
                "overall_risk": overall_risk,
                "forecasts": forecasts,
                "source": "高德天气",
                "agriculture_boundary": (
                    "天气风险仅用于农事提醒，不能替代棚内监测、田间核查或 QC 放行。"
                ),
            },
            "evidence": [
                f"weather:amap:{item['date']}" for item in forecasts
            ],
        }
        _WEATHER_CACHE[cache_key] = (now, result)
        return result
    try:
        response = httpx.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": settings.taihe_latitude,
                "longitude": settings.taihe_longitude,
                "daily": ",".join(
                    [
                        "weather_code",
                        "temperature_2m_max",
                        "temperature_2m_min",
                        "precipitation_sum",
                        "precipitation_probability_max",
                        "wind_speed_10m_max",
                    ]
                ),
                "timezone": "Asia/Shanghai",
                "forecast_days": days,
                "wind_speed_unit": "kmh",
            },
            timeout=min(settings.tool_timeout_seconds, 10),
            follow_redirects=True,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise AppError(
            "WEATHER_UNAVAILABLE",
            "天气服务暂时不可用，请稍后重试",
            503,
        ) from exc

    daily = payload.get("daily") or {}
    weather_codes = {
        0: "晴",
        1: "大部晴朗",
        2: "局部多云",
        3: "阴",
        45: "有雾",
        48: "雾凇",
        51: "小毛毛雨",
        53: "毛毛雨",
        55: "较强毛毛雨",
        61: "小雨",
        63: "中雨",
        65: "大雨",
        71: "小雪",
        73: "中雪",
        75: "大雪",
        80: "小阵雨",
        81: "中阵雨",
        82: "强阵雨",
        95: "雷暴",
        96: "雷暴伴小冰雹",
        99: "雷暴伴大冰雹",
    }
    dates = daily.get("time") or []
    forecasts = []
    risk_labels = {"none": 0, "low": 1, "medium": 2, "high": 3}
    overall_risk = "none"
    for index, forecast_date in enumerate(dates):
        rain = float(daily.get("precipitation_sum", [None] * len(dates))[index] or 0)
        probability = int(
            daily.get("precipitation_probability_max", [0] * len(dates))[index] or 0
        )
        wind = float(daily.get("wind_speed_10m_max", [0] * len(dates))[index] or 0)
        temp_max = daily.get("temperature_2m_max", [None] * len(dates))[index]
        temp_min = daily.get("temperature_2m_min", [None] * len(dates))[index]
        code = int(daily.get("weather_code", [0] * len(dates))[index] or 0)
        risks: list[dict[str, str]] = []
        if rain >= 10:
            risks.append(
                {
                    "type": "rain",
                    "level": "high",
                    "message": "降雨量较大，露地施药易被冲刷，采收和运输需评估排水",
                }
            )
        elif rain >= 2:
            risks.append(
                {
                    "type": "rain",
                    "level": "medium",
                    "message": "有降雨，露地喷药窗口和采收安排需现场确认",
                }
            )
        if wind >= 30:
            risks.append(
                {
                    "type": "wind",
                    "level": "high",
                    "message": "风力较大，不宜喷药，并需检查大棚设施",
                }
            )
        elif wind >= 20:
            risks.append(
                {
                    "type": "wind",
                    "level": "medium",
                    "message": "风力偏高，喷药可能发生漂移",
                }
            )
        if temp_max is not None and float(temp_max) >= 35:
            risks.append(
                {
                    "type": "heat",
                    "level": "high",
                    "message": "最高气温较高，需关注大棚通风和作物热害",
                }
            )
        if temp_min is not None and float(temp_min) <= 2:
            risks.append(
                {
                    "type": "cold",
                    "level": "high",
                    "message": "最低气温接近或低于霜冻风险，需关注保温",
                }
            )
        day_risk = "none"
        for risk in risks:
            if risk_labels[risk["level"]] > risk_labels[day_risk]:
                day_risk = risk["level"]
        if risk_labels[day_risk] > risk_labels[overall_risk]:
            overall_risk = day_risk
        forecasts.append(
            {
                "date": forecast_date,
                "weather": weather_codes.get(code, f"天气代码 {code}"),
                "temperature_max": temp_max,
                "temperature_min": temp_min,
                "precipitation_mm": rain,
                "precipitation_probability": probability,
                "wind_speed_max_kmh": wind,
                "risk_level": day_risk,
                "risks": risks,
            }
        )
    result = {
        "summary": (
            f"{settings.weather_location_name}未来 {days} 天天气已获取，"
            f"综合风险 {overall_risk}"
        ),
        "data": {
            "mode": "weather_forecast",
            "location": settings.weather_location_name,
            "latitude": payload.get("latitude"),
            "longitude": payload.get("longitude"),
            "timezone": payload.get("timezone"),
            "days": days,
            "overall_risk": overall_risk,
            "forecasts": forecasts,
            "source": "Open-Meteo",
            "agriculture_boundary": (
                "天气风险仅用于农事提醒，不能替代棚内监测、田间核查或 QC 放行。"
            ),
        },
        "evidence": [f"weather:open-meteo:{date}" for date in dates],
    }
    _WEATHER_CACHE[cache_key] = (now, result)
    return result


def find_cycles(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    stmt = (
        select(CropCycle, Plot, Site)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .join(Site, Site.id == Plot.base_id)
    )
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
    if crop := args.get("crop"):
        stmt = stmt.where(CropCycle.crop_name.contains(str(crop)))
    if plot_code := args.get("plot_code"):
        stmt = stmt.where(Plot.plot_code == str(plot_code))
    if base_code := args.get("base_code"):
        stmt = stmt.where(Site.base_code == str(base_code))
    rows = db.execute(stmt.order_by(CropCycle.id.desc()).limit(8)).all()
    items = [
        {
            "cycle_id": cycle.id,
            "crop": cycle.crop_name,
            "crop_code": cycle.crop_code,
            "variety": cycle.variety,
            "plot_code": plot.plot_code,
            "base_code": site.base_code,
            "plant_date": cycle.plant_date.isoformat(),
            "planned_harvest_date": cycle.planned_harvest_date.isoformat(),
        }
        for cycle, plot, site in rows
    ]
    summary = f"找到 {len(items)} 个茬口" if items else "没有匹配的茬口"
    return {
        "summary": summary,
        "data": {"count": len(items), "items": items},
        "evidence": [f"cycle:{i['cycle_id']}" for i in items],
    }


def _forecast_candidate(
    db: Session,
    user: User,
    cycle_id: int,
):
    window = build_harvest_window(db, user, horizon_days=3650)
    candidate = next((item for item in window.items if item.cycle_id == cycle_id), None)
    if candidate is None:
        raise AppError(
            "HARVEST_CANDIDATE_NOT_FOUND",
            "预测清单中没有该茬口，可能已结束或不在数据范围内",
            404,
        )
    return candidate


def preview_create_harvest_lot_from_forecast(
    db: Session,
    user: User,
    args: dict[str, Any],
) -> dict[str, Any]:
    if user.role != "operator":
        raise AppError("HARVEST_REPORT_FORBIDDEN", "仅生产统计员可以上报采收批次", 403)
    cycle_id = int(args["cycle_id"])
    cycle, plot, site = _scoped_cycle(db, user, cycle_id)
    candidate = _forecast_candidate(db, user, cycle_id)
    if candidate.active_lot_id:
        raise AppError(
            "HARVEST_LOT_EXISTS",
            f"该茬口已有活跃批次 {candidate.active_lot_no}",
            409,
        )
    if candidate.status == "unknown":
        raise AppError(
            "HARVEST_FORECAST_INCOMPLETE",
            f"预测证据不足：{candidate.note}",
            422,
        )
    if candidate.earliest_harvest_date is None:
        raise AppError(
            "HARVEST_DATE_UNKNOWN",
            "当前无法计算综合最早可采日",
            422,
        )
    raw_date = args.get("planned_harvest_date")
    planned = (
        date.fromisoformat(str(raw_date))
        if raw_date
        else candidate.earliest_harvest_date
    )
    if planned < candidate.earliest_harvest_date:
        raise AppError(
            "HARVEST_DATE_CONFLICT",
            f"计划采收日 {planned} 早于综合最早可采日 {candidate.earliest_harvest_date}",
            409,
        )
    warnings: list[str] = []
    if candidate.maturity_end_date and planned > candidate.maturity_end_date:
        warnings.append(
            f"计划日已超过预测成熟窗口结束日 {candidate.maturity_end_date}，请现场确认是否仍适采"
        )
    quantity = args.get("quantity")
    quantity_unit = str(args.get("quantity_unit") or "公斤")
    return {
        "action_type": "create_harvest_lot_from_forecast",
        "target_type": "crop_cycle",
        "target_id": str(cycle.id),
        "preview": {
            "基地": site.base_name,
            "地块": plot.plot_code,
            "作物": cycle.crop_name,
            "品种": candidate.variety or cycle.variety,
            "品种档案": candidate.variety_profile_id,
            "生育起点": candidate.maturity_basis,
            "起点日期": cycle.plant_date.isoformat() if cycle.plant_date else None,
            "成熟周期": (
                f"{candidate.maturity_days_min}-{candidate.maturity_days_max} 天"
            ),
            "采收类型": candidate.harvest_type,
            "成熟周期来源": candidate.maturity_source,
            "预测成熟窗口": (
                f"{candidate.maturity_start_date} 至 {candidate.maturity_end_date}"
            ),
            "安全间隔期结束日": candidate.phi_clear_date,
            "综合最早可采日": candidate.earliest_harvest_date,
            "计划采收日": planned.isoformat(),
            "预计数量": quantity,
            "数量单位": quantity_unit,
            "创建后状态": "planned（草稿，仍需检测、核查和 QC 放行）",
        },
        "warnings": warnings,
        "undo": {"kind": "delete_forecast_lot"},
    }


def create_harvest_lot_from_forecast(
    db: Session,
    user: User,
    args: dict[str, Any],
) -> dict[str, Any]:
    if user.role != "operator":
        raise AppError("HARVEST_REPORT_FORBIDDEN", "仅生产统计员可以上报采收批次", 403)
    cycle_id = int(args["cycle_id"])
    candidate = _forecast_candidate(db, user, cycle_id)
    if candidate.active_lot_id:
        raise AppError(
            "HARVEST_LOT_EXISTS",
            f"该茬口已有活跃批次 {candidate.active_lot_no}",
            409,
        )
    if candidate.status == "unknown" or candidate.earliest_harvest_date is None:
        raise AppError("HARVEST_FORECAST_INCOMPLETE", "预测证据不足，不能创建批次", 422)
    planned = date.fromisoformat(
        str(args.get("planned_harvest_date") or candidate.earliest_harvest_date)
    )
    if planned < candidate.earliest_harvest_date:
        raise AppError(
            "HARVEST_DATE_CONFLICT",
            "计划采收日早于综合最早可采日",
            409,
        )
    lot_no = f"H-{planned.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    lot = create_lot(
        db,
        HarvestLotCreate(
            lot_no=lot_no,
            crop_cycle_id=cycle_id,
            planned_harvest_date=planned,
            quantity=args.get("quantity"),
            quantity_unit=str(args.get("quantity_unit") or "公斤"),
        ),
        user,
    )
    write_audit(
        db,
        user,
        action="agent_create_harvest_lot_from_forecast",
        entity_type="harvest_lot",
        entity_id=lot.id,
        detail={
            "cycle_id": cycle_id,
            "forecast_earliest": candidate.earliest_harvest_date.isoformat(),
            "maturity_window": [
                candidate.maturity_start_date.isoformat()
                if candidate.maturity_start_date
                else None,
                candidate.maturity_end_date.isoformat()
                if candidate.maturity_end_date
                else None,
            ],
            "planned_harvest_date": planned.isoformat(),
        },
    )
    db.commit()
    return {
        "summary": f"已创建批次 {lot.lot_no}，当前为草稿状态",
        "data": {
            "lot_id": lot.id,
            "lot_no": lot.lot_no,
            "cycle_id": cycle_id,
            "planned_harvest_date": planned.isoformat(),
            "status": lot.status,
        },
        "evidence": [f"lot:{lot.lot_no}", f"cycle:{cycle_id}"],
        "undo": {"kind": "delete_forecast_lot", "lot_id": lot.id},
    }


def list_recent_sprays(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    days = int(args.get("days") or 30)
    limit = int(args.get("limit") or 5)
    since = date.today() - timedelta(days=days)
    stmt = (
        select(SprayEvent, CropCycle, Plot)
        .join(CropCycle, CropCycle.id == SprayEvent.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .options(selectinload(SprayEvent.items))
        .where(SprayEvent.spray_date >= since)
    )
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
    if cycle_id := args.get("cycle_id"):
        stmt = stmt.where(SprayEvent.crop_cycle_id == int(cycle_id))
    if crop := args.get("crop"):
        stmt = stmt.where(CropCycle.crop_name.contains(str(crop)))
    if plot_code := args.get("plot_code"):
        stmt = stmt.where(Plot.plot_code == str(plot_code))
    rows = db.execute(
        stmt.order_by(SprayEvent.spray_date.desc(), SprayEvent.id.desc()).limit(limit)
    ).all()
    items = []
    for event, cycle, plot in rows:
        regs = []
        for item in event.items:
            reg = db.get(PesticideRegistration, item.reg_snapshot_id) if item.reg_snapshot_id else None
            regs.append(
                {
                    "reg_no": item.reg_no_confirmed,
                    "pesticide": reg.pesticide_name if reg else None,
                    "dose": float(item.dose) if item.dose is not None else None,
                    "dose_unit": item.dose_unit,
                    "status": item.status,
                }
            )
        items.append(
            {
                "event_id": event.id,
                "cycle_id": cycle.id,
                "crop": cycle.crop_name,
                "plot_code": plot.plot_code,
                "spray_date": event.spray_date.isoformat(),
                "raw_text": event.raw_text,
                "operator": event.operator,
                "status": event.status,
                "items": regs,
            }
        )
    return {
        "summary": f"近 {days} 天共 {len(items)} 条施药记录",
        "data": {"count": len(items), "items": items},
        "evidence": [f"spray:{i['event_id']}" for i in items],
    }


def _query_registrations(
    db: Session, *, reg_no: str | None, name: str | None
) -> list[PesticideRegistration]:
    stmt = select(PesticideRegistration).where(PesticideRegistration.revoked_at.is_(None))
    if reg_no:
        stmt = stmt.where(PesticideRegistration.registration_no == str(reg_no))
    elif name:
        stmt = stmt.where(PesticideRegistration.pesticide_name.contains(str(name)))
    else:
        return []
    return list(
        db.scalars(stmt.order_by(PesticideRegistration.effective_from.desc()).limit(5)).all()
    )


def get_pesticide_registration(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    reg_no = str(args.get("reg_no") or "").strip() or None
    pesticide = str(args.get("pesticide") or "").strip() or None
    if not reg_no and not pesticide:
        raise AppError("TOOL_BAD_PARAMS", "需要提供 pesticide 或 reg_no 之一", 422)

    rows = _query_registrations(db, reg_no=reg_no, name=pesticide)
    correction = None
    warnings: list[str] = []
    # 字面查不到时按拼音回退：口语/语音常把「吡虫啉」写成「比虫林」
    if not rows and pesticide:
        correction = pesticide_lexicon.correct_name(db, pesticide)
        if correction and correction.changed:
            rows = _query_registrations(db, reg_no=None, name=correction.standard)
            if rows:
                warnings.append(
                    f"药剂名称按拼音纠正：{correction.original} → {correction.standard}，"
                    "请与用户确认后再登记"
                )
    items = [
        {
            "reg_no": r.registration_no,
            "pesticide": r.pesticide_name,
            "label_version": r.label_version,
            "approved_crops": r.approved_crops or [],
            "phi_days_by_crop": r.phi_days_by_crop or {},
            "max_times_per_season": r.max_times_per_season,
            "max_dose_per_mu": float(r.max_dose_per_mu) if r.max_dose_per_mu is not None else None,
            "dose_unit": r.dose_unit,
            "clause_text": r.clause_text,
        }
        for r in rows
    ]
    if items:
        summary = f"查到 {len(items)} 条登记证"
        if correction and correction.changed:
            summary = f"按拼音纠正为「{correction.standard}」后查到 {len(items)} 条登记证"
    elif correction and correction.changed:
        summary = f"未查到「{pesticide}」，最接近的是「{correction.standard}」，但该药未登记"
    else:
        summary = "未找到该药剂的登记证"
    data: dict[str, Any] = {"count": len(items), "items": items}
    if correction and correction.changed:
        data["correction"] = correction.as_dict()
    payload: dict[str, Any] = {
        "summary": summary,
        "data": data,
        "evidence": [f"reg:{i['reg_no']}" for i in items],
    }
    if warnings:
        payload["warnings"] = warnings
    return payload


def review_pesticide_label(
    db: Session,
    user: User,
    args: dict[str, Any],
) -> dict[str, Any]:
    reg_no = str(args.get("reg_no") or "").strip()
    pesticide = str(args.get("pesticide") or "").strip()
    crop_code = str(args.get("crop_code") or "").strip().upper() or None
    if not reg_no and not pesticide:
        raise AppError("TOOL_BAD_PARAMS", "需要提供 reg_no 或 pesticide", 422)
    lookup = get_pesticide_registration(
        db,
        user,
        {"reg_no": reg_no or None, "pesticide": pesticide or None},
    )
    registration_numbers = [
        item["reg_no"] for item in lookup["data"].get("items", [])
    ]
    registrations = (
        db.scalars(
            select(PesticideRegistration)
            .where(PesticideRegistration.registration_no.in_(registration_numbers))
            .order_by(PesticideRegistration.effective_from.desc())
        ).all()
        if registration_numbers
        else []
    )
    today = date.today()
    issues: list[dict[str, str]] = []
    if not registrations:
        issues.append(
            {
                "code": "REGISTRATION_NOT_FOUND",
                "message": "未找到可用于审查的农药登记证",
            }
        )
    if len({row.registration_no for row in registrations}) > 1:
        issues.append(
            {
                "code": "MULTIPLE_REGISTRATIONS",
                "message": "药剂名称对应多个登记证版本，必须补充标签或登记证号",
            }
        )

    registration_views = []
    applicable_ids: list[int] = []
    for registration in registrations:
        valid = (
            registration.revoked_at is None
            and registration.effective_from <= today
            and (
                registration.effective_to is None
                or registration.effective_to >= today
            )
        )
        approved = (
            crop_code in (registration.approved_crops or [])
            if crop_code
            else None
        )
        phi_days = (
            (registration.phi_days_by_crop or {}).get(crop_code)
            if crop_code
            else None
        )
        is_demo = "演示" in (registration.source or "") or "demo" in (
            registration.label_version or ""
        ).lower()
        if not valid:
            issues.append(
                {
                    "code": "REGISTRATION_INVALID",
                    "message": (
                        f"登记证 {registration.registration_no} 当前无效、过期或已撤销"
                    ),
                }
            )
        if approved is False:
            issues.append(
                {
                    "code": "CROP_NOT_APPROVED",
                    "message": (
                        f"登记证 {registration.registration_no} 未核准用于 {crop_code}"
                    ),
                }
            )
        if crop_code and approved and phi_days is None:
            issues.append(
                {
                    "code": "PHI_MISSING",
                    "message": (
                        f"登记证 {registration.registration_no} 缺少 {crop_code} "
                        "的安全间隔期"
                    ),
                }
            )
        if is_demo:
            issues.append(
                {
                    "code": "DEMO_REGISTRATION_ONLY",
                    "message": (
                        f"{registration.registration_no} 是演示登记资料，"
                        "不能替代中国农药信息网登记标签"
                    ),
                }
            )
        if valid and (approved is not False) and (
            not crop_code or phi_days is not None
        ):
            applicable_ids.append(registration.id)
        registration_views.append(
            {
                "id": registration.id,
                "reg_no": registration.registration_no,
                "pesticide": registration.pesticide_name,
                "label_version": registration.label_version,
                "valid_on_review_date": valid,
                "effective_from": registration.effective_from.isoformat(),
                "effective_to": (
                    registration.effective_to.isoformat()
                    if registration.effective_to
                    else None
                ),
                "revoked_at": (
                    registration.revoked_at.isoformat()
                    if registration.revoked_at
                    else None
                ),
                "approved_crops": registration.approved_crops or [],
                "target_crop": crop_code,
                "target_crop_approved": approved,
                "phi_days": phi_days,
                "max_dose_per_mu": (
                    str(registration.max_dose_per_mu)
                    if registration.max_dose_per_mu is not None
                    else None
                ),
                "dose_unit": registration.dose_unit,
                "max_times_per_season": registration.max_times_per_season,
                "source": registration.source,
                "is_demo": is_demo,
            }
        )

    usage_summary: list[dict[str, Any]] = []
    if args.get("include_usage", True) and registration_numbers:
        usage_stmt = (
            select(SprayItem, SprayEvent, CropCycle, Plot)
            .join(SprayEvent, SprayEvent.id == SprayItem.spray_event_id)
            .join(CropCycle, CropCycle.id == SprayEvent.crop_cycle_id)
            .join(Plot, Plot.id == CropCycle.plot_id)
            .where(
                SprayItem.reg_no_confirmed.in_(registration_numbers),
            )
        )
        if user.role != "admin":
            usage_stmt = usage_stmt.where(Plot.base_id == user.base_id)
        usage_rows = db.execute(
            usage_stmt.order_by(SprayEvent.spray_date.desc(), SprayItem.id.desc())
        ).all()
        grouped: dict[int, dict[str, Any]] = {}
        for item, event, cycle, plot in usage_rows:
            row = grouped.setdefault(
                cycle.id,
                {
                    "cycle_id": cycle.id,
                    "crop_code": cycle.crop_code,
                    "crop_name": cycle.crop_name,
                    "plot_code": plot.plot_code,
                    "usage_count": 0,
                    "latest_spray_date": None,
                },
            )
            row["usage_count"] += 1
            if event.spray_date and (
                row["latest_spray_date"] is None
                or event.spray_date.isoformat() > row["latest_spray_date"]
            ):
                row["latest_spray_date"] = event.spray_date.isoformat()
        cycle_ids = list(grouped)
        if cycle_ids:
            lots = db.scalars(
                select(HarvestLot)
                .where(
                    HarvestLot.crop_cycle_id.in_(cycle_ids),
                    HarvestLot.status.notin_(["closed", "cancelled"]),
                )
                .order_by(HarvestLot.id.desc())
            ).all()
            for lot in lots:
                if lot.crop_cycle_id in grouped:
                    grouped[lot.crop_cycle_id].setdefault("active_lots", []).append(
                        {"lot_no": lot.lot_no, "status": lot.status}
                    )
        usage_summary = sorted(
            grouped.values(),
            key=lambda row: (
                row["latest_spray_date"] or "",
                row["usage_count"],
            ),
            reverse=True,
        )

    unique_registration_numbers = {
        row.registration_no for row in registrations
    }
    if not registrations:
        conclusion = "not_found"
    elif not applicable_ids:
        conclusion = "not_applicable"
    elif len(unique_registration_numbers) > 1:
        conclusion = "requires_label_confirmation"
    else:
        conclusion = "applicable"
    return {
        "summary": (
            f"审查 {len(registrations)} 条登记证，结论 {conclusion}；"
            f"发现 {len(issues)} 项风险"
        ),
        "data": {
            "mode": "pesticide_label_review",
            "query": {
                "reg_no": reg_no or None,
                "pesticide": pesticide or None,
                "crop_code": crop_code,
            },
            "conclusion": conclusion,
            "registrations": registration_views,
            "usage_summary": usage_summary,
            "issues": issues,
            "correction": lookup["data"].get("correction"),
        },
        "evidence": [
            *[f"reg:{row.registration_no}" for row in registrations],
            *[
                f"cycle:{row['cycle_id']}"
                for row in usage_summary
            ],
        ],
        "warnings": [issue["message"] for issue in issues],
    }


def search_knowledge(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()
    if not query:
        raise AppError("TOOL_BAD_PARAMS", "query 不能为空", 422)
    top_k = int(args.get("top_k") or 4)
    chunks = retrieval_service.search_knowledge(db, query, top_k=top_k, user=user)
    items = []
    for chunk in chunks:
        payload = chunk.model_dump() if hasattr(chunk, "model_dump") else dict(chunk)
        items.append(
            {
                "title": payload.get("document_title") or payload.get("title"),
                "snippet": (payload.get("content") or payload.get("snippet") or "")[:400],
                "score": payload.get("score"),
            }
        )
    return {
        "summary": f"检索到 {len(items)} 个制度片段" if items else "知识库没有相关内容",
        "data": {"count": len(items), "items": items},
        "evidence": [f"knowledge:{i['title']}" for i in items if i.get("title")],
    }


def list_harvest_lots(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    limit = int(args.get("limit") or 10)
    stmt = (
        select(HarvestLot, CropCycle, Plot, Site)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .join(Site, Site.id == Plot.base_id)
    )
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
    if status := args.get("status"):
        stmt = stmt.where(HarvestLot.status == str(status))
    if crop := args.get("crop"):
        stmt = stmt.where(CropCycle.crop_name.contains(str(crop)))
    if month := args.get("month"):
        try:
            year, mon = (int(x) for x in str(month).split("-")[:2])
        except ValueError as exc:
            raise AppError("TOOL_BAD_PARAMS", "month 格式应为 YYYY-MM", 422) from exc
        start = date(year, mon, 1)
        end = date(year + 1, 1, 1) if mon == 12 else date(year, mon + 1, 1)
        stmt = stmt.where(
            HarvestLot.planned_harvest_date >= start, HarvestLot.planned_harvest_date < end
        )
    rows = db.execute(stmt.order_by(HarvestLot.planned_harvest_date).limit(limit)).all()
    items = [
        {
            "lot_no": lot.lot_no,
            "status": lot.status,
            "crop": cycle.crop_name,
            "plot_code": plot.plot_code,
            "base_code": site.base_code,
            "planned_harvest_date": lot.planned_harvest_date.isoformat(),
            "release_by": lot.release_by,
        }
        for lot, cycle, plot, site in rows
    ]
    return {
        "summary": f"共 {len(items)} 个批次",
        "data": {"count": len(items), "items": items},
        "evidence": [f"lot:{i['lot_no']}" for i in items],
    }


def list_blocked_harvest_lots(
    db: Session,
    user: User,
    args: dict[str, Any],
) -> dict[str, Any]:
    limit = max(1, min(int(args.get("limit") or 200), 500))
    gate_statuses = ["blocked", "undecidable"]
    if args.get("include_needs_review", False):
        gate_statuses.append("needs_review")
    stmt = (
        select(HarvestLot, CropCycle, Plot, Site, CheckRun)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .join(Site, Site.id == Plot.base_id)
        .join(CheckRun, CheckRun.id == HarvestLot.latest_check_run_id)
        .where(
            HarvestLot.status.notin_(["released", "harvested", "closed", "cancelled"]),
            CheckRun.gate_status.in_(gate_statuses),
        )
    )
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
    if month := args.get("month"):
        try:
            year, mon = (int(item) for item in str(month).split("-")[:2])
            start = date(year, mon, 1)
            end = date(year + 1, 1, 1) if mon == 12 else date(year, mon + 1, 1)
        except ValueError as exc:
            raise AppError("TOOL_BAD_PARAMS", "month 格式应为 YYYY-MM", 422) from exc
        stmt = stmt.where(
            HarvestLot.planned_harvest_date >= start,
            HarvestLot.planned_harvest_date < end,
        )
    rows = db.execute(
        stmt.order_by(
            HarvestLot.planned_harvest_date,
            HarvestLot.id,
        ).limit(limit)
    ).all()
    lot_ids = [lot.id for lot, _cycle, _plot, _site, _check in rows]
    tasks = (
        db.scalars(
            select(CorrectiveTask)
            .where(
                CorrectiveTask.lot_id.in_(lot_ids),
                CorrectiveTask.status.in_(["open", "in_progress", "submitted"]),
            )
            .order_by(CorrectiveTask.id.desc())
        ).all()
        if lot_ids
        else []
    )
    tasks_by_lot: dict[int, list[CorrectiveTask]] = {}
    for task in tasks:
        tasks_by_lot.setdefault(task.lot_id, []).append(task)

    role_by_issue = {
        "PHI_NOT_SATISFIED": "operator",
        "SPRAY_DATE_MISSING": "operator",
        "DOSE_MISSING": "operator",
        "REGISTRATION_UNCONFIRMED": "data_steward",
        "REGISTRATION_NOT_EFFECTIVE": "data_steward",
        "CROP_NOT_APPROVED": "data_steward",
        "PHI_MISSING": "data_steward",
        "RESIDUE_TEST_MISSING": "data_steward",
        "RESIDUE_TEST_FAILED": "qc",
        "RESIDUE_REPORT_PENDING_REVIEW": "qc",
    }
    risk_rank = {"blocked": 3, "undecidable": 2, "needs_review": 1}
    items = []
    for lot, cycle, plot, site, check in rows:
        issues = check.issues_json or []
        open_tasks = tasks_by_lot.get(lot.id, [])
        roles = {
            role_by_issue.get(str(issue.get("code")), "qc")
            for issue in issues
        }
        roles.update(
            task.assignee_role for task in open_tasks if task.assignee_role
        )
        real_task_names = [
            task.assignee_name for task in open_tasks if task.assignee_name
        ]
        items.append(
            {
                "lot_id": lot.id,
                "lot_no": lot.lot_no,
                "lot_status": lot.status,
                "base_name": site.base_name,
                "plot_code": plot.plot_code,
                "plot_name": plot.name,
                "crop_name": cycle.crop_name,
                "variety": cycle.variety,
                "planned_harvest_date": lot.planned_harvest_date.isoformat(),
                "gate_status": check.gate_status,
                "risk_level": (
                    "critical"
                    if check.gate_status == "blocked"
                    else "high"
                    if check.gate_status == "undecidable"
                    else "medium"
                ),
                "blocker_codes": [issue.get("code") for issue in issues],
                "blocker_reason": "；".join(
                    str(issue.get("message") or issue.get("code"))
                    for issue in issues
                ),
                "open_task_count": len(open_tasks),
                "task_assignees": real_task_names,
                "required_roles": sorted(roles),
                "checked_at": check.created_at.isoformat(),
                "rule_version": check.rule_version,
            }
        )
    items.sort(
        key=lambda item: (
            -risk_rank.get(item["gate_status"], 0),
            item["planned_harvest_date"],
        )
    )
    return {
        "summary": f"生成 {len(items)} 个采收阻断批次",
        "data": {
            "mode": "blocked_lot_report",
            "month": args.get("month"),
            "gate_statuses": gate_statuses,
            "count": len(items),
            "items": items,
        },
        "evidence": [f"lot:{item['lot_no']}" for item in items],
    }


def get_lot_check(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    lot, _cycle, _plot = _scoped_lot(db, user, str(args.get("lot_no") or ""))
    if not lot.latest_check_run_id:
        return {
            "summary": f"批次 {lot.lot_no} 尚未核查",
            "data": {"lot_no": lot.lot_no, "status": lot.status, "gate_status": None, "issues": []},
            "evidence": [f"lot:{lot.lot_no}"],
        }
    run = db.get(CheckRun, lot.latest_check_run_id)
    issues = (run.issues_json or []) if run else []
    return {
        "summary": f"批次 {lot.lot_no} 核查结论 {run.gate_status if run else '未知'}，问题 {len(issues)} 条",
        "data": {
            "lot_no": lot.lot_no,
            "status": lot.status,
            "gate_status": run.gate_status if run else None,
            "checked_at": run.created_at.isoformat() if run else None,
            "issues": [
                {"code": i.get("code"), "severity": i.get("severity"), "message": i.get("message")}
                for i in issues
            ],
            "evidence": (run.evidence_json or {}) if run else {},
        },
        "evidence": [f"check:{run.id}"] if run else [f"lot:{lot.lot_no}"],
    }


def list_residue_tests(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    limit = int(args.get("limit") or 10)
    stmt = (
        select(ResidueTest, HarvestLot, CropCycle, Plot)
        .join(HarvestLot, HarvestLot.id == ResidueTest.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
    if lot_no := args.get("lot_no"):
        stmt = stmt.where(HarvestLot.lot_no == str(lot_no))
    if month := args.get("month"):
        try:
            year, mon = (int(x) for x in str(month).split("-")[:2])
        except ValueError as exc:
            raise AppError("TOOL_BAD_PARAMS", "month 格式应为 YYYY-MM", 422) from exc
        start = date(year, mon, 1)
        end = date(year + 1, 1, 1) if mon == 12 else date(year, mon + 1, 1)
        stmt = stmt.where(ResidueTest.tested_at >= start, ResidueTest.tested_at < end)
    if (passed := args.get("passed")) is not None:
        stmt = stmt.where(ResidueTest.passed == (1 if passed else 0))
    rows = db.execute(stmt.order_by(ResidueTest.tested_at.desc()).limit(limit)).all()
    items = [
        {
            "test_id": test.id,
            "lot_no": lot.lot_no,
            "crop": cycle.crop_name,
            "tested_at": test.tested_at.isoformat(),
            "item": test.item,
            "result": float(test.result),
            "limit_value": float(test.limit_value) if test.limit_value is not None else None,
            "unit": test.unit,
            "passed": bool(test.passed),
            "report_no": test.report_no,
            "source": test.source,
        }
        for test, lot, cycle, _plot in rows
    ]
    return {
        "summary": f"共 {len(items)} 条检测记录，其中 {sum(1 for i in items if not i['passed'])} 条超标",
        "data": {"count": len(items), "items": items},
        "evidence": [f"test:{i['test_id']}" for i in items],
    }


def verify_test_reports(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    """按批次核验多份检测报告的证据完整性和放行可用性。

    这里不替代 QC 复核，只把报告归属、时间、状态、项目覆盖和证据缺口
    转成确定性的复核清单，避免模型凭摘要猜测。
    """
    limit = max(1, min(int(args.get("limit") or 30), 100))
    lot_no = str(args.get("lot_no") or "").strip()
    report_no = str(args.get("report_no") or "").strip()
    stmt = (
        select(ResidueTestReport, HarvestLot, CropCycle, Plot)
        .join(HarvestLot, HarvestLot.id == ResidueTestReport.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .options(selectinload(ResidueTestReport.items))
    )
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
    if lot_no:
        stmt = stmt.where(HarvestLot.lot_no == lot_no)
    if report_no:
        stmt = stmt.where(ResidueTestReport.report_no == report_no)
    if status := args.get("status"):
        stmt = stmt.where(ResidueTestReport.status == str(status))
    if month := args.get("month"):
        try:
            year, mon = (int(item) for item in str(month).split("-")[:2])
            start = datetime(year, mon, 1)
            end = datetime(year + 1, 1, 1) if mon == 12 else datetime(
                year,
                mon + 1,
                1,
            )
        except ValueError as exc:
            raise AppError("TOOL_BAD_PARAMS", "month 格式应为 YYYY-MM", 422) from exc
        stmt = stmt.where(
            ResidueTestReport.reported_at >= start,
            ResidueTestReport.reported_at < end,
        )
    rows = db.execute(
        stmt.order_by(
            ResidueTestReport.reported_at.desc(),
            ResidueTestReport.id.desc(),
        ).limit(limit)
    ).all()

    cycle_ids = {cycle.id for _report, _lot, cycle, _plot in rows}
    sprays = (
        db.scalars(
            select(SprayEvent)
            .where(SprayEvent.crop_cycle_id.in_(cycle_ids))
            .options(
                selectinload(SprayEvent.items).selectinload(SprayItem.registration)
            )
            .order_by(SprayEvent.spray_date.desc(), SprayEvent.id.desc())
        ).all()
        if cycle_ids
        else []
    )
    latest_spray: dict[int, SprayEvent] = {}
    for spray in sprays:
        latest_spray.setdefault(spray.crop_cycle_id, spray)

    latest_check: dict[int, CheckRun] = {}
    checks = (
        db.scalars(
            select(CheckRun)
            .where(CheckRun.lot_id.in_({lot.id for _report, lot, _cycle, _plot in rows}))
            .order_by(CheckRun.id.desc())
        ).all()
        if rows
        else []
    )
    for check in checks:
        latest_check.setdefault(check.lot_id, check)

    sampled_dates_by_cycle: dict[int, list[date]] = {}
    for report, _lot, cycle, _plot in rows:
        if report.sampled_at is not None:
            sampled_dates_by_cycle.setdefault(cycle.id, []).append(
                report.sampled_at.date()
            )

    issues: list[dict[str, Any]] = []

    def add_issue(
        code: str,
        severity: str,
        message: str,
        lot: HarvestLot,
        report: ResidueTestReport | None = None,
    ) -> None:
        issues.append(
            {
                "code": code,
                "severity": severity,
                "lot_no": lot.lot_no,
                "report_no": report.report_no if report else None,
                "message": message,
            }
        )

    report_items: list[dict[str, Any]] = []
    for report, lot, cycle, plot in rows:
        report_date = (
            report.reported_at.date()
            if report.reported_at
            else report.sampled_at.date()
            if report.sampled_at
            else None
        )
        failed_items = [item for item in report.items if item.passed != 1]
        latest_spray_event = latest_spray.get(cycle.id)
        if report.status == "pending_review":
            add_issue(
                "REPORT_PENDING_REVIEW",
                "blocker",
                "报告尚未完成 QC 复核，不能作为当前放行依据",
                lot,
                report,
            )
        if report.status == "rejected":
            add_issue(
                "REPORT_REJECTED",
                "blocker",
                "报告已被 QC 退回，必须补正或重新检测",
                lot,
                report,
            )
        if failed_items:
            add_issue(
                "REPORT_HAS_FAILED_ITEM",
                "blocker",
                f"存在 {len(failed_items)} 个不合格检测项目",
                lot,
                report,
            )
        if not report.attachment_path:
            add_issue(
                "REPORT_ATTACHMENT_MISSING",
                "warning",
                "报告缺少原始附件，无法完成证据核验",
                lot,
                report,
            )
        if report_date is None:
            add_issue(
                "REPORT_DATE_MISSING",
                "warning",
                "报告缺少抽样时间和检测时间",
                lot,
                report,
            )
        elif report_date > lot.planned_harvest_date:
            add_issue(
                "REPORT_AFTER_PLANNED_HARVEST",
                "blocker",
                (
                    f"检测日期 {report_date.isoformat()} 晚于计划采收日 "
                    f"{lot.planned_harvest_date.isoformat()}，不能作为采前依据"
                ),
                lot,
                report,
            )
        sampled_date = report.sampled_at.date() if report.sampled_at else None
        if (
            sampled_date
            and latest_spray_event is not None
            and latest_spray_event.spray_date
            and sampled_date < latest_spray_event.spray_date
        ):
            has_later_sample = any(
                value >= latest_spray_event.spray_date
                for value in sampled_dates_by_cycle.get(cycle.id, [])
                if value != sampled_date
            )
            add_issue(
                (
                    "HISTORICAL_REPORT_PREDATES_SPRAY"
                    if has_later_sample
                    else "SAMPLE_BEFORE_LATEST_SPRAY"
                ),
                "warning" if has_later_sample else "blocker",
                (
                    f"抽样日期 {sampled_date.isoformat()} 早于最近施药日 "
                    f"{latest_spray_event.spray_date.isoformat()}；"
                    + (
                        "该报告仅作为历史快检，不应单独作为本次依据"
                        if has_later_sample
                        else "样本未覆盖最近用药"
                    )
                ),
                lot,
                report,
            )

        tested_names = [item.item for item in report.items]
        report_items.append(
            {
                "report_id": report.id,
                "report_no": report.report_no,
                "sample_no": report.sample_no,
                "lot_no": lot.lot_no,
                "lot_status": lot.status,
                "crop_name": cycle.crop_name,
                "plot_code": plot.plot_code,
                "planned_harvest_date": lot.planned_harvest_date.isoformat(),
                "source_type": report.source_type,
                "status": report.status,
                "sampled_at": report.sampled_at.isoformat() if report.sampled_at else None,
                "reported_at": report.reported_at.isoformat() if report.reported_at else None,
                "reviewed_by": report.reviewed_by,
                "review_note": report.review_note,
                "attachment_name": report.attachment_name,
                "item_count": len(report.items),
                "failed_item_count": len(failed_items),
                "tested_items": tested_names,
                "latest_spray_date": (
                    latest_spray_event.spray_date.isoformat()
                    if latest_spray_event and latest_spray_event.spray_date
                    else None
                ),
            }
        )

    reports_by_lot: dict[str, list[dict[str, Any]]] = {}
    for item in report_items:
        reports_by_lot.setdefault(str(item["lot_no"]), []).append(item)
    batch_summaries: list[dict[str, Any]] = []
    for current_lot_no, items in reports_by_lot.items():
        lot = next(lot for _report, lot, _cycle, _plot in rows if lot.lot_no == current_lot_no)
        approved = [item for item in items if item["status"] == "approved"]
        pending = [item for item in items if item["status"] == "pending_review"]
        rejected = [item for item in items if item["status"] == "rejected"]
        if not approved:
            add_issue(
                "NO_APPROVED_REPORT",
                "blocker",
                "该批次还没有经 QC 复核有效的检测报告",
                lot,
            )
        if len(items) > 1 and len({item["sample_no"] for item in items}) < len(items):
            add_issue(
                "SAMPLE_NO_REUSED",
                "warning",
                "同一批次存在重复样品编号，需要核对是否重复上传",
                lot,
            )
        latest_spray_event = next(
            (
                latest_spray.get(cycle.id)
                for _report, current_lot, cycle, _plot in rows
                if current_lot.lot_no == current_lot_no
            ),
            None,
        )
        expected_substances: list[str] = []
        if latest_spray_event is not None:
            for spray_item in latest_spray_event.items:
                registration = spray_item.registration
                if registration is not None:
                    expected_substances.append(registration.pesticide_name)
        tested_names_all = [
            name for item in items for name in item["tested_items"]
        ]
        tested_text = " ".join(tested_names_all)
        uncovered = [
            name
            for name in expected_substances
            if name
            and not any(
                name in tested_text or tested in name
                for tested in tested_names_all
            )
        ]
        if uncovered:
            add_issue(
                "LATEST_SPRAY_NOT_COVERED",
                "warning",
                "最近用药与报告检测项目未明显对应：" + "、".join(uncovered),
                lot,
            )
        check = latest_check.get(lot.id)
        latest_report_created = max(
            (
                report.created_at
                for report, current_lot, _cycle, _plot in rows
                if current_lot.lot_no == current_lot_no
            ),
            default=None,
        )
        if (
            check is not None
            and latest_report_created is not None
            and latest_report_created > check.created_at
        ):
            add_issue(
                "CHECK_STALE_AFTER_REPORT_INGEST",
                "warning",
                "最新检测报告入库晚于最近一次核查，报告复核完成后必须重新核查",
                lot,
            )
        batch_summaries.append(
            {
                "lot_no": lot.lot_no,
                "crop_name": next(
                    cycle.crop_name
                    for _report, current_lot, cycle, _plot in rows
                    if current_lot.lot_no == current_lot_no
                ),
                "report_count": len(items),
                "approved_count": len(approved),
                "pending_count": len(pending),
                "rejected_count": len(rejected),
                "multi_report": len(items) > 1,
                "latest_report_no": items[0]["report_no"],
                "latest_report_status": items[0]["status"],
                "uncovered_recent_sprays": uncovered,
                "latest_check": (
                    {
                        "gate_status": check.gate_status,
                        "issues": [item.get("code") for item in (check.issues_json or [])],
                    }
                    if check
                    else None
                ),
            }
        )

    issues.sort(key=lambda item: (item["severity"] != "blocker", item["lot_no"]))
    blocker_count = sum(item["severity"] == "blocker" for item in issues)
    warning_count = sum(item["severity"] == "warning" for item in issues)
    checklist = [
        f"{item['lot_no']} · {item['code']}：{item['message']}"
        for item in issues
    ]
    return {
        "summary": (
            f"核验 {len(report_items)} 份报告、{len(batch_summaries)} 个批次；"
            f"阻断问题 {blocker_count} 项，提示问题 {warning_count} 项"
        ),
        "data": {
            "mode": "report_verification",
            "scope": {
                "lot_no": lot_no or None,
                "report_no": report_no or None,
                "month": args.get("month"),
                "status": args.get("status"),
            },
            "report_count": len(report_items),
            "batch_count": len(batch_summaries),
            "blocker_count": blocker_count,
            "warning_count": warning_count,
            "reports": report_items,
            "batches": batch_summaries,
            "issues": issues,
            "checklist": checklist,
        },
        "evidence": [
            *[f"report:{item['report_no']}" for item in report_items],
            *[f"lot:{item['lot_no']}" for item in batch_summaries],
        ],
        "warnings": checklist[:10],
    }


def build_traceability_dossier(
    db: Session,
    user: User,
    args: dict[str, Any],
) -> dict[str, Any]:
    lot_no = str(args.get("lot_no") or "").strip()
    cert_no = str(args.get("cert_no") or "").strip()
    customer_name = str(args.get("customer_name") or "").strip()
    if not lot_no and not cert_no:
        raise AppError(
            "TOOL_BAD_PARAMS",
            "必须提供批次号或合格证号",
            422,
        )

    certificate: Certificate | None = None
    if cert_no:
        certificate = db.scalar(
            select(Certificate).where(Certificate.cert_no == cert_no)
        )
        if certificate is None:
            raise AppError("CERTIFICATE_NOT_FOUND", "合格证不存在", 404)
        lot = db.get(HarvestLot, certificate.lot_id)
        if lot is None:
            raise AppError("LOT_NOT_FOUND", "合格证关联批次不存在", 404)
    else:
        lot, _cycle, _plot = _scoped_lot(db, user, lot_no)
    cycle, plot, site = _scoped_cycle(db, user, lot.crop_cycle_id)

    certificates = db.scalars(
        select(Certificate)
        .where(Certificate.lot_id == lot.id)
        .order_by(Certificate.id.desc())
    ).all()
    if certificate is None:
        certificate = next(
            (item for item in certificates if item.status == "issued"),
            certificates[0] if certificates else None,
        )

    sprays = db.scalars(
        select(SprayEvent)
        .where(SprayEvent.crop_cycle_id == cycle.id)
        .options(
            selectinload(SprayEvent.items).selectinload(SprayItem.registration)
        )
        .order_by(SprayEvent.spray_date.desc(), SprayEvent.id.desc())
    ).all()
    reports = db.scalars(
        select(ResidueTestReport)
        .where(ResidueTestReport.lot_id == lot.id)
        .options(selectinload(ResidueTestReport.items))
        .order_by(ResidueTestReport.reported_at.desc(), ResidueTestReport.id.desc())
    ).all()
    checks = db.scalars(
        select(CheckRun)
        .where(CheckRun.lot_id == lot.id)
        .order_by(CheckRun.id.desc())
    ).all()
    tasks = db.scalars(
        select(CorrectiveTask)
        .where(CorrectiveTask.lot_id == lot.id)
        .order_by(CorrectiveTask.id.desc())
    ).all()
    shipments = db.scalars(
        select(ShipmentRecord)
        .where(ShipmentRecord.lot_id == lot.id)
        .order_by(ShipmentRecord.shipped_at.desc(), ShipmentRecord.id.desc())
    ).all()
    status_logs = db.scalars(
        select(LotStatusLog)
        .where(LotStatusLog.lot_id == lot.id)
        .order_by(LotStatusLog.id.desc())
    ).all()

    approved_reports = [report for report in reports if report.status == "approved"]
    pending_reports = [report for report in reports if report.status == "pending_review"]
    rejected_reports = [report for report in reports if report.status == "rejected"]
    latest_check = checks[0] if checks else None
    active_shipments = [record for record in shipments if record.status == "shipped"]
    shipped_total = sum((record.quantity for record in active_shipments), Decimal("0"))
    open_tasks = [
        task for task in tasks if task.status in {"open", "in_progress", "submitted"}
    ]

    spray_items = [
        {
            "date": event.spray_date.isoformat() if event.spray_date else None,
            "registration_no": item.reg_no_confirmed,
            "pesticide": (
                item.registration.pesticide_name
                if item.registration is not None
                else None
            ),
            "dose": str(item.dose) if item.dose is not None else None,
            "dose_unit": item.dose_unit,
        }
        for event in sprays
        for item in event.items
    ]
    approved_test_reports = [
        {
            "report_no": report.report_no,
            "lab_name": report.lab_name,
            "sample_no": report.sample_no,
            "sampled_at": report.sampled_at.isoformat() if report.sampled_at else None,
            "reported_at": report.reported_at.isoformat() if report.reported_at else None,
            "reviewed_by": report.reviewed_by,
            "items": [
                {
                    "item": item.item,
                    "result": str(item.result) if item.result is not None else None,
                    "limit_value": (
                        str(item.limit_value)
                        if item.limit_value is not None
                        else None
                    ),
                    "unit": item.unit,
                    "below_detection": bool(item.below_detection),
                    "passed": item.passed == 1,
                    "method": item.method,
                }
                for item in report.items
            ],
        }
        for report in approved_reports
    ]
    shipment_rows = [
        {
            "shipment_no": record.shipment_no,
            "shipped_at": record.shipped_at.isoformat(),
            "quantity": str(record.quantity),
            "quantity_unit": record.quantity_unit,
            "consignee_name": record.consignee_name,
            "consignee_type": record.consignee_type,
            "destination": record.destination,
            "transport_no": record.transport_no,
        }
        for record in active_shipments
    ]

    gaps: list[dict[str, str]] = []
    if certificate is None:
        gaps.append(
            {"code": "CERTIFICATE_MISSING", "message": "该批次尚未生成合格证"}
        )
    elif certificate.status != "issued":
        gaps.append(
            {
                "code": "CERTIFICATE_NOT_ISSUED",
                "message": f"合格证状态为 {certificate.status}，不能作为客户凭证",
            }
        )
    if not approved_reports:
        gaps.append(
            {"code": "APPROVED_TEST_MISSING", "message": "没有经 QC 复核有效的检测报告"}
        )
    if pending_reports:
        gaps.append(
            {
                "code": "TEST_REPORT_PENDING",
                "message": f"仍有 {len(pending_reports)} 份检测报告待 QC 复核",
            }
        )
    if rejected_reports:
        gaps.append(
            {
                "code": "TEST_REPORT_REJECTED",
                "message": f"有 {len(rejected_reports)} 份检测报告被退回",
            }
        )
    if latest_check is None:
        gaps.append(
            {"code": "CHECK_MISSING", "message": "该批次尚无自动核查记录"}
        )
    elif latest_check.gate_status != "allowed":
        gaps.append(
            {
                "code": "CHECK_NOT_ALLOWED",
                "message": f"最近一次核查结论为 {latest_check.gate_status}",
            }
        )
    if lot.status == "suspended":
        gaps.append(
            {"code": "LOT_SUSPENDED", "message": "批次当前处于暂停状态"}
        )
    if not active_shipments:
        gaps.append(
            {
                "code": "SHIPMENT_NOT_RECORDED",
                "message": "尚未登记出库去向，无法提供客户分发明细",
            }
        )

    customer_ready = (
        certificate is not None
        and certificate.status == "issued"
        and bool(approved_reports)
        and latest_check is not None
        and latest_check.gate_status == "allowed"
        and lot.status not in {"suspended", "cancelled"}
    )
    customer_dossier = {
        "customer_name": customer_name or None,
        "batch_no": lot.lot_no,
        "product": {
            "crop_name": cycle.crop_name,
            "variety": cycle.variety,
            "quantity": str(lot.quantity) if lot.quantity is not None else None,
            "quantity_unit": lot.quantity_unit,
            "harvest_date": (
                lot.actual_harvest_date.isoformat()
                if lot.actual_harvest_date
                else lot.planned_harvest_date.isoformat()
            ),
        },
        "origin": {
            "base_name": site.base_name if site else None,
            "base_code": site.base_code if site else None,
            "address": site.address if site else None,
            "plot_code": plot.plot_code,
            "plot_name": plot.name,
        },
        "certificate": (
            {
                "cert_no": certificate.cert_no,
                "status": certificate.status,
                "verify_code": certificate.verify_code,
                "issuer": certificate.issuer,
                "issued_at": (
                    certificate.issued_at.isoformat()
                    if certificate.issued_at
                    else None
                ),
                "snapshot": certificate.snapshot_json or {},
            }
            if certificate
            else None
        ),
        "spray_summary": spray_items,
        "effective_test_reports": approved_test_reports,
        "release_check": (
            {
                "gate_status": latest_check.gate_status,
                "checked_at": latest_check.created_at.isoformat(),
                "rule_version": latest_check.rule_version,
            }
            if latest_check
            else None
        ),
        "shipments": shipment_rows,
        "shipped_quantity": str(shipped_total),
    }
    internal_findings = {
        "lot_status": lot.status,
        "open_task_count": len(open_tasks),
        "open_tasks": [
            {
                "task_id": task.id,
                "issue_code": task.issue_code,
                "status": task.status,
                "assignee": task.assignee_name,
            }
            for task in open_tasks
        ],
        "certificate_count": len(certificates),
        "report_count": len(reports),
        "approved_report_count": len(approved_reports),
        "pending_report_count": len(pending_reports),
        "rejected_report_count": len(rejected_reports),
        "status_history": [
            {
                "from_status": log.from_status,
                "to_status": log.to_status,
                "reason": log.reason,
                "operator": log.operator,
                "created_at": log.created_at.isoformat(),
            }
            for log in status_logs
        ],
        "evidence_gaps": gaps,
    }
    return {
        "summary": (
            f"批次 {lot.lot_no} 已汇总 {len(approved_reports)} 份有效报告、"
            f"{len(shipment_rows)} 笔出库；证据缺口 {len(gaps)} 项"
        ),
        "data": {
            "mode": "traceability_dossier",
            "customer_ready": customer_ready,
            "customer_dossier": customer_dossier,
            "internal_findings": internal_findings,
        },
        "evidence": [
            f"lot:{lot.lot_no}",
            *[f"certificate:{item.cert_no}" for item in certificates],
            *[f"report:{report.report_no}" for report in approved_reports],
            *[f"shipment:{record.shipment_no}" for record in active_shipments],
        ],
        "warnings": [gap["message"] for gap in gaps],
    }


def list_corrective_tasks(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    limit = int(args.get("limit") or 10)
    stmt = (
        select(CorrectiveTask, HarvestLot, CropCycle, Plot)
        .join(HarvestLot, HarvestLot.id == CorrectiveTask.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
    if lot_no := args.get("lot_no"):
        stmt = stmt.where(HarvestLot.lot_no == str(lot_no))
    if status := args.get("status"):
        stmt = stmt.where(CorrectiveTask.status == str(status))
    rows = db.execute(stmt.order_by(CorrectiveTask.id.desc()).limit(limit)).all()
    items = [
        {
            "task_id": task.id,
            "lot_no": lot.lot_no,
            "crop": cycle.crop_name,
            "issue_code": task.issue_code,
            "disposition_type": task.disposition_type,
            "description": task.description,
            "status": task.status,
            "due_date": task.due_date.isoformat() if task.due_date else None,
        }
        for task, lot, cycle, _plot in rows
    ]
    return {
        "summary": f"共 {len(items)} 条处置任务",
        "data": {"count": len(items), "items": items},
        "evidence": [f"task:{i['task_id']}" for i in items],
    }


def _check_digest(check: CheckRun | None) -> dict[str, Any] | None:
    if check is None:
        return None
    return {
        "check_id": check.id,
        "gate_status": check.gate_status,
        "issues": [i.get("code") for i in (check.issues_json or [])],
        "checked_at": check.created_at.strftime("%Y-%m-%d %H:%M") if check.created_at else None,
    }


def _guard_rerun(lot: HarvestLot) -> None:
    """已放行的批次不能重新核查：核查结论是放行凭证的依据，
    改写它会让凭证与核查对不上，得先走撤回放行/人工复核。"""
    if lot.status in {"released", "closed", "cancelled"}:
        raise AppError(
            "RERUN_NOT_ALLOWED",
            f"批次当前状态为 {lot.status}，重新核查会改写放行依据；"
            "如需复检请先走撤回放行或人工复核流程",
            409,
        )


def preview_rerun_lot_check(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    """重新核查会新增核查记录、可能改批次状态、还会自动生成处置任务与预警，
    所以按写操作处理：先给用户看会动什么，确认后才真正执行。"""
    lot, cycle, plot = _scoped_lot(db, user, str(args.get("lot_no") or ""))
    _guard_rerun(lot)
    latest = db.get(CheckRun, lot.latest_check_run_id) if lot.latest_check_run_id else None
    open_tasks = len(
        db.scalars(
            select(CorrectiveTask).where(
                CorrectiveTask.lot_id == lot.id,
                CorrectiveTask.status.in_(["open", "in_progress", "submitted"]),
            )
        ).all()
    )
    warnings: list[str] = []
    if open_tasks:
        warnings.append(f"该批次还有 {open_tasks} 条未闭环处置任务，重新核查不会自动关闭它们")
    return {
        "action_type": "rerun_lot_check",
        "target_type": "harvest_lot",
        "target_id": str(lot.id),
        "preview": {
            "批次": lot.lot_no,
            "地块": plot.plot_code,
            "作物": cycle.crop_name,
            "当前状态": lot.status,
            "最近核查": _check_digest(latest) or "尚无核查记录",
            "将执行": "重新计算门禁结论；输入未变化时复用既有核查记录，不新增",
            "副作用": (
                "结论为 blocked/undecidable 时可能自动生成处置任务与预警；"
                "planned/suspended 批次会被置为 pending_release"
            ),
            "未闭环处置任务": open_tasks,
        },
        "warnings": warnings,
        "undo": {
            "kind": "revert_lot_check",
            "lot_id": lot.id,
            "prev_status": lot.status,
            "prev_check_id": lot.latest_check_run_id,
        },
    }


def rerun_lot_check(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    lot, _cycle, _plot = _scoped_lot(db, user, str(args.get("lot_no") or ""))
    _guard_rerun(lot)
    prev_status = lot.status
    prev_check_id = lot.latest_check_run_id
    result, created = run_check_with_meta(db, lot, user)
    check_id = int(result.id)
    data = result.model_dump(mode="json") if hasattr(result, "model_dump") else dict(result)
    if created:
        summary = f"批次 {lot.lot_no} 重新核查完成：{result.gate_status}（新增核查 #{check_id}）"
    else:
        summary = (
            f"批次 {lot.lot_no} 重新核查完成：{result.gate_status}"
            f"（输入未变化，复用既有核查 #{check_id}，未新增记录）"
        )
    return {
        "summary": summary,
        "data": data,
        "evidence": [f"lot:{lot.lot_no}", f"check:{check_id}"],
        # 撤销需要回滚到核查前的状态。created 决定撤销时能不能删这条核查：
        # 复用的核查是历史审计凭证，只恢复批次状态与引用，绝不删除。
        "undo": {
            "kind": "revert_lot_check",
            "lot_id": lot.id,
            "check_id": check_id,
            "created": created,
            "prev_status": prev_status,
            "prev_check_id": prev_check_id,
        },
    }


def export_ledger(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    kind = str(args.get("kind") or "lots")
    content, filename = operations_service.export_csv(db, user, kind)
    EXPORT_DIR.mkdir(exist_ok=True)
    stamp = date.today().strftime("%Y%m%d")
    path = EXPORT_DIR / f"{stamp}-{filename}"
    path.write_bytes(content)
    artifact_service.register(db, path, user, kind=f"ledger_{kind}")
    rows = max(sum(1 for _ in io.StringIO(content.decode("utf-8-sig"))) - 1, 0)
    return {
        "summary": f"已导出 {filename}，共 {rows} 行",
        "data": {
            "kind": kind,
            "filename": path.name,
            "rows": rows,
            "size": len(content),
            "download_path": f"/api/v1/agent-platform/downloads/{path.name}",
        },
        "evidence": [f"export:{path.name}"],
    }


# ---------------------------------------------------------------- 写工具
def preview_create_spray_event(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    cycle, plot, site = _scoped_cycle(db, user, int(args["cycle_id"]))
    items = args.get("items") or []
    if not items:
        raise AppError("TOOL_BAD_PARAMS", "items 不能为空，至少一种药剂", 422)
    details = []
    warnings: list[str] = []
    for item in items:
        reg_no = str(item.get("reg_no") or "").strip()
        if not reg_no:
            raise AppError("TOOL_BAD_PARAMS", "药剂条目缺少 reg_no（登记证号）", 422)
        reg = db.scalar(
            select(PesticideRegistration)
            .where(PesticideRegistration.registration_no == reg_no)
            .order_by(PesticideRegistration.effective_from.desc())
        )
        if reg is None:
            warnings.append(f"登记证号 {reg_no} 在库中不存在，该条目将标记为待确认")
            details.append({"reg_no": reg_no, "pesticide": None, "approved": None})
            continue
        approved = cycle.crop_code in (reg.approved_crops or [])
        if not approved:
            warnings.append(
                f"{reg.pesticide_name}（{reg_no}）未登记用于{cycle.crop_name}，写入后核查会被判为超范围用药"
            )
        actual_dose = (
            Decimal(str(item["dose"])) if item.get("dose") is not None else None
        )
        dose_unit = str(item.get("dose_unit") or "")
        if dose_exceeds(actual_dose, reg.max_dose_per_mu):
            warnings.append(
                f"{reg.pesticide_name}（{reg_no}）剂量 {actual_dose} {dose_unit} "
                f"超过登记上限 {reg.max_dose_per_mu} {reg.dose_unit or ''}"
            )
        elif dose_unit and reg.dose_unit and dose_unit != reg.dose_unit:
            warnings.append(
                f"{reg.pesticide_name}（{reg_no}）剂量单位 {dose_unit} "
                f"与登记单位 {reg.dose_unit} 不一致，请人工核对"
            )
        prior_items = db.scalars(
            select(SprayItem)
            .join(SprayEvent, SprayEvent.id == SprayItem.spray_event_id)
            .where(
                SprayEvent.crop_cycle_id == cycle.id,
                SprayEvent.spray_date <= date.fromisoformat(str(args["spray_date"])),
                SprayItem.reg_no_confirmed == reg_no,
            )
        ).all()
        current_times = len(prior_items) + 1
        if (
            reg.max_times_per_season is not None
            and current_times > reg.max_times_per_season
        ):
            warnings.append(
                f"{reg.pesticide_name}（{reg_no}）本季第 {current_times} 次使用，"
                f"超过登记上限 {reg.max_times_per_season} 次"
            )
        details.append(
            {
                "reg_no": reg_no,
                "pesticide": reg.pesticide_name,
                "approved": approved,
                "phi_days": (reg.phi_days_by_crop or {}).get(cycle.crop_code),
                "dose": str(actual_dose) if actual_dose is not None else None,
                "dose_unit": dose_unit or None,
                "max_dose_per_mu": (
                    str(reg.max_dose_per_mu)
                    if reg.max_dose_per_mu is not None
                    else None
                ),
                "max_times_per_season": reg.max_times_per_season,
                "times_including_current": current_times,
            }
        )
    affected = db.scalars(
        select(HarvestLot).where(
            HarvestLot.crop_cycle_id == cycle.id,
            HarvestLot.status.notin_(["cancelled", "closed"]),
        )
    ).all()
    return {
        "action_type": "create_spray_event",
        "target_type": "crop_cycle",
        "target_id": str(cycle.id),
        "preview": {
            "地块": f"{site.base_code} / {plot.plot_code}",
            "作物": f"{cycle.crop_name}（{cycle.crop_code}）",
            "施药日期": args["spray_date"],
            "原始描述": args["raw_text"],
            "药剂": details,
            "影响批次": [lot.lot_no for lot in affected],
            "说明": f"写入后 {len(affected)} 个批次的核查结论将失效，需重新核查",
        },
        "warnings": warnings,
        "undo": {"kind": "delete_spray_event"},
    }


def create_spray_event(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    cycle, plot, _site = _scoped_cycle(db, user, int(args["cycle_id"]))
    spray_date = date.fromisoformat(str(args["spray_date"]))
    event = SprayEvent(
        crop_cycle_id=cycle.id,
        spray_date=spray_date,
        raw_text=str(args["raw_text"]),
        operator=str(args.get("operator") or user.username),
        status="confirmed",
        confirmed_by=user.username,
    )
    warnings: list[str] = []
    for item in args.get("items") or []:
        reg_no = str(item.get("reg_no") or "").strip()
        reg = db.scalar(
            select(PesticideRegistration)
            .where(
                PesticideRegistration.registration_no == reg_no,
                PesticideRegistration.effective_from <= spray_date,
                PesticideRegistration.effective_to.is_(None)
                | (PesticideRegistration.effective_to >= spray_date),
            )
            .order_by(PesticideRegistration.effective_from.desc())
        )
        if reg is None:
            warnings.append(f"登记证 {reg_no} 在该日期不生效，条目标记为待确认")
        elif cycle.crop_code not in (reg.approved_crops or []):
            warnings.append(f"{reg.pesticide_name} 未登记用于{cycle.crop_name}")
        event.items.append(
            SprayItem(
                reg_no_confirmed=reg_no,
                reg_snapshot_id=reg.id if reg else None,
                dose=Decimal(str(item["dose"])) if item.get("dose") is not None else None,
                dose_unit=item.get("dose_unit"),
                status="confirmed" if reg else "pending",
                confirmed_by=user.username if reg else None,
            )
        )
    if not event.items:
        event.status = "incomplete"
    db.add(event)
    db.flush()

    # 用药证据变更：已放行批次转暂停，核查结论作废，并生成预警
    affected = db.scalars(
        select(HarvestLot).where(
            HarvestLot.crop_cycle_id == cycle.id,
            HarvestLot.status.notin_(["cancelled", "closed"]),
        )
    ).all()
    for lot in affected:
        if lot.status == "released":
            db.add(
                LotStatusLog(
                    lot_id=lot.id,
                    from_status="released",
                    to_status="suspended",
                    reason="新增用药记录，自动暂停原放行",
                    operator=user.username,
                )
            )
            lot.status = "suspended"
        lot.latest_check_run_id = None
    write_audit(
        db,
        user,
        action="agent_create_spray",
        entity_type="spray_event",
        entity_id=event.id,
        detail={"cycle_id": cycle.id, "raw_text": args["raw_text"], "items": args["items"]},
    )
    db.commit()
    db.refresh(event)
    return {
        "summary": f"已写入施药记录 #{event.id}（{cycle.crop_name} {spray_date}）",
        "data": {
            "event_id": event.id,
            "cycle_id": cycle.id,
            "plot_code": plot.plot_code,
            "spray_date": spray_date.isoformat(),
            "status": event.status,
            "items": len(event.items),
            "affected_lots": [lot.lot_no for lot in affected],
        },
        "evidence": [f"spray:{event.id}"],
        "warnings": warnings,
        "undo": {"kind": "delete_spray_event", "event_id": event.id},
    }


def preview_record_residue_tests(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    tests = args.get("tests") or []
    if not tests:
        raise AppError("TOOL_BAD_PARAMS", "tests 不能为空", 422)
    rows = []
    warnings: list[str] = []
    for t in tests:
        lot_no = str(t.get("lot_no") or "").strip()
        lot, cycle, _plot = _scoped_lot(db, user, lot_no)
        result = Decimal(str(t["result"]))
        limit = Decimal(str(t["limit_value"]))
        passed = result <= limit if t.get("passed") is None else bool(t["passed"])
        if t.get("passed") is not None and bool(t["passed"]) != (result <= limit):
            warnings.append(f"{lot_no} 的 passed 与 结果/限量 不一致，将按你给定的 passed 写入")
        if not passed:
            warnings.append(f"{lot_no} 超标（{result} > {limit}），该批次会被阻断")
        rows.append(
            {
                "lot_no": lot_no,
                "crop": cycle.crop_name,
                "tested_at": t.get("tested_at"),
                "result": float(result),
                "limit_value": float(limit),
                "unit": t.get("unit") or "mg/kg",
                "passed": passed,
                "report_no": t.get("report_no"),
            }
        )
    return {
        "action_type": "record_residue_tests",
        "target_type": "harvest_lot",
        "target_id": ",".join(r["lot_no"] for r in rows)[:60],
        "preview": {"将写入": len(rows), "明细": rows},
        "warnings": warnings,
        "undo": {"kind": "delete_residue_tests"},
    }


def record_residue_tests(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    created: list[int] = []
    for t in args.get("tests") or []:
        lot, _cycle, _plot = _scoped_lot(db, user, str(t.get("lot_no")))
        result = Decimal(str(t["result"]))
        limit = Decimal(str(t["limit_value"]))
        passed = result <= limit if t.get("passed") is None else bool(t["passed"])
        test = ResidueTest(
            lot_id=lot.id,
            tested_at=date.fromisoformat(str(t["tested_at"])) if t.get("tested_at") else date.today(),
            item=t.get("item") or "农药残留",
            result=result,
            limit_value=limit,
            unit=t.get("unit") or "mg/kg",
            passed=1 if passed else 0,
            source=t.get("source") or "自检",
            report_no=t.get("report_no"),
        )
        db.add(test)
        db.flush()
        created.append(test.id)
        if not passed and lot.status == "released":
            db.add(
                LotStatusLog(
                    lot_id=lot.id,
                    from_status="released",
                    to_status="suspended",
                    reason="新增不合格检测结果，自动暂停放行",
                    operator=user.username,
                )
            )
            lot.status = "suspended"
        if not passed:
            lot.latest_check_run_id = None
    write_audit(
        db,
        user,
        action="agent_record_tests",
        entity_type="residue_test",
        entity_id=",".join(map(str, created))[:80],
        detail={"count": len(created)},
    )
    db.commit()
    return {
        "summary": f"已写入 {len(created)} 条检测记录",
        "data": {"created": len(created), "test_ids": created},
        "evidence": [f"test:{i}" for i in created],
        "undo": {"kind": "delete_residue_tests", "test_ids": created},
    }


def preview_create_corrective_task(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    lot, cycle, plot = _scoped_lot(db, user, str(args["lot_no"]))
    open_tasks = db.scalars(
        select(CorrectiveTask).where(
            CorrectiveTask.lot_id == lot.id, CorrectiveTask.status != "closed"
        )
    ).all()
    return {
        "action_type": "create_corrective_task",
        "target_type": "harvest_lot",
        "target_id": lot.lot_no,
        "preview": {
            "批次": lot.lot_no,
            "作物": cycle.crop_name,
            "地块": plot.plot_code,
            "问题码": args["issue_code"],
            "处置方式": args["disposition_type"],
            "说明": args["description"],
            "期限": args.get("due_date") or "未指定",
            "该批次已有未闭环任务": len(open_tasks),
        },
        "warnings": [f"该批次已有 {len(open_tasks)} 条未闭环任务，注意重复派单"] if open_tasks else [],
        "undo": {"kind": "close_and_delete_task"},
    }


def create_corrective_task(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    lot, _cycle, _plot = _scoped_lot(db, user, str(args["lot_no"]))
    check_id = lot.latest_check_run_id
    if not check_id:
        raise AppError(
            "CHECK_RUN_REQUIRED",
            "该批次还没有核查记录，请先执行重新核查再派单",
            409,
        )
    task = CorrectiveTask(
        lot_id=lot.id,
        check_run_id=check_id,
        issue_code=str(args["issue_code"]),
        disposition_type=str(args["disposition_type"]),
        description=str(args["description"]),
        due_date=date.fromisoformat(str(args["due_date"])) if args.get("due_date") else None,
        status="open",
    )
    db.add(task)
    db.flush()
    write_audit(
        db,
        user,
        action="agent_create_task",
        entity_type="corrective_task",
        entity_id=task.id,
        detail={"lot_no": lot.lot_no, "issue_code": args["issue_code"]},
    )
    db.commit()
    db.refresh(task)
    return {
        "summary": f"已为批次 {lot.lot_no} 创建处置任务 #{task.id}",
        "data": {
            "task_id": task.id,
            "lot_no": lot.lot_no,
            "issue_code": task.issue_code,
            "disposition_type": task.disposition_type,
            "status": task.status,
        },
        "evidence": [f"task:{task.id}", f"lot:{lot.lot_no}"],
        "undo": {"kind": "delete_corrective_task", "task_id": task.id},
    }


def preview_close_corrective_task(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    task = db.get(CorrectiveTask, int(args["task_id"]))
    if task is None:
        raise AppError("TASK_NOT_FOUND", f"处置任务 {args['task_id']} 不存在", 404)
    lot = db.get(HarvestLot, task.lot_id)
    if lot is None:
        raise AppError("TASK_NOT_FOUND", "处置任务关联的批次不存在", 404)
    _scoped_lot(db, user, lot.lot_no)
    if task.status == "closed":
        raise AppError("TASK_STATUS_CONFLICT", "该任务已关闭，无需重复操作", 409)
    return {
        "action_type": "close_corrective_task",
        "target_type": "corrective_task",
        "target_id": str(task.id),
        "preview": {
            "任务": f"#{task.id} {task.issue_code} / {task.disposition_type}",
            "批次": lot.lot_no,
            "原状态": task.status,
            "复核说明": args["note"],
        },
        "warnings": [],
        "undo": {"kind": "reopen_corrective_task", "task_id": task.id},
    }


def close_corrective_task(db: Session, user: User, args: dict[str, Any]) -> dict[str, Any]:
    task = db.get(CorrectiveTask, int(args["task_id"]))
    if task is None:
        raise AppError("TASK_NOT_FOUND", f"处置任务 {args['task_id']} 不存在", 404)
    lot = db.get(HarvestLot, task.lot_id)
    if lot is None or (user.role != "admin" and _scoped_lot(db, user, lot.lot_no)[0] is None):
        raise AppError("TASK_NOT_FOUND", "处置任务不存在", 404)
    if task.status == "closed":
        raise AppError("TASK_STATUS_CONFLICT", "该任务已关闭", 409)
    task.status = "closed"
    task.evidence_json = {"note": args["note"], "closed_by_agent": user.username}
    task.closed_by = user.username
    task.closed_at = datetime.utcnow()
    write_audit(
        db,
        user,
        action="agent_close_task",
        entity_type="corrective_task",
        entity_id=task.id,
        detail={"note": args["note"]},
    )
    db.commit()
    return {
        "summary": f"处置任务 #{task.id} 已关闭",
        "data": {"task_id": task.id, "status": task.status, "lot_no": lot.lot_no},
        "evidence": [f"task:{task.id}"],
        "undo": {"kind": "reopen_corrective_task", "task_id": task.id},
    }


# ---------------------------------------------------------------- 撤销
def undo(action: dict[str, Any], db: Session, user: User) -> dict[str, Any]:
    kind = action.get("kind")
    if kind == "delete_forecast_lot":
        if user.role != "operator":
            raise AppError("HARVEST_UNDO_FORBIDDEN", "仅生产统计员可以撤销预测批次", 403)
        lot = db.get(HarvestLot, int(action["lot_id"]))
        if lot is None:
            raise AppError("UNDO_TARGET_MISSING", "预测批次不存在", 404)
        delete_lot(db, lot, user)
        return {"summary": f"已撤销预测批次 {lot.lot_no}", "data": {"lot_id": lot.id}}
    if kind == "delete_spray_event":
        event = db.get(SprayEvent, int(action["event_id"]))
        if event is None:
            raise AppError("UNDO_TARGET_MISSING", "原施药记录已不存在", 404)
        db.delete(event)
        write_audit(
            db, user, action="agent_undo_spray", entity_type="spray_event",
            entity_id=action["event_id"], detail={"reason": "用户撤销"},
        )
        db.commit()
        return {"summary": f"已撤销，施药记录 #{action['event_id']} 删除", "data": {}}
    if kind == "delete_residue_tests":
        ids = [int(i) for i in action.get("test_ids") or []]
        removed = 0
        for test_id in ids:
            test = db.get(ResidueTest, test_id)
            if test is not None:
                db.delete(test)
                removed += 1
        write_audit(
            db, user, action="agent_undo_tests", entity_type="residue_test",
            entity_id=",".join(map(str, ids))[:80], detail={"removed": removed},
        )
        db.commit()
        return {"summary": f"已撤销，删除 {removed} 条检测记录", "data": {"removed": removed}}
    if kind == "delete_corrective_task":
        task = db.get(CorrectiveTask, int(action["task_id"]))
        if task is None:
            raise AppError("UNDO_TARGET_MISSING", "原处置任务已不存在", 404)
        db.delete(task)
        db.commit()
        return {"summary": f"已撤销，处置任务 #{action['task_id']} 删除", "data": {}}
    if kind == "reopen_corrective_task":
        task = db.get(CorrectiveTask, int(action["task_id"]))
        if task is None:
            raise AppError("UNDO_TARGET_MISSING", "原处置任务已不存在", 404)
        task.status = "open"
        task.closed_by = None
        task.closed_at = None
        db.commit()
        return {"summary": f"已撤销，处置任务 #{task.id} 重新打开", "data": {}}
    if kind == "revert_lot_check":
        lot = db.get(HarvestLot, int(action["lot_id"]))
        if lot is None:
            raise AppError("UNDO_TARGET_MISSING", "原批次已不存在", 404)
        if lot.status in {"released", "closed", "cancelled"}:
            # 核查结论可能已被用于放行，撤掉它会破坏放行凭证链
            raise AppError(
                "UNDO_NOT_ALLOWED",
                f"批次已是 {lot.status}，撤销核查会破坏放行凭证，请走人工流程",
                409,
            )
        check_id = action.get("check_id")
        prev_check_id = action.get("prev_check_id")
        # created 是核查时记录的「本次是否真正新建」。历史记录没有这个字段，
        # 就用「核查 id 是否等于核查前的引用」推断；两条都不成立时不删，宁可少删不可误删。
        if "created" in action:
            is_new = bool(action["created"])
        else:
            is_new = bool(check_id) and str(check_id) != str(prev_check_id)
        # 只有在核查仍是批次最新引用时才允许删除，避免删掉人工已后续使用过的记录
        if is_new and str(lot.latest_check_run_id) != str(check_id):
            raise AppError(
                "UNDO_STALE_CHECK",
                "该批次之后又有新的核查，本次核查已成为历史记录，不能删除",
                409,
            )
        removed_tasks = 0
        removed_alerts = 0
        if is_new and check_id:
            for task in db.scalars(
                select(CorrectiveTask).where(CorrectiveTask.check_run_id == int(check_id))
            ).all():
                db.delete(task)
                removed_tasks += 1
            for alert in db.scalars(
                select(Alert).where(Alert.dedupe_key.like(f"check:{int(check_id)}:%"))
            ).all():
                db.delete(alert)
                removed_alerts += 1
            check = db.get(CheckRun, int(check_id))
            if check is not None:
                db.delete(check)
        # 恢复引用前先确认目标核查仍然存在：如果它已被另一次撤销删掉，
        # 直接写回 id 会留下悬空引用（latest_check_run_id 指向不存在的行）
        restored = db.get(CheckRun, int(prev_check_id)) if prev_check_id else None
        lot.latest_check_run_id = restored.id if restored is not None else None
        prev_status = action.get("prev_status")
        if prev_status and lot.status != prev_status:
            db.add(
                LotStatusLog(
                    lot_id=lot.id,
                    from_status=lot.status,
                    to_status=prev_status,
                    reason="撤销重新核查",
                    operator=user.username,
                )
            )
            lot.status = prev_status
        write_audit(
            db, user, action="agent_undo_rerun_check", entity_type="harvest_lot",
            entity_id=str(lot.id),
            detail={
                "check_id": check_id,
                "created_check": is_new,
                "removed_tasks": removed_tasks,
                "removed_alerts": removed_alerts,
                "restored_status": prev_status,
            },
        )
        db.commit()
        if is_new:
            summary = (
                f"已撤销重新核查，批次 {lot.lot_no} 状态复原为 {prev_status}，"
                f"删除本次新建的核查 #{check_id}、{removed_tasks} 条处置任务、{removed_alerts} 条预警"
            )
        else:
            summary = (
                f"已撤销重新核查，批次 {lot.lot_no} 状态复原为 {prev_status}；"
                f"本次复用的是已有核查 #{check_id}，属历史审计记录，已保留"
            )
        return {
            "summary": summary,
            "data": {
                "removed_tasks": removed_tasks,
                "removed_alerts": removed_alerts,
                "created_check": is_new,
                "status": prev_status,
            },
        }
    raise AppError("UNDO_NOT_SUPPORTED", f"不支持撤销类型 {kind}", 400)


# ---------------------------------------------------------------- 注册表
READERS = {
    "list_harvest_candidates": list_harvest_candidates,
    "get_weather_forecast": get_weather_forecast,
    "find_cycles": find_cycles,
    "list_recent_sprays": list_recent_sprays,
    "get_pesticide_registration": get_pesticide_registration,
    "review_pesticide_label": review_pesticide_label,
    "search_knowledge": search_knowledge,
    "list_harvest_lots": list_harvest_lots,
    "list_blocked_harvest_lots": list_blocked_harvest_lots,
    "get_lot_check": get_lot_check,
    "list_residue_tests": list_residue_tests,
    "verify_test_reports": verify_test_reports,
    "build_traceability_dossier": build_traceability_dossier,
    "list_corrective_tasks": list_corrective_tasks,
}

PREVIEWERS = {
    "create_harvest_lot_from_forecast": preview_create_harvest_lot_from_forecast,
    "create_spray_event": preview_create_spray_event,
    "record_residue_tests": preview_record_residue_tests,
    "create_corrective_task": preview_create_corrective_task,
    "close_corrective_task": preview_close_corrective_task,
    "rerun_lot_check": preview_rerun_lot_check,
}

EXECUTORS = {
    "create_harvest_lot_from_forecast": create_harvest_lot_from_forecast,
    "create_spray_event": create_spray_event,
    "record_residue_tests": record_residue_tests,
    "create_corrective_task": create_corrective_task,
    "close_corrective_task": close_corrective_task,
    "rerun_lot_check": rerun_lot_check,
    "export_ledger": export_ledger,
}

__all__ = ["EXECUTORS", "PREVIEWERS", "READERS", "undo"]
