"""Agent 2：检测报告批量核验（Plan & Execute，LangGraph 实现）。

为什么用 Plan & Execute：这类任务的步骤可以预先枚举（查检测 → 挑超标 → 查批次状态
→ 统计合格率 → 出报告），要的是结构完整、可解释，而不是见一步走一步。
执行中发现某一步数据缺失时，replan 节点会改写剩余计划去补查。

图结构：
    planner → executor ─┬─(还有步骤)──────────→ executor
                        ├─(出错且未超重规划次数)→ replanner → executor
                        └─(步骤走完)──────────→ assessor → summarizer → END
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph
from sqlalchemy.orm import Session

from app.agents import dify_client
from app.agents.context import RunContext
from app.agents.gateway import ToolGateway
from app.agents.llm import LLM
from app.agents.runtime import finish_run, serialize_run, start_run
from app.agents.tool_specs import SKILL_LEDGER
from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.system import User
from app.services import artifact_service
from app.services.agent_runtime_service import get_runtime_config

EXPORT_DIR = Path(__file__).resolve().parents[2] / "exports"

SYSTEM_EXECUTOR = """你在执行农产品质量核验计划中的一步。
根据步骤目标和已有结果，调用最合适的工具。只调用一个工具，不要重复调用已完成的查询。
如果这一步无需工具（例如对已有数据做判断），直接给出结论文本，不要调用工具。
"""

SYSTEM_REPLAN = """执行计划时遇到问题，需要调整剩余步骤。
根据失败原因，改写剩余步骤（保留已完成的步骤，不要重复它们的查询）。
只输出 JSON：{{"steps": [{{"id": n, "goal": "...", "hint": "工具名"}}]}}"""


class PlanState(TypedDict, total=False):
    task: str
    plan: list[dict[str, Any]]
    cursor: int
    results: list[dict[str, Any]]
    error: str | None
    replans: int
    facts: dict[str, Any]
    verdict: str
    report: str
    report_file: str | None
    pending: list[dict[str, Any]]


def _report_verification_plan(task: str) -> list[dict[str, Any]]:
    lot_match = re.search(r"\bH-\d{8}-[A-Za-z0-9]+\b", task, re.IGNORECASE)
    report_match = re.search(
        r"\b[A-Za-z0-9]+-RPT-\d{4}-[A-Za-z0-9-]+\b",
        task,
        re.IGNORECASE,
    )
    month_match = re.search(r"\b20\d{2}-(?:0[1-9]|1[0-2])\b", task)
    scope: dict[str, Any] = {"limit": 30}
    if lot_match:
        scope["lot_no"] = lot_match.group(0).upper()
    if report_match:
        scope["report_no"] = report_match.group(0).upper()
    if month_match:
        scope["month"] = month_match.group(0)
    scope_text = json.dumps(scope, ensure_ascii=False)
    steps = [
        {
            "id": 1,
            "goal": f"核验检测报告的证据完整性与放行可用性，范围 {scope_text}",
            "hint": "verify_test_reports",
            "arguments": scope,
        }
    ]
    if lot_match:
        steps.append(
            {
                "id": 2,
                "goal": "查询批次未闭环处置任务，确认复核后需要谁继续处理",
                "hint": "list_corrective_tasks",
                "arguments": {
                    "lot_no": lot_match.group(0).upper(),
                    "status": "open",
                    "limit": 20,
                },
            }
        )
    return steps


def _render_report_verification_report(
    facts: dict[str, Any],
    verdict: str,
) -> str:
    verdict_labels = {
        "all_reports_verified": "报告证据完整，可以进入 QC 最终复核",
        "needs_attention": "存在提示问题，需要 QC 人工确认",
        "blocked_by_report_evidence": "报告证据存在阻断问题，当前不能作为放行依据",
        "insufficient_data": "未找到可核验的检测报告",
    }
    status_labels = {
        "approved": "复核有效",
        "pending_review": "待复核",
        "rejected": "已退回",
    }
    source_labels = {
        "lab": "实验室",
        "rapid": "现场快检",
    }
    lines = [
        "# 检测报告核验结果",
        "",
        f"- 核验结论：**{verdict_labels.get(verdict, verdict)}**",
        f"- 报告数量：{facts.get('报告数', 0)} 份",
        f"- 涉及批次：{facts.get('批次数', 0)} 个",
        f"- 阻断问题：{facts.get('阻断问题数', 0)} 项",
        f"- 提示问题：{facts.get('提示问题数', 0)} 项",
        "",
        "## 批次报告覆盖",
        "",
        "| 批次 | 作物 | 报告数 | 有效 | 待复核 | 已退回 | 最近报告状态 |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for batch in facts.get("批次报告覆盖", []):
        lines.append(
            f"| {batch.get('lot_no', '—')} | {batch.get('crop_name', '—')} | "
            f"{batch.get('report_count', 0)} | {batch.get('approved_count', 0)} | "
            f"{batch.get('pending_count', 0)} | {batch.get('rejected_count', 0)} | "
            f"{status_labels.get(batch.get('latest_report_status'), batch.get('latest_report_status', '—'))} |"
        )

    lines.extend(["", "## 阻断问题", ""])
    blockers = facts.get("阻断问题", [])
    if blockers:
        lines.extend(
            f"- **{item.get('lot_no')}** · {item.get('code')}：{item.get('message')}"
            for item in blockers
        )
    else:
        lines.append("- 未发现阻断级问题。")

    lines.extend(["", "## 提示问题", ""])
    warnings = facts.get("提示问题", [])
    if warnings:
        lines.extend(
            f"- **{item.get('lot_no')}** · {item.get('code')}：{item.get('message')}"
            for item in warnings
        )
    else:
        lines.append("- 未发现需要补充说明的提示问题。")

    lines.extend(
        [
            "",
            "## QC 复核清单",
            "",
        ]
    )
    checklist = facts.get("复核清单", [])
    if checklist:
        lines.extend(f"{index}. {item}" for index, item in enumerate(checklist, start=1))
    else:
        lines.append("1. 核对报告原件、批次归属和批次核查结论。")
        lines.append("2. 确认无误后由 QC 人工签字放行。")

    lines.extend(
        [
            "",
            "## 报告明细",
            "",
            "| 批次 | 报告号 | 类型 | 状态 | 抽样时间 | 检测日期 | 项目数 | 异常 |",
            "|---|---|---|---|---|---|---:|---:|",
        ]
    )
    for report in facts.get("报告明细", []):
        lines.append(
            f"| {report.get('lot_no', '—')} | {report.get('report_no', '—')} | "
            f"{source_labels.get(report.get('source_type'), report.get('source_type', '—'))} | "
            f"{status_labels.get(report.get('status'), report.get('status', '—'))} | "
            f"{report.get('sampled_at') or '—'} | {report.get('reported_at') or '—'} | "
            f"{report.get('item_count', 0)} | {report.get('failed_item_count', 0)} |"
        )
    lines.extend(
        [
            "",
            "> 本报告只提供证据核验和复核建议，不替代 QC 复核，不自动放行或签发合格证。",
        ]
    )
    return "\n".join(lines)


def run_plan_agent(db: Session, user: User, task: str) -> dict[str, Any]:
    config, service = get_runtime_config(db, "inspection")
    if config is not None and config.enabled != 1:
        raise AppError("AGENT_DISABLED", "检测核验智能体已停用", 409)
    run, ctx, trace = start_run(
        db,
        user,
        task=task,
        agent_type="plan_execute",
        trace_name="agent-inspection-plan-execute",
        max_seconds=config.timeout_seconds if config else max(settings.agent_max_seconds, 180),
        max_tool_calls=min(config.max_steps, settings.agent_tool_max_calls)
        if config
        else settings.agent_tool_max_calls,
    )
    llm = LLM(
        db,
        temperature=float(config.temperature) if config else 0.1,
        service=service,
    )
    allowed = set(config.enabled_tools) if config and config.enabled_tools else None
    if config and config.retrieval_enabled != 1 and allowed is not None:
        allowed.discard("search_knowledge")
    gateway = ToolGateway(
        ctx,
        agent_name="检测核验",
        skill=SKILL_LEDGER,
        allowed=allowed,
    )
    def planner(state: PlanState) -> dict[str, Any]:
        # 报告核验的步骤和参数可以从任务中稳定提取。这里不用模型猜工具，
        # 保证同一批报告每次得到相同核验口径。
        steps = _report_verification_plan(state["task"])
        steps = steps[:5]
        for idx, step in enumerate(steps, start=1):
            step["id"] = idx
        ctx.record_step(
            agent_name="规划器",
            decision="拆解任务：" + " → ".join(f"{s['id']}.{s['goal']}" for s in steps),
            status="decision",
        )
        trace.child("graph.planner", run_type="chain", inputs={"task": state["task"]}, outputs={"steps": steps})
        return {"plan": steps, "cursor": 0, "results": [], "error": None, "replans": 0}

    def executor(state: PlanState) -> dict[str, Any]:
        plan = state.get("plan") or []
        cursor = state.get("cursor", 0)
        results = list(state.get("results") or [])
        if cursor >= len(plan):
            return {}
        step = plan[cursor]
        hint = str(step.get("hint") or "")
        forced_arguments = step.get("arguments")
        if hint and isinstance(forced_arguments, dict):
            outcome = gateway.call(hint, forced_arguments)
            trace.child(
                f"graph.executor.{outcome.name}",
                run_type="tool",
                inputs=forced_arguments,
                outputs={"ok": outcome.ok, "summary": outcome.summary[:300]},
                error=outcome.error_code,
            )
            results.append(
                {
                    "step": cursor + 1,
                    "goal": step.get("goal", ""),
                    "tool": outcome.name,
                    "arguments": forced_arguments,
                    "summary": outcome.summary,
                    "data": outcome.data,
                    "error": outcome.error_code,
                    "pending_token": outcome.pending_token,
                }
            )
            return {
                "results": results,
                "cursor": cursor + 1,
                "error": outcome.error_code,
                "pending": (state.get("pending") or [])
                + ([{"token": outcome.pending_token}] if outcome.pending_token else []),
            }
        digest = json.dumps(
            [{"goal": r["goal"], "summary": r["summary"][:200]} for r in results],
            ensure_ascii=False,
        )[:1500]
        messages = [
            {"role": "system", "content": SYSTEM_EXECUTOR},
            {
                "role": "user",
                "content": (
                    f"总任务：{state['task']}\n"
                    f"当前步骤（{cursor + 1}/{len(plan)}）：{step.get('goal')}\n"
                    f"建议工具：{step.get('hint')}\n"
                    f"已完成步骤及结果：{digest or '（无）'}"
                ),
            },
        ]
        # 按步骤 hint 收窄工具集：计划说用哪个工具就只给哪个，避免跑偏与重复查询
        available = gateway.schemas()
        if hint:
            narrowed = [t for t in available if t["function"]["name"] == hint]
            if narrowed:
                available = narrowed
        content, calls, tokens = llm.chat_tools(messages, available)
        ctx.tokens += tokens
        if not calls:
            results.append(
                {"step": cursor + 1, "goal": step.get("goal", ""), "tool": None,
                 "summary": content or "（本步无需工具）", "data": None, "error": None}
            )
            return {"results": results, "cursor": cursor + 1, "error": None}

        call = calls[0]
        outcome = gateway.call(call["name"], call["arguments"])
        trace.child(
            f"graph.executor.{outcome.name}",
            run_type="tool",
            inputs=call["arguments"],
            outputs={"ok": outcome.ok, "summary": outcome.summary[:300]},
            error=outcome.error_code,
        )
        results.append(
            {
                "step": cursor + 1,
                "goal": step.get("goal", ""),
                "tool": outcome.name,
                "arguments": call["arguments"],
                "summary": outcome.summary,
                "data": outcome.data,
                "error": outcome.error_code,
                "pending_token": outcome.pending_token,
            }
        )
        return {
            "results": results,
            "cursor": cursor + 1,
            "error": outcome.error_code,
            "pending": (state.get("pending") or [])
            + ([{"token": outcome.pending_token}] if outcome.pending_token else []),
        }

    def replanner(state: PlanState) -> dict[str, Any]:
        plan = state.get("plan") or []
        cursor = state.get("cursor", 0)
        failed = (state.get("results") or [])[-1] if state.get("results") else {}
        messages = [
            {"role": "system", "content": SYSTEM_REPLAN},
            {
                "role": "user",
                "content": (
                    f"总任务：{state['task']}\n失败步骤：{failed.get('goal')}\n"
                    f"错误码：{state.get('error')}\n已完成步骤："
                    f"{[r['goal'] for r in (state.get('results') or [])]}"
                ),
            },
        ]
        try:
            payload, tokens = llm.json(messages, max_tokens=500)
            ctx.tokens += tokens
            remaining = payload.get("steps") or []
        except AppError:
            remaining = []
        if not remaining:
            remaining = [{"goal": "改用其他工具补查该缺失数据", "hint": "list_residue_tests"}]
        start_id = len(plan) + 1
        for idx, step in enumerate(remaining, start=start_id):
            step["id"] = idx
        new_plan = plan[:cursor] + remaining
        ctx.record_step(
            agent_name="重规划器",
            decision=f"步骤执行失败（{state.get('error')}），改写剩余 {len(remaining)} 步",
            status="decision",
        )
        trace.child("graph.replanner", run_type="chain", outputs={"plan": new_plan})
        return {"plan": new_plan, "replans": (state.get("replans") or 0) + 1, "error": None}

    def assessor(state: PlanState) -> dict[str, Any]:
        results = state.get("results") or []
        verification: dict[str, Any] | None = None
        corrective_tasks: list[dict[str, Any]] = []
        for item in results:
            data = item.get("data")
            if not isinstance(data, dict):
                continue
            if data.get("mode") == "report_verification":
                verification = data
            if isinstance(data.get("items"), list):
                corrective_tasks.extend(
                    row
                    for row in data["items"]
                    if isinstance(row, dict) and row.get("task_id")
                )
        if verification is not None:
            blockers = [
                issue
                for issue in verification.get("issues", [])
                if issue.get("severity") == "blocker"
            ]
            warnings = [
                issue
                for issue in verification.get("issues", [])
                if issue.get("severity") == "warning"
            ]
            report_count = int(verification.get("report_count") or 0)
            if report_count == 0:
                verdict = "insufficient_data"
            elif blockers:
                verdict = "blocked_by_report_evidence"
            elif warnings:
                verdict = "needs_attention"
            else:
                verdict = "all_reports_verified"
            facts = {
                "task": state["task"],
                "核验模式": "检测报告证据完整性核验",
                "报告数": report_count,
                "批次数": verification.get("batch_count", 0),
                "阻断问题数": len(blockers),
                "提示问题数": len(warnings),
                "批次报告覆盖": verification.get("batches", []),
                "阻断问题": blockers,
                "提示问题": warnings,
                "复核清单": verification.get("checklist", []),
                "报告明细": verification.get("reports", []),
                "未闭环处置任务": corrective_tasks,
            }
            ctx.record_step(
                agent_name="报告核验器",
                decision=(
                    f"确定性核验：{report_count} 份报告，"
                    f"阻断 {len(blockers)} 项，提示 {len(warnings)} 项"
                ),
                status="decision",
            )
            trace.child(
                "graph.assessor.report_verification",
                run_type="chain",
                outputs={"verdict": verdict, "facts": facts},
            )
            return {"facts": facts, "verdict": verdict}

        tests: list[dict[str, Any]] = []
        stats: dict[str, Any] = {}
        lots: list[dict[str, Any]] = []
        for item in results:
            data = item.get("data")
            if not isinstance(data, dict):
                continue
            if "items" in data and data["items"] and isinstance(data["items"][0], dict):
                sample = data["items"][0]
                if "result" in sample and "limit_value" in sample:
                    tests.extend(data["items"])
                elif "lot_no" in sample and "status" in sample:
                    lots.extend(data["items"])
            if "pass_rate" in data:
                stats = data
        seen: set[tuple[Any, Any, Any]] = set()
        unique_tests: list[dict[str, Any]] = []
        for t in tests:
            key = (t.get("lot_no"), t.get("report_no"), t.get("result"))
            if key in seen:
                continue
            seen.add(key)
            unique_tests.append(t)
        tests = unique_tests
        exceeded = [t for t in tests if not t.get("passed")]
        facts = {
            "task": state["task"],
            "检测记录数": len(tests),
            "超标条数": len(exceeded),
            "超标清单": [
                {
                    "批次": t.get("lot_no"),
                    "作物": t.get("crop"),
                    "结果": t.get("result"),
                    "限量": t.get("limit_value"),
                    "报告号": t.get("report_no"),
                }
                for t in exceeded
            ],
            "批次状态": [
                {"批次": l.get("lot_no"), "状态": l.get("status"), "作物": l.get("crop")} for l in lots
            ],
            "统计接口": stats or None,
            "执行步骤": [
                {"步骤": r["goal"], "工具": r.get("tool"), "结果": r.get("summary", "")[:120]}
                for r in results
            ],
        }
        if len(tests) == 0 and not stats:
            verdict = "insufficient_data"
        elif exceeded:
            verdict = "exceeded_found"
        else:
            verdict = "all_passed"
        ctx.record_step(
            agent_name="核验器",
            decision=f"数据判定：{verdict}（检测 {len(tests)} 条，超标 {len(exceeded)} 条）",
            status="decision",
        )
        trace.child("graph.assessor", run_type="chain", outputs={"verdict": verdict, "facts": facts})
        return {"facts": facts, "verdict": verdict}

    def summarizer(state: PlanState) -> dict[str, Any]:
        facts = state.get("facts") or {}
        verdict = state.get("verdict") or "unknown"
        report = ""
        source = "rules"
        if facts.get("核验模式") == "检测报告证据完整性核验":
            report = _render_report_verification_report(facts, verdict)
            messages = [
                {
                    "role": "system",
                    "content": (
                        "你是 QC 复核助理。只根据给定事实给出最多 3 条下一步建议，"
                        "不得改变确定性阻断结论，不得声称已经放行。"
                    ),
                },
                {
                    "role": "user",
                    "content": f"核验事实：{json.dumps(facts, ensure_ascii=False)[:4000]}",
                },
            ]
            try:
                reply = llm.chat(messages, max_tokens=500)
                ctx.tokens += reply.tokens
                if reply.content.strip():
                    report += "\n\n## 智能复核建议\n\n" + reply.content.strip()
                    source = "rules + local_llm"
            except AppError:
                pass
        else:
            focus = dify_client.build_focus(dify_client.MODE_TEST, state["task"][:60])
            source = "dify"
            try:
                result = dify_client.run_workflow(focus, facts, user=f"user-{user.id}")
                report = result.text
                trace.child(
                    "dify.workflow",
                    run_type="llm",
                    inputs={"focus": focus},
                    outputs={"chars": len(report), "elapsed": result.elapsed_seconds},
                )
            except AppError as exc:
                # Dify 不可用时降级为本地模型，并在正文里说清楚来源
                source = "local_llm"
                trace.child("dify.workflow", run_type="llm", inputs={"focus": focus}, error=exc.code)
                messages = [
                    {
                        "role": "system",
                        "content": "你是检测核验报告撰写员。只使用给定事实，缺数据写“数据缺失”，禁止编造。",
                    },
                    {"role": "user", "content": f"事实：{json.dumps(facts, ensure_ascii=False)[:4000]}"},
                ]
                try:
                    reply = llm.chat(messages, max_tokens=1200)
                    ctx.tokens += reply.tokens
                    report = reply.content
                except AppError as inner:
                    report = f"报告生成失败：{inner.message}\n\n原始事实：{json.dumps(facts, ensure_ascii=False)[:1200]}"

        EXPORT_DIR.mkdir(exist_ok=True)
        filename = f"inspection-report-{date.today().strftime('%Y%m%d')}-{ctx.run.id}.md"
        path = EXPORT_DIR / filename
        header = (
            f"# 检测核验报告\n\n"
            f"- 任务：{state['task']}\n"
            f"- 判定：{verdict}\n"
            f"- 报告来源：{source}\n\n---\n\n"
        )
        path.write_text(header + report, encoding="utf-8")
        # 登记文件归属：下载时按「发起人 / 管理员」鉴权，而不是只看文件名
        artifact_service.register(db, path, user, kind="inspection_report", run_id=ctx.run.id)
        ctx.record_step(
            agent_name="报告生成器",
            decision=f"由 {source} 生成报告，落盘 {filename}",
            status="decision",
        )
        return {"report": report, "report_file": filename}

    graph = StateGraph(PlanState)
    graph.add_node("planner", planner)
    graph.add_node("executor", executor)
    graph.add_node("replanner", replanner)
    graph.add_node("assessor", assessor)
    graph.add_node("summarizer", summarizer)
    graph.set_entry_point("planner")
    graph.add_edge("planner", "executor")

    def route(state: PlanState) -> str:
        plan = state.get("plan") or []
        cursor = state.get("cursor", 0)
        if cursor >= len(plan):
            return "assessor"
        if state.get("error") and (state.get("replans") or 0) < 2 and not ctx.timed_out:
            return "replanner"
        if ctx.tool_calls >= ctx.max_tool_calls:
            return "assessor"
        return "executor"

    graph.add_conditional_edges("executor", route, {
        "executor": "executor",
        "replanner": "replanner",
        "assessor": "assessor",
    })
    graph.add_edge("replanner", "executor")
    graph.add_edge("assessor", "summarizer")
    graph.add_edge("summarizer", END)
    app = graph.compile()

    final: PlanState = {}
    try:
        final = app.invoke({"task": task, "plan": [], "cursor": 0, "results": [], "replans": 0})
        report = final.get("report") or ""
        finish_run(
            ctx,
            trace,
            status="succeeded" if report else "failed",
            finish_reason=f"verdict:{final.get('verdict')}" if report else "empty_report",
            answer=report,
            extra={"report_file": final.get("report_file")},
        )
    except AppError as exc:
        finish_run(ctx, trace, status="failed", finish_reason=exc.code, answer=exc.message)
    finally:
        db.commit()

    db.refresh(run)
    payload = serialize_run(db, run)
    payload["report_file"] = final.get("report_file")
    payload["download_path"] = (
        f"/api/v1/agent-platform/downloads/{final['report_file']}" if final.get("report_file") else None
    )
    payload["verdict"] = final.get("verdict")
    payload["facts"] = final.get("facts")
    payload["plan"] = final.get("plan")
    # 计划里若调用了写工具（例如重新核查），待确认操作要透出去，不能让用户看不到
    payload["pending_actions"] = final.get("pending") or []
    return payload


__all__ = ["run_plan_agent"]
