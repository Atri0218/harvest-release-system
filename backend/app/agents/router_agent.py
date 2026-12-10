"""Agent 3：基地内勤助手（Router + Skill 架构）。

先判断意图，再路由到对应 Skill：
    field_entry 现场代录 → 定位茬口、标签预检并生成用药记录草稿
    blocked_lots 阻断清单 → 查询不能放行的批次并导出 CSV
    traceability 客户索证 → 生成批次证据汇总和可下载追溯材料

Skill 之间的工具集互不可见（gateway 按 skill 过滤），
所以客户索证 Skill 只能读证据，不能改业务数据。
"""

from __future__ import annotations

import json
import re
import csv
import io
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.agents.llm import LLM
from app.agents.prompt_ctx import today_hint
from app.agents.react_agent import run_react
from app.agents.runtime import finish_run, serialize_run, start_run
from app.agents.gateway import ToolGateway
from app.agents.tool_specs import SKILL_BLOCKED_LOTS, SKILL_FIELD_ENTRY, SKILL_TRACE
from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.system import User
from app.services import artifact_service
from app.services.agent_runtime_service import get_runtime_config

EXPORT_DIR = Path(__file__).resolve().parents[2] / "exports"


SKILL_PROFILES: dict[str, dict[str, Any]] = {
    SKILL_FIELD_ENTRY: {
        "title": "现场农事代录与标签合规 Skill",
        "desc": "把现场口述整理为用药草稿，并用标签审查工具核对作物、剂量、次数和间隔期",
        "knowledge": "现场农事记录、农药标签、登记证、适用作物、剂量、安全间隔期和使用次数",
        "system": """你是「现场农事代录与标签合规」专员。
可用能力：定位茬口、查近期用药、审查农药标签、检索制度、生成待确认用药记录。

工作准则：
- 先调用 find_cycles 定位唯一茬口，再调用 review_pesticide_label 做确定性标签预检。
- 日期、地块/作物、药剂和剂量缺任何一项时追问，不得编造。
- 同名药剂对应多个登记证时必须追问登记证号或标签版本。
- 信息完整后调用 create_spray_event 生成待确认预览，确认前不得声称已写入。
- 演示登记证只能用于系统联调，不得说成真实合规依据。""",
    },
    SKILL_BLOCKED_LOTS: {
        "title": "采收批次阻断清单 Skill",
        "desc": "查询当前不能放行的批次，汇总阻断原因、责任角色和未闭环任务并生成下载清单",
        "knowledge": "批次状态、核查结论、阻断问题、处置任务和计划采收日",
        "system": """你是「采收批次阻断清单」专员，只负责汇总不能放行的批次。
可用能力：调用 list_blocked_harvest_lots 获取 blocked / undecidable 批次。

工作准则：
- 阻断原因、批次、责任角色必须来自工具结果。
- 默认只导出 blocked 和 undecidable；除非用户明确要求，不把 needs_review 混入。
- 清单用于排查和催办，不能直接放行、关闭任务或修改核查结论。""",
    },
    SKILL_TRACE: {
        "title": "客户索证与追溯 Skill",
        "desc": "按批次号或合格证号汇总检测、核查、放行、证书和出库去向，生成客户追溯材料",
        "knowledge": "批次来源、用药、有效检测报告、自动核查、合格证、出库去向和公开验真码",
        "system": """你是「客户索证与追溯」专员，只使用 build_traceability_dossier 汇总证据。

工作准则：
- 客户材料只包含产品来源、批次、用药、经 QC 复核有效的报告、核查结论、合格证和出库去向。
- 不向客户材料泄露内部处置任务、工作人员账号和内部备注。
- 证据不完整时明确标记“暂不可对外”，并列出需要补齐的材料。
- 已签发合格证、有效检测报告和允许放行的核查结论缺一不可。""",
    },
}

ROUTER_SYSTEM = """你是意图路由器。判断用户这句话该交给哪个 Skill 处理。

可选 Skill：
- field_entry：现场农事代录与标签合规（口述整理、登记证、适用作物、剂量、次数、间隔期、写入预览）
- blocked_lots：采收批次阻断清单（下载 blocked / undecidable 批次及阻断原因）
- traceability：客户索证与追溯（按批次号或合格证号整理客户材料、出库去向和证据缺口）

只输出 JSON：{"skill": "field_entry|blocked_lots|traceability", "reason": "一句话理由"}"""

