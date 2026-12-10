"""MCP 服务端：把三个只读能力以 MCP 工具形式对外暴露。

与 Function Calling 的区别（答辩要讲清）：
- Function Calling 是「模型 ↔ 应用」之间的私有协议，工具定义塞在提示里，
  由应用自己执行，换个框架就得重写。
- MCP 是「应用 ↔ 工具服务」之间的标准协议，工具跑在独立进程/独立主机上，
  通过 stdio 或 HTTP 传输被任意 MCP Client 发现（list_tools）和调用（call_tool），
  工具实现与 Agent 框架解耦，一套工具可被多个 Agent 复用。

启动：
    python -m mcp_server.server            # 默认 streamable-http，127.0.0.1:8021/mcp
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.models.business import (
    CorrectiveTask,
    CropCycle,
    HarvestLot,
    PesticideRegistration,
    Plot,
    ResidueTest,
    Site,
)
from app.services import pesticide_lexicon

SOP_DIR = Path(__file__).resolve().parents[1] / "data" / "sop"

mcp = MCPServer(
    name="harvest-release-tools",
    title="基地采收放行工具服务",
    version="1.0.0",
    instructions=(
        "提供基地采收放行相关的只读工具：残留检测统计、SOP 制度文档读取、批次快照查询。"
        "所有工具均为只读，不修改业务数据。"
    ),
)


def _session():
    return SessionLocal()


def _month_range(month: str) -> tuple[date, date]:
    """把 YYYY-MM 转成 [起, 止) 日期区间。"""
    try:
        year, mon = (int(x) for x in month.split("-")[:2])
    except (ValueError, AttributeError) as exc:
        raise ValueError(f"月份格式应为 YYYY-MM，收到 {month!r}") from exc
    start = date(year, mon, 1)
    end = date(year + 1, 1, 1) if mon == 12 else date(year, mon + 1, 1)
    return start, end


@mcp.tool(
    name="query_residue_statistics",
    description=(
        "统计指定月份的农药残留检测结果：检测总数、合格数、超标清单与合格率，"
        "可按基地编码过滤。用于月度质量报告与风险分析。"
    ),
)
def query_residue_statistics(month: str, base_code: str | None = None) -> dict[str, Any]:
    start, end = _month_range(month)
    db = _session()
    try:
        stmt = (
            select(
                ResidueTest.id,
                ResidueTest.tested_at,
                ResidueTest.item,
                ResidueTest.result,
                ResidueTest.limit_value,
                ResidueTest.unit,
                ResidueTest.passed,
                ResidueTest.report_no,
                HarvestLot.lot_no,
                CropCycle.crop_name,
                Site.base_code,
                Site.base_name,
            )
            .join(HarvestLot, HarvestLot.id == ResidueTest.lot_id)
            .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
            .join(Plot, Plot.id == CropCycle.plot_id)
            .join(Site, Site.id == Plot.base_id)
            .where(ResidueTest.tested_at >= start, ResidueTest.tested_at < end)
        )
        if base_code:
            stmt = stmt.where(Site.base_code == base_code)
        rows = db.execute(stmt.order_by(ResidueTest.tested_at)).all()
    finally:
        db.close()

    total = len(rows)
    exceeded = [
        {
            "lot_no": r.lot_no,
            "crop": r.crop_name,
            "tested_at": r.tested_at.isoformat(),
            "result": float(r.result),
            "limit_value": float(r.limit_value),
            "unit": r.unit,
            "report_no": r.report_no,
            "base_code": r.base_code,
        }
        for r in rows
        if not r.passed
    ]
    passed = total - len(exceeded)
    return {
        "month": month,
        "base_code": base_code or "全部",
        "total": total,
        "passed": passed,
        "failed": len(exceeded),
        "pass_rate": round(passed / total * 100, 1) if total else None,
        "exceeded": exceeded,
        "note": "无检测记录" if total == 0 else None,
    }


@mcp.tool(
    name="read_sop_document",
    description=(
        "读取 SOP 制度文档全文。doc_id 取值：SOP-01（采收放行管理办法）、"
        "SOP-02（农药安全间隔期管理规定）、SOP-03（常用农药名称与别名对照表）。"
        "用于回答制度条款与操作依据。"
    ),
)
def read_sop_document(doc_id: str) -> dict[str, Any]:
    if not SOP_DIR.is_dir():
        return {"found": False, "message": "SOP 文档目录不存在"}
    matches = sorted(SOP_DIR.glob(f"{doc_id}*.md"))
    if not matches:
        return {
            "found": False,
            "available": [p.name for p in sorted(SOP_DIR.glob("*.md"))],
            "message": f"未找到文档 {doc_id}",
        }
    path = matches[0]
    return {
        "found": True,
        "doc_id": doc_id,
        "title": path.stem,
        "content": path.read_text(encoding="utf-8"),
    }


@mcp.tool(
    name="query_lot_snapshot",
    description=(
        "按批次号查询批次快照：当前状态、计划采收日、最近核查结论、"
        "最近一次检测结果、未关闭处置任务数量。"
    ),
)
def query_lot_snapshot(lot_no: str) -> dict[str, Any]:
    db = _session()
    try:
        lot = db.scalar(select(HarvestLot).where(HarvestLot.lot_no == lot_no))
        if lot is None:
            return {"found": False, "message": f"批次 {lot_no} 不存在"}
        cycle = db.get(CropCycle, lot.crop_cycle_id)
        plot = db.get(Plot, cycle.plot_id) if cycle else None
        site = db.get(Site, plot.base_id) if plot else None
        test = db.scalar(
            select(ResidueTest)
            .where(ResidueTest.lot_id == lot.id)
            .order_by(ResidueTest.tested_at.desc(), ResidueTest.id.desc())
        )
        open_tasks = db.scalar(
            select(func.count()).select_from(CorrectiveTask).where(
                CorrectiveTask.lot_id == lot.id,
                CorrectiveTask.status != "closed",
            )
        )
        check_status = None
        if lot.latest_check_run_id:
            from app.models.business import CheckRun

            run = db.get(CheckRun, lot.latest_check_run_id)
            check_status = run.gate_status if run else None
        return {
            "found": True,
            "lot_no": lot.lot_no,
            "status": lot.status,
            "base_code": site.base_code if site else None,
            "plot_code": plot.plot_code if plot else None,
            "crop": cycle.crop_name if cycle else None,
            "planned_harvest_date": lot.planned_harvest_date.isoformat(),
            "gate_status": check_status,
            "latest_test": (
                {
                    "tested_at": test.tested_at.isoformat(),
                    "result": float(test.result),
                    "limit_value": float(test.limit_value),
                    "unit": test.unit,
                    "passed": bool(test.passed),
                    "report_no": test.report_no,
                }
                if test
                else None
            ),
            "open_corrective_tasks": int(open_tasks or 0),
        }
    finally:
        db.close()


@mcp.tool(
    name="list_pesticide_registrations",
    description="列出农药登记证：登记证号、药剂名称、核准作物、各作物安全间隔期、最大用量。",
)
def list_pesticide_registrations(keyword: str | None = None) -> dict[str, Any]:
    db = _session()
    try:
        stmt = select(PesticideRegistration).where(PesticideRegistration.revoked_at.is_(None))
        if keyword:
            stmt = stmt.where(PesticideRegistration.pesticide_name.contains(keyword))
        rows = db.scalars(stmt.order_by(PesticideRegistration.registration_no)).all()
        correction = None
        # 口语/语音错字回退：关键字字面查不到时按拼音归一化再查一次
        if keyword and not rows:
            correction = pesticide_lexicon.correct_name(db, keyword)
            if correction and correction.changed:
                rows = db.scalars(
                    select(PesticideRegistration)
                    .where(
                        PesticideRegistration.revoked_at.is_(None),
                        PesticideRegistration.pesticide_name.contains(correction.standard),
                    )
                    .order_by(PesticideRegistration.registration_no)
                ).all()
        payload: dict[str, Any] = {
            "count": len(rows),
            "items": [
                {
                    "reg_no": r.registration_no,
                    "pesticide": r.pesticide_name,
                    "approved_crops": r.approved_crops,
                    "phi_days_by_crop": r.phi_days_by_crop,
                    "max_dose_per_mu": float(r.max_dose_per_mu) if r.max_dose_per_mu else None,
                    "dose_unit": r.dose_unit,
                }
                for r in rows
            ],
        }
        if correction and correction.changed:
            payload["correction"] = correction.as_dict()
        return payload
    finally:
        db.close()


def main() -> None:
    host = os.getenv("MCP_HOST", "127.0.0.1")
    port = int(os.getenv("MCP_PORT", "8021"))
    mcp.run(transport="streamable-http", host=host, port=port)


if __name__ == "__main__":
    main()