_KEYWORDS = {
    SKILL_FIELD_ENTRY: [
        "打了",
        "喷了",
        "施药",
        "用药",
        "录入",
        "代录",
        "标签",
        "登记证",
        "适用作物",
        "能不能用",
        "剂量",
        "次数",
        "间隔期",
    ],
    SKILL_BLOCKED_LOTS: [
        "阻断",
        "不能放行",
        "卡住",
        "风险批次",
        "阻断清单",
        "下载",
        "导出",
        "未闭环",
        "处置任务",
    ],
    SKILL_TRACE: [
        "客户",
        "索证",
        "追溯",
        "合格证",
        "出库",
        "去向",
        "发货",
        "客户材料",
        "QC-",
    ],
}


def _fallback_route(task: str) -> str:
    scores = {key: sum(1 for kw in kws if kw in task) for key, kws in _KEYWORDS.items()}
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] > 0 else SKILL_BLOCKED_LOTS


def _looks_like_field_record(task: str) -> bool:
    return any(
        keyword in task
        for keyword in ("打了", "喷了", "施药", "代录", "录入", "记一条", "补一条")
    )


def _field_record_complete(task: str) -> bool:
    return bool(
        re.search(r"\b20\d{2}-\d{2}-\d{2}\b", task)
        and re.search(r"\b(?:PD\d+|DEMO-[A-Z]+-\d+)\b", task, re.IGNORECASE)
        and re.search(r"\d+(?:\.\d+)?\s*(?:ml|毫升|g|克)(?:/亩)?", task, re.IGNORECASE)
    )


def route_task(llm: LLM, task: str, *, tokens_sink: list[int] | None = None) -> tuple[str, str]:
    messages = [{"role": "system", "content": ROUTER_SYSTEM}, {"role": "user", "content": task}]
    try:
        payload, tokens = llm.json(messages, max_tokens=200)
        if tokens_sink is not None:
            tokens_sink.append(tokens)
        skill = str(payload.get("skill") or "").strip()
        reason = str(payload.get("reason") or "")
        if skill in SKILL_PROFILES:
            return skill, reason
    except AppError:
        pass
    skill = _fallback_route(task)
    return skill, "模型未给出有效路由，按关键词兜底"


def _blocked_report_arguments(task: str) -> dict[str, Any]:
    month = re.search(r"\b20\d{2}-(?:0[1-9]|1[0-2])\b", task)
    args: dict[str, Any] = {
        "limit": 200,
        "include_needs_review": "待复核" in task or "需要复核" in task,
    }
    if month:
        args["month"] = month.group(0)
    return args


def _run_blocked_lot_report_skill(
    db: Session,
    user: User,
    ctx,
    gateway: ToolGateway,
    run_id: int,
    task: str,
) -> dict[str, Any]:
    args = _blocked_report_arguments(task)
    outcome = gateway.call("list_blocked_harvest_lots", args)
    if not outcome.ok or not isinstance(outcome.data, dict):
        return {
            "answer": f"阻断清单暂时无法生成：{outcome.summary}",
            "finish_reason": outcome.error_code or "blocked_report_failed",
            "report_file": None,
        }
    items = outcome.data.get("items") or []
    if not items:
        answer = "当前筛选范围内没有 blocked 或 undecidable 的采收批次。"
        ctx.record_step(
            agent_name="采收批次阻断清单",
            decision=answer,
            status="ok",
        )
        return {"answer": answer, "finish_reason": "no_blocked_lots", "report_file": None}

    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(
        [
            "批次号",
            "批次状态",
            "基地",
            "地块",
            "作物",
            "品种",
            "计划采收日",
            "核查结论",
            "风险等级",
            "阻断原因",
            "未闭环任务数",
            "责任角色",
            "任务处理人",
            "核查时间",
            "规则版本",
        ]
    )
    role_labels = {
        "operator": "生产统计员",
        "data_steward": "数据与检测员",
        "qc": "质量放行员",
        "admin": "系统管理员",
    }
    risk_labels = {"critical": "高", "high": "高", "medium": "中"}
    check_labels = {
        "blocked": "已阻断",
        "undecidable": "证据不足",
        "needs_review": "需要复核",
    }
    for item in items:
        writer.writerow(
            [
                item["lot_no"],
                item["lot_status"],
                item["base_name"],
                f"{item['plot_code']} {item['plot_name']}",
                item["crop_name"],
                item.get("variety") or "",
                item["planned_harvest_date"],
                check_labels.get(item["gate_status"], item["gate_status"]),
                risk_labels.get(item["risk_level"], item["risk_level"]),
                item["blocker_reason"],
                item["open_task_count"],
                "、".join(
                    role_labels.get(role, role) for role in item["required_roles"]
                ),
                "、".join(item.get("task_assignees") or []),
                item["checked_at"],
                item["rule_version"],
            ]
        )
    EXPORT_DIR.mkdir(exist_ok=True)
    filename = f"blocked-harvest-lots-{date.today().strftime('%Y%m%d')}-{run_id}.csv"
    path = EXPORT_DIR / filename
    path.write_text("\ufeff" + output.getvalue(), encoding="utf-8")
    artifact_service.register(
        db,
        path,
        user,
        kind="blocked_lot_report",
        run_id=run_id,
    )
    answer = (
        f"已生成 {len(items)} 个采收阻断批次的下载清单。"
        f"其中高阻断风险 "
        f"{sum(item['gate_status'] == 'blocked' for item in items)} 个，"
        f"证据不足 {sum(item['gate_status'] == 'undecidable' for item in items)} 个。"
    )
    ctx.record_step(
        agent_name="采收批次阻断清单",
        decision=answer,
        tool_name="list_blocked_harvest_lots",
        status="ok",
    )
    preview = "\n".join(
        f"- {item['lot_no']} · {item['crop_name']} · "
        f"{check_labels.get(item['gate_status'], item['gate_status'])} · "
        f"{item['blocker_reason'] or '未记录具体原因'}"
        for item in items[:20]
    )
    return {
        "answer": answer + "\n\n" + preview,
        "finish_reason": "completed",
        "report_file": filename,
    }


def _traceability_arguments(task: str) -> dict[str, Any]:
    cert_no = re.search(r"\bQC-\d{8}-[A-Za-z0-9]+\b", task, re.IGNORECASE)
    lot_no = re.search(r"\bH-\d{8}-[A-Za-z0-9]+\b", task, re.IGNORECASE)
    customer = re.search(
        r"(?:客户名称|客户单位|客户方|客户是|客户为)[：:\s]*([^\n，。；;]{2,60})",
        task,
    )
    args: dict[str, Any] = {}
    if cert_no:
        args["cert_no"] = cert_no.group(0).upper()
    if lot_no:
        args["lot_no"] = lot_no.group(0).upper()
    if customer:
        args["customer_name"] = customer.group(1).strip()
    return args


def _render_traceability_markdown(data: dict[str, Any]) -> str:
    customer = data["customer_dossier"]
    product = customer["product"]
    origin = customer["origin"]
    certificate = customer["certificate"]
    check = customer["release_check"]
    ready = data["customer_ready"]
    certificate_status = {"issued": "已签发", "voided": "已作废"}
    check_status = {
        "allowed": "允许放行",
        "blocked": "已阻断",
        "undecidable": "证据不足",
        "needs_review": "需要复核",
    }
    lines = [
        "# 客户索证与追溯材料",
        "",
        f"- 批次号：{customer['batch_no']}",
        f"- 客户名称：{customer.get('customer_name') or '未填写'}",
        f"- 材料状态：{'可用于客户交付' if ready else '暂不完整，请勿对外'}",
        "",
        "## 产品与产地",
        "",
        f"- 作物：{product.get('crop_name') or '—'}",
        f"- 品种：{product.get('variety') or '—'}",
        f"- 采收日期：{product.get('harvest_date') or '—'}",
        f"- 数量：{product.get('quantity') or '—'} {product.get('quantity_unit') or ''}",
        f"- 基地：{origin.get('base_name') or '—'}",
        f"- 地块：{origin.get('plot_code') or '—'} {origin.get('plot_name') or ''}",
        f"- 产地：{origin.get('address') or '—'}",
        "",
        "## 合格证",
        "",
    ]
    if certificate:
        lines.extend(
            [
                f"- 合格证号：{certificate.get('cert_no')}",
                f"- 状态：{certificate_status.get(certificate.get('status'), certificate.get('status'))}",
                f"- 签发人：{certificate.get('issuer') or '—'}",
                f"- 签发时间：{certificate.get('issued_at') or '—'}",
                f"- 公开验真码：{certificate.get('verify_code') or '—'}",
            ]
        )
    else:
        lines.append("- 尚未生成合格证。")

    lines.extend(["", "## 用药记录", ""])
    if customer["spray_summary"]:
        lines.extend(
            [
                f"- {item.get('date') or '—'}："
                f"{item.get('pesticide') or item.get('registration_no') or '—'}，"
                f"剂量 {item.get('dose') or '—'} {item.get('dose_unit') or ''}"
                for item in customer["spray_summary"]
            ]
        )
    else:
        lines.append("- 当前批次没有关联用药记录。")

    lines.extend(["", "## QC 复核有效的检测报告", ""])
    if customer["effective_test_reports"]:
        for report in customer["effective_test_reports"]:
            lines.extend(
                [
                    f"### {report['report_no']}",
                    "",
                    f"- 实验室：{report.get('lab_name') or '—'}",
                    f"- 样品编号：{report.get('sample_no') or '—'}",
                    f"- 抽样时间：{report.get('sampled_at') or '—'}",
                    f"- 报告时间：{report.get('reported_at') or '—'}",
                    "",
                    "| 检测项目 | 结果 | 限量值 | 单位 | 结论 |",
                    "|---|---:|---:|---|---|",
                ]
            )
            for item in report["items"]:
                result = "未检出" if item["below_detection"] else item.get("result")
                lines.append(
                    f"| {item['item']} | {result or '—'} | "
                    f"{item.get('limit_value') or '—'} | {item.get('unit') or '—'} | "
                    f"{'未超标' if item['passed'] else '超标'} |"
                )
            lines.append("")
    else:
        lines.append("- 暂无可用于客户材料的有效检测报告。")

    lines.extend(
        [
            "",
            "## 放行核查",
            "",
            (
                f"- 结论：{check_status.get(check.get('gate_status'), check.get('gate_status') or '—')}\n"
                f"- 核查时间：{check.get('checked_at') or '—'}\n"
                f"- 规则版本：{check.get('rule_version') or '—'}"
                if check
                else "- 尚无核查记录。"
            ),
            "",
            "## 出库去向",
            "",
        ]
    )
    if customer["shipments"]:
        lines.extend(
            [
                f"- {item['shipped_at']}：{item['consignee_name']} / "
                f"{item.get('destination') or '去向未填写'}，"
                f"{item['quantity']} {item['quantity_unit']}，"
                f"运单 {item.get('transport_no') or '—'}"
                for item in customer["shipments"]
            ]
        )
    else:
        lines.append("- 尚未登记出库去向。")

    lines.extend(["", "## 材料完整性", ""])
    if ready:
        lines.append("- 合格证、有效检测报告和允许放行的核查结论齐全。")
    else:
        lines.extend(
            f"- {gap['message']}"
            for gap in data["internal_findings"]["evidence_gaps"]
        )
    return "\n".join(lines)


def _run_traceability_skill(
    db: Session,
    user: User,
    ctx,
    gateway: ToolGateway,
    run_id: int,
    task: str,
) -> dict[str, Any]:
    args = _traceability_arguments(task)
    if not args.get("lot_no") and not args.get("cert_no"):
        answer = "请提供采收批次号（H-...）或合格证号（QC-...），我再汇总客户追溯材料。"
        ctx.record_step(
            agent_name="客户索证与追溯",
            decision=answer,
            status="decision",
        )
        return {"answer": answer, "finish_reason": "missing_identifier", "report_file": None}
    outcome = gateway.call("build_traceability_dossier", args)
    if not outcome.ok or not isinstance(outcome.data, dict):
        return {
            "answer": f"追溯材料暂时无法生成：{outcome.summary}",
            "finish_reason": outcome.error_code or "trace_failed",
            "report_file": None,
        }
    data = outcome.data
    report = _render_traceability_markdown(data)
    EXPORT_DIR.mkdir(exist_ok=True)
    filename = f"traceability-dossier-{date.today().strftime('%Y%m%d')}-{run_id}.md"
    path = EXPORT_DIR / filename
    path.write_text(report, encoding="utf-8")
    artifact_service.register(db, path, user, kind="traceability_dossier", run_id=run_id)
    gaps = data["internal_findings"]["evidence_gaps"]
    answer = (
        f"已生成批次 {data['customer_dossier']['batch_no']} 的客户追溯材料。"
        f"材料{'已完整，可用于客户交付' if data['customer_ready'] else '暂不完整，当前不可对外'}；"
        f"发现 {len(gaps)} 项需要处理或说明的问题。"
    )
    internal_note = ""
    if gaps:
        internal_note = "\n\n## 内部核验提示\n\n" + "\n".join(
            f"- {gap['message']}" for gap in gaps
        )
    ctx.record_step(
        agent_name="客户索证与追溯",
        decision=answer,
        tool_name="build_traceability_dossier",
        status="ok",
    )
    return {
        "answer": answer + internal_note + "\n\n---\n\n" + report,
        "finish_reason": "completed" if data["customer_ready"] else "evidence_incomplete",
        "report_file": filename,
    }


def run_router_agent(db: Session, user: User, task: str) -> dict[str, Any]:
    config, service = get_runtime_config(db, "steward")
    if config is not None and config.enabled != 1:
        raise AppError("AGENT_DISABLED", "基地内勤助手已停用", 409)
    run, ctx, trace = start_run(
        db,
        user,
        task=task,
        agent_type="router_skill",
        trace_name="agent-steward-router",
        max_seconds=config.timeout_seconds if config else max(settings.agent_max_seconds, 120),
    )
    payload: dict[str, Any] = {}
    try:
        llm = LLM(
            db,
            temperature=float(config.temperature) if config else 0.1,
            service=service,
        )
        sink: list[int] = []
        skill, reason = route_task(llm, task, tokens_sink=sink)
        ctx.tokens += sum(sink)
        profile = SKILL_PROFILES[skill]
        ctx.record_step(
            agent_name="路由器",
            decision=f"路由到「{profile['title']}」：{reason}",
            status="decision",
        )
        trace.child(
            "router.decide",
            run_type="chain",
            inputs={"task": task},
            outputs={"skill": skill, "title": profile["title"], "reason": reason},
        )

        allowed = set(config.enabled_tools) if config and config.enabled_tools else None
        if config and config.retrieval_enabled != 1 and allowed is not None:
            allowed.discard("search_knowledge")
        gateway = ToolGateway(
            ctx,
            agent_name=profile["title"],
            skill=skill,
            allowed=allowed,
        )
        if skill == SKILL_BLOCKED_LOTS:
            report_result = _run_blocked_lot_report_skill(
                db,
                user,
                ctx,
                gateway,
                run.id,
                task,
            )
            finish_run(
                ctx,
                trace,
                status="succeeded" if report_result["answer"] else "failed",
                finish_reason=report_result["finish_reason"],
                answer=report_result["answer"],
                extra={"skill": skill, "report_file": report_result.get("report_file")},
            )
            payload = {
                "skill": skill,
                "skill_title": profile["title"],
                "reason": reason,
                "pending_actions": [],
                "report_file": report_result.get("report_file"),
                "download_path": (
                    f"/api/v1/agent-platform/downloads/{report_result['report_file']}"
                    if report_result.get("report_file")
                    else None
                ),
            }
            out = serialize_run(db, run)
            out.update(payload)
            return out

        if skill == SKILL_TRACE:
            trace_result = _run_traceability_skill(
                db,
                user,
                ctx,
                gateway,
                run.id,
                task,
            )
            finish_run(
                ctx,
                trace,
                status="succeeded" if trace_result["answer"] else "failed",
                finish_reason=trace_result["finish_reason"],
                answer=trace_result["answer"],
                extra={"skill": skill, "report_file": trace_result.get("report_file")},
            )
            payload = {
                "skill": skill,
                "skill_title": profile["title"],
                "reason": reason,
                "pending_actions": [],
                "report_file": trace_result.get("report_file"),
                "download_path": (
                    f"/api/v1/agent-platform/downloads/{trace_result['report_file']}"
                    if trace_result.get("report_file")
                    else None
                ),
            }
            out = serialize_run(db, run)
            out.update(payload)
            return out

        system = (
            f"{config.system_prompt if config else ''}\n\n"
            f"{profile['system']}\n\n"
            f"本次由「{profile['title']}」处理。你的知识范围：{profile['knowledge']}。"
            f"你只能使用本 Skill 授权的工具，其他领域的请求要说明并建议切换。\n\n"
            f"{today_hint()}"
        )
        result = run_react(
            ctx,
            llm,
            gateway,
            trace,
            system=system,
            task=task,
            agent_name=profile["title"],
            max_steps=config.max_steps if config else settings.agent_max_steps,
            ensure_tool=(
                "create_spray_event"
                if skill == SKILL_FIELD_ENTRY and _looks_like_field_record(task)
                else None
            ),
            ensure_tool_after_calls=(
                2
                if skill == SKILL_FIELD_ENTRY and _field_record_complete(task)
                else None
            ),
        )
        finish_run(
            ctx,
            trace,
            status="succeeded" if result["answer"] else "failed",
            finish_reason=result["finish_reason"],
            answer=result["answer"],
            extra={"skill": skill, "pending": result["pending"]},
        )
        payload = {"skill": skill, "skill_title": profile["title"], "reason": reason,
                   "pending_actions": result["pending"]}
    except AppError as exc:
        finish_run(ctx, trace, status="failed", finish_reason=exc.code, answer=exc.message)
        payload = {"skill": None, "skill_title": None, "reason": None, "pending_actions": []}
    finally:
        db.commit()

    db.refresh(run)
    out = serialize_run(db, run)
    out.update(payload)
    return out


__all__ = ["SKILL_PROFILES", "route_task", "run_router_agent"]
