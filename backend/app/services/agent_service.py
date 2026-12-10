import json
import re
import time
import uuid
from datetime import date
from operator import add
from threading import Lock
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.agent import AgentConfiguration, AgentRun, AgentStep, ModelService
from app.models.business import (
    CheckRun,
    CropCycle,
    HarvestLot,
    PesticideRegistration,
    SprayEvent,
    SprayItem,
)
from app.models.mixins import utcnow
from app.models.system import User
from app.schemas.agent import AgentRunOut
from app.services.lot_service import evaluate_lot, get_lot_or_404
from app.services.model_service import (
    create_openai_client,
    get_default_model_service,
    tool_result_summary,
)
from app.services.retrieval_service import search_knowledge


TOOLS: list[dict[str, Any]] = [
    {
        "name": "lookup_lot",
        "description": "按批次号查询当前用户有权访问的批次、核查和用药登记证事实。",
        "group": "Evidence",
    },
    {
        "name": "search_knowledge",
        "description": "混合检索制度、登记资料、检测规范和案例，返回真实来源片段。",
        "group": "Knowledge",
    },
    {
        "name": "calculate_earliest_allowed",
        "description": "调用确定性纯函数计算批次最早可采收日期。",
        "group": "Compliance",
    },
    {
        "name": "get_registration",
        "description": "按登记证号和业务日期查询当时有效登记证版本。",
        "group": "Compliance",
    },
    {
        "name": "get_check_run",
        "description": "查询不可变核查运行的问题、证据和规则版本。",
        "group": "Evidence",
    },
]


class AgentGraphState(TypedDict):
    task: str
    user_id: int
    plan: dict[str, Any]
    observations: Annotated[list[dict[str, Any]], add]
    evidence_refs: Annotated[list[str], add]
    used_calls: Annotated[list[dict[str, Any]], add]
    errors: Annotated[list[str], add]
    answer: str | None
    finish_reason: str | None


def get_agent_config(db: Session) -> AgentConfiguration:
    config = db.scalar(
        select(AgentConfiguration)
        .where(AgentConfiguration.is_default == 1)
        .order_by(AgentConfiguration.id)
        .limit(1)
    )
    if config is None:
        raise AppError("AGENT_CONFIG_MISSING", "智能体编排尚不可用，请先完成默认配置", 409)
    return config


def _execute_tool(
    db: Session,
    user: User,
    name: str,
    arguments: dict[str, Any],
) -> tuple[Any, list[str]]:
    if name == "lookup_lot":
        lot_no = str(arguments["lot_no"])
        lot = db.scalar(
            select(HarvestLot)
            .where(HarvestLot.lot_no == lot_no)
            .options()
        )
        if lot is None:
            raise AppError("LOT_NOT_FOUND", "批次不存在", 404)
        lot = get_lot_or_404(db, lot.id, user)
        check = db.get(CheckRun, lot.latest_check_run_id) if lot.latest_check_run_id else None
        registrations = db.execute(
            select(SprayItem.reg_no_confirmed)
            .join(SprayEvent, SprayEvent.id == SprayItem.spray_event_id)
            .where(
                SprayEvent.crop_cycle_id == lot.crop_cycle_id,
                SprayItem.reg_no_confirmed.is_not(None),
            )
            .distinct()
        ).scalars().all()
        return (
            {
                "id": lot.id,
                "lot_no": lot.lot_no,
                "status": lot.status,
                "planned_harvest_date": lot.planned_harvest_date,
                "crop": lot.cycle.crop_name if lot.cycle else None,
                "crop_code": lot.cycle.crop_code if lot.cycle else None,
                "latest_check_id": check.id if check else None,
                "gate_status": check.gate_status if check else None,
                "issues": check.issues_json if check else [],
                "registrations": registrations,
            },
            [f"lot:{lot.id}"],
        )
    if name == "search_knowledge":
        results = search_knowledge(
            db,
            str(arguments["query"]),
            top_k=min(int(arguments.get("top_k", 5)), 8),
            user=user,
            mode=arguments.get("mode", "hybrid"),
        )
        return (
            [item.model_dump() for item in results],
            [f"chunk:{item.chunk_id}" for item in results],
        )
    if name == "calculate_earliest_allowed":
        lot = get_lot_or_404(db, int(arguments["lot_id"]), user)
        gate, issues, evidence, _ = evaluate_lot(db, lot)
        return (
            {
                "gate_status": gate,
                "earliest_allowed_date": evidence.get("earliest_allowed_date"),
                "planned_harvest_date": lot.planned_harvest_date,
                "issues": issues,
            },
            [f"lot:{lot.id}:check:preview"],
        )
    if name == "get_registration":
        registration_no = str(arguments["registration_no"])
        business_date = date.fromisoformat(str(arguments["business_date"]))
        registration = db.scalar(
            select(PesticideRegistration)
            .where(
                PesticideRegistration.registration_no == registration_no,
                PesticideRegistration.effective_from <= business_date,
                (
                    PesticideRegistration.effective_to.is_(None)
                    | (PesticideRegistration.effective_to >= business_date)
                ),
            )
            .order_by(PesticideRegistration.effective_from.desc())
            .limit(1)
        )
        if registration is None:
            raise AppError("NO_EFFECTIVE_VERSION", "该业务日期没有有效登记证版本", 404)
        return (
            {
                "registration_no": registration.registration_no,
                "name": registration.pesticide_name,
                "version": registration.label_version,
                "approved_crops": registration.approved_crops,
                "phi_days_by_crop": registration.phi_days_by_crop,
                "max_dose_per_mu": registration.max_dose_per_mu,
                "max_times_per_season": registration.max_times_per_season,
                "clause_text": registration.clause_text,
            },
            [f"registration:{registration.id}"],
        )
    if name == "get_check_run":
        check = db.get(CheckRun, int(arguments["check_run_id"]))
        if check is None:
            raise AppError("CHECK_RUN_NOT_FOUND", "核查记录不存在", 404)
        lot = get_lot_or_404(db, check.lot_id, user)
        return (
            {
                "id": check.id,
                "lot_id": lot.id,
                "gate_status": check.gate_status,
                "issues": check.issues_json,
                "evidence": check.evidence_json,
                "rule_version": check.rule_version,
                "trace_id": check.trace_id,
            },
            [f"check:{check.id}"],
        )
    raise AppError("TOOL_NOT_ALLOWED", f"不允许调用工具 {name}", 403)


def _extract_plan_json(content: str) -> dict[str, Any]:
    match = re.search(r"\{.*\}", content, flags=re.DOTALL)
    if not match:
        raise ValueError("Supervisor did not return JSON")
    value = json.loads(match.group(0))
    if not isinstance(value, dict):
        raise ValueError("Supervisor plan is not an object")
    return value


def _fallback_plan(task: str) -> dict[str, Any]:
    lot_match = re.search(r"H-\d{8}-\d{3,}", task, flags=re.IGNORECASE)
    return {
        "use_evidence": bool(lot_match),
        "use_knowledge": True,
        "lot_no": lot_match.group(0).upper() if lot_match else None,
        "knowledge_query": task,
        "need_compliance": bool(lot_match),
        "reason": "fallback_plan",
    }


def _record_step(
    *,
    run_id: int,
    step_counter: list[int],
    lock: Lock,
    agent_name: str,
    decision: str,
    tool_name: str | None = None,
    arguments: dict[str, Any] | None = None,
    status: str = "ok",
    result_summary: str | None = None,
    evidence_refs: list[str] | None = None,
    error_code: str | None = None,
    latency_ms: int | None = None,
) -> int:
    with lock:
        step_counter[0] += 1
        step_no = step_counter[0]
    db = SessionLocal()
    try:
        db.add(
            AgentStep(
                run_id=run_id,
                step_no=step_no,
                agent_name=agent_name,
                decision=decision,
                tool_name=tool_name,
                arguments_json=arguments or {},
                status=status,
                result_summary=result_summary,
                evidence_refs_json=evidence_refs or [],
                error_code=error_code,
                latency_ms=latency_ms,
            )
        )
        run = db.get(AgentRun, run_id)
        if run:
            run.steps_count = step_counter[0]
        db.commit()
        return step_no
    finally:
        db.close()


def execute_agent(db: Session, user: User, task: str) -> AgentRunOut:
    config = get_agent_config(db)
    service = (
        db.get(ModelService, config.model_service_id)
        if config.model_service_id
        else get_default_model_service(db)
    )
    if service is None or service.enabled != 1:
        raise AppError("MODEL_UNAVAILABLE", "没有可用的模型服务", 502)
    enabled_tools = set(config.enabled_tools or [tool["name"] for tool in TOOLS])
    run = AgentRun(
        user_id=user.id,
        task=task,
        status="running",
        trace_id=f"agent_{uuid.uuid4().hex[:16]}",
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    run_id = run.id
    user_id = user.id
    started = time.monotonic()
    client = create_openai_client(service, timeout_seconds=10)
    step_counter = [0]
    lock = Lock()
    model_name = service.model_name
    system_prompt = config.system_prompt
    max_steps = min(config.max_steps, settings.agent_max_steps)
    timeout_seconds = min(config.timeout_seconds, settings.agent_max_seconds)

    def timed_out() -> bool:
        return time.monotonic() - started > timeout_seconds

    def supervisor_node(state: AgentGraphState) -> dict[str, Any]:
        started_node = time.perf_counter()
        if timed_out():
            _record_step(
                run_id=run_id,
                step_counter=step_counter,
                lock=lock,
                agent_name="Supervisor",
                decision="执行前超时",
                status="timeout",
                error_code="timeout",
            )
            return {
                "plan": _fallback_plan(state["task"]),
                "errors": ["timeout"],
                "finish_reason": "timeout",
            }
        tool_descriptions = "\n".join(
            f"- {tool['name']}: {tool['description']}"
            for tool in TOOLS
            if tool["name"] in enabled_tools
        )
        prompt = (
            "你是 Supervisor。只输出一个 JSON 对象，不要 Markdown。"
            "格式：{\"use_evidence\":true,\"use_knowledge\":true,"
            "\"lot_no\":\"批次号或null\",\"knowledge_query\":\"检索问题\","
            "\"need_compliance\":true,\"reason\":\"简要理由\"}。"
            "批次事实和资料检索可以并行；日期计算依赖批次事实。\n"
            f"可用工具：\n{tool_descriptions}\n任务：{state['task']}"
        )
        try:
            completion = client.chat.completions.create(
                model=model_name,
                temperature=0.1,
                max_tokens=180,
                extra_body={"enable_thinking": False},
                messages=[
                    {"role": "system", "content": "你是严谨的任务规划器，只输出 JSON。"},
                    {"role": "user", "content": prompt},
                ],
            )
            raw = completion.choices[0].message.content or ""
            plan = _extract_plan_json(raw)
            if not plan.get("lot_no"):
                fallback = _fallback_plan(state["task"])
                plan["lot_no"] = fallback["lot_no"]
            plan["use_evidence"] = bool(plan.get("use_evidence")) and bool(
                {"lookup_lot", "get_check_run"} & enabled_tools
            )
            plan["use_knowledge"] = bool(plan.get("use_knowledge")) and (
                "search_knowledge" in enabled_tools
            )
            plan["need_compliance"] = bool(plan.get("need_compliance")) and bool(plan.get("lot_no"))
            decision = "生成并行执行计划"
            status = "ok"
            error = None
        except Exception:
            plan = _fallback_plan(state["task"])
            decision = "模型规划失败，使用安全回退计划"
            status = "error"
            error = "PLAN_FALLBACK"
        _record_step(
            run_id=run_id,
            step_counter=step_counter,
            lock=lock,
            agent_name="Supervisor",
            decision=decision,
            status=status,
            result_summary=tool_result_summary(plan),
            error_code=error,
            latency_ms=int((time.perf_counter() - started_node) * 1000),
        )
        return {"plan": plan, "errors": [error] if error else []}

    def fan_out(state: AgentGraphState) -> list[Send]:
        return [Send("evidence", state), Send("knowledge", state)]

    def evidence_node(state: AgentGraphState) -> dict[str, Any]:
        plan = state["plan"]
        if not plan.get("use_evidence") or timed_out():
            return {"observations": [], "evidence_refs": [], "used_calls": []}
        if step_counter[0] >= max_steps - 1:
            return {"errors": ["max_steps"], "finish_reason": "max_steps"}
        lot_no = plan.get("lot_no")
        if not lot_no:
            return {"observations": [], "evidence_refs": [], "used_calls": []}
        local_db = SessionLocal()
        node_started = time.perf_counter()
        try:
            local_user = local_db.get(User, user_id)
            result, refs = _execute_tool(local_db, local_user, "lookup_lot", {"lot_no": lot_no})
            calls = [{"tool": "lookup_lot", "arguments": {"lot_no": lot_no}}]
            _record_step(
                run_id=run_id,
                step_counter=step_counter,
                lock=lock,
                agent_name="Evidence",
                decision="并行查询批次事实",
                tool_name="lookup_lot",
                arguments={"lot_no": lot_no},
                result_summary=tool_result_summary(result),
                evidence_refs=refs,
                latency_ms=int((time.perf_counter() - node_started) * 1000),
            )
            observations = [{"source": "lookup_lot", "result": result}]
            check_id = result.get("latest_check_id")
            if check_id and "get_check_run" in enabled_tools and step_counter[0] < max_steps - 1:
                check_result, check_refs = _execute_tool(
                    local_db,
                    local_user,
                    "get_check_run",
                    {"check_run_id": check_id},
                )
                refs = [*refs, *check_refs]
                calls.append({"tool": "get_check_run", "arguments": {"check_run_id": check_id}})
                _record_step(
                    run_id=run_id,
                    step_counter=step_counter,
                    lock=lock,
                    agent_name="Evidence",
                    decision="读取不可变核查证据",
                    tool_name="get_check_run",
                    arguments={"check_run_id": check_id},
                    result_summary=tool_result_summary(check_result),
                    evidence_refs=check_refs,
                    latency_ms=int((time.perf_counter() - node_started) * 1000),
                )
                observations.append({"source": "get_check_run", "result": check_result})
            return {
                "observations": observations,
                "evidence_refs": list(dict.fromkeys(refs)),
                "used_calls": calls,
            }
        except AppError as exc:
            _record_step(
                run_id=run_id,
                step_counter=step_counter,
                lock=lock,
                agent_name="Evidence",
                decision="批次证据查询失败",
                tool_name="lookup_lot",
                arguments={"lot_no": lot_no},
                status="error",
                error_code=exc.code,
                result_summary=exc.message,
            )
            return {
                "observations": [{"source": "lookup_lot", "error": exc.message}],
                "errors": [exc.code],
            }
        finally:
            local_db.close()

    def knowledge_node(state: AgentGraphState) -> dict[str, Any]:
        plan = state["plan"]
        if not plan.get("use_knowledge") or timed_out():
            return {"observations": [], "evidence_refs": [], "used_calls": []}
        if step_counter[0] >= max_steps - 1:
            return {"errors": ["max_steps"], "finish_reason": "max_steps"}
        query = plan.get("knowledge_query") or state["task"]
        local_db = SessionLocal()
        node_started = time.perf_counter()
        try:
            local_user = local_db.get(User, user_id)
            result, refs = _execute_tool(
                local_db,
                local_user,
                "search_knowledge",
                {"query": query, "top_k": 5, "mode": "hybrid"},
            )
            result = [
                {**item, "citation_id": f"c{index}"}
                for index, item in enumerate(result, start=1)
            ]
            _record_step(
                run_id=run_id,
                step_counter=step_counter,
                lock=lock,
                agent_name="Knowledge",
                decision="并行执行混合知识检索",
                tool_name="search_knowledge",
                arguments={"query": query, "top_k": 5, "mode": "hybrid"},
                result_summary=tool_result_summary(result),
                evidence_refs=refs,
                latency_ms=int((time.perf_counter() - node_started) * 1000),
            )
            return {
                "observations": [{"source": "search_knowledge", "result": result}],
                "evidence_refs": refs,
                "used_calls": [
                    {"tool": "search_knowledge", "arguments": {"query": query, "mode": "hybrid"}}
                ],
            }
        except AppError as exc:
            _record_step(
                run_id=run_id,
                step_counter=step_counter,
                lock=lock,
                agent_name="Knowledge",
                decision="知识检索失败",
                tool_name="search_knowledge",
                arguments={"query": query},
                status="error",
                error_code=exc.code,
                result_summary=exc.message,
            )
            return {
                "observations": [{"source": "search_knowledge", "error": exc.message}],
                "errors": [exc.code],
            }
        finally:
            local_db.close()

    def compliance_node(state: AgentGraphState) -> dict[str, Any]:
        plan = state["plan"]
        if not plan.get("need_compliance") or timed_out():
            return {"observations": [], "evidence_refs": [], "used_calls": []}
        lot_observation = next(
            (
                item["result"]
                for item in state.get("observations", [])
                if item.get("source") == "lookup_lot" and "result" in item
            ),
            None,
        )
        if not lot_observation:
            return {"observations": [], "evidence_refs": [], "used_calls": []}
        local_db = SessionLocal()
        node_started = time.perf_counter()
        observations: list[dict[str, Any]] = []
        refs: list[str] = []
        calls: list[dict[str, Any]] = []
        errors: list[str] = []
        try:
            local_user = local_db.get(User, user_id)
            if "calculate_earliest_allowed" in enabled_tools and step_counter[0] < max_steps - 1:
                result, tool_refs = _execute_tool(
                    local_db,
                    local_user,
                    "calculate_earliest_allowed",
                    {"lot_id": lot_observation["id"]},
                )
                refs.extend(tool_refs)
                observations.append({"source": "calculate_earliest_allowed", "result": result})
                calls.append(
                    {
                        "tool": "calculate_earliest_allowed",
                        "arguments": {"lot_id": lot_observation["id"]},
                    }
                )
                _record_step(
                    run_id=run_id,
                    step_counter=step_counter,
                    lock=lock,
                    agent_name="Compliance",
                    decision="调用日期纯函数",
                    tool_name="calculate_earliest_allowed",
                    arguments={"lot_id": lot_observation["id"]},
                    result_summary=tool_result_summary(result),
                    evidence_refs=tool_refs,
                    latency_ms=int((time.perf_counter() - node_started) * 1000),
                )
            if (
                "get_registration" in enabled_tools
                and lot_observation.get("registrations")
                and step_counter[0] < max_steps - 1
            ):
                registration_no = lot_observation["registrations"][0]
                try:
                    result, tool_refs = _execute_tool(
                        local_db,
                        local_user,
                        "get_registration",
                        {
                            "registration_no": registration_no,
                            "business_date": str(
                                lot_observation.get("planned_harvest_date")
                                or date.today().isoformat()
                            ),
                        },
                    )
                    refs.extend(tool_refs)
                    observations.append({"source": "get_registration", "result": result})
                    calls.append(
                        {
                            "tool": "get_registration",
                            "arguments": {"registration_no": registration_no},
                        }
                    )
                    _record_step(
                        run_id=run_id,
                        step_counter=step_counter,
                        lock=lock,
                        agent_name="Compliance",
                        decision="核对登记证时态版本",
                        tool_name="get_registration",
                        arguments={"registration_no": registration_no},
                        result_summary=tool_result_summary(result),
                        evidence_refs=tool_refs,
                        latency_ms=int((time.perf_counter() - node_started) * 1000),
                    )
                except AppError as exc:
                    errors.append(exc.code)
                    _record_step(
                        run_id=run_id,
                        step_counter=step_counter,
                        lock=lock,
                        agent_name="Compliance",
                        decision="登记证查询失败",
                        tool_name="get_registration",
                        arguments={"registration_no": registration_no},
                        status="error",
                        error_code=exc.code,
                        result_summary=exc.message,
                    )
            return {"observations": observations, "evidence_refs": refs, "used_calls": calls, "errors": errors}
        finally:
            local_db.close()

    def audit_node(state: AgentGraphState) -> dict[str, Any]:
        node_started = time.perf_counter()
        if timed_out():
            return {"answer": None, "finish_reason": "timeout", "errors": ["timeout"]}
        if step_counter[0] >= max_steps:
            return {"answer": None, "finish_reason": "max_steps", "errors": ["max_steps"]}
        evidence_json = json.dumps(
            state.get("observations", []),
            ensure_ascii=False,
            default=str,
        )
        prompt = (
            f"{system_prompt}\n"
            "根据以下真实工具结果形成最终回答。区分业务事实与制度资料，"
            "知识引用使用 [c1] 标记。不得声称已放行、开证、改判或删除。"
            "证据不足时明确说明。\n"
            f"任务：{state['task']}\n工具证据：{evidence_json}"
        )
        try:
            completion = client.chat.completions.create(
                model=model_name,
                temperature=float(config.temperature),
                max_tokens=1100,
                extra_body={"enable_thinking": False},
                messages=[
                    {"role": "system", "content": "你是 Audit Agent，负责基于真实证据生成最终说明。"},
                    {"role": "user", "content": prompt},
                ],
            )
            answer = (completion.choices[0].message.content or "").strip()
            if not answer:
                raise ValueError("empty answer")
            knowledge_items = [
                item
                for observation in state.get("observations", [])
                if observation.get("source") == "search_knowledge"
                for item in observation.get("result", [])
            ]
            known_citations = {
                item.get("citation_id")
                for item in knowledge_items
                if item.get("citation_id")
            }
            cited = set(re.findall(r"\[(c\d+)\]", answer))
            if knowledge_items and (not cited or not cited.issubset(known_citations)):
                answer = "引用校验失败，最终回答已丢弃。"
                finish_reason = "insufficient_evidence"
                status = "error"
                error = "CITATION_INVALID"
            else:
                finish_reason = "completed"
                status = "ok"
                error = None
        except Exception:
            answer = "Agent 模型调用失败，未获得可靠的最终回答。"
            finish_reason = "tool_failed"
            status = "error"
            error = "AUDIT_FAILED"
        _record_step(
            run_id=run_id,
            step_counter=step_counter,
            lock=lock,
            agent_name="Audit",
            decision="复核并生成最终回答",
            status=status,
            result_summary=answer[:900],
            error_code=error,
            latency_ms=int((time.perf_counter() - node_started) * 1000),
        )
        return {
            "answer": answer,
            "finish_reason": finish_reason,
            "errors": [error] if error else [],
        }

    graph = StateGraph(AgentGraphState)
    graph.add_node("supervisor", supervisor_node)
    graph.add_node("evidence", evidence_node)
    graph.add_node("knowledge", knowledge_node)
    graph.add_node("compliance", compliance_node)
    graph.add_node("audit", audit_node)
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges("supervisor", fan_out, ["evidence", "knowledge"])
    graph.add_edge(["evidence", "knowledge"], "compliance")
    graph.add_edge("compliance", "audit")
    graph.add_edge("audit", END)
    compiled = graph.compile()
    initial: AgentGraphState = {
        "task": task,
        "user_id": user_id,
        "plan": {},
        "observations": [],
        "evidence_refs": [],
        "used_calls": [],
        "errors": [],
        "answer": None,
        "finish_reason": None,
    }
    try:
        result = compiled.invoke(
            initial,
            config={"recursion_limit": max(12, max_steps * 3)},
        )
    except Exception as exc:
        run = db.get(AgentRun, run_id)
        if run:
            run.status = "failed"
            run.finish_reason = "tool_failed"
            run.answer = "LangGraph 执行失败，未形成最终回答。"
            run.ended_at = utcnow()
            db.commit()
        raise AppError("AGENT_EXECUTION_FAILED", "Agent 图执行失败", 500) from exc
    finish_reason = result.get("finish_reason") or "completed"
    if not result.get("answer"):
        finish_reason = result.get("finish_reason") or "insufficient_evidence"
    run = db.get(AgentRun, run_id)
    if run is None:
        raise AppError("AGENT_RUN_NOT_FOUND", "Agent 运行记录不存在", 500)
    run.answer = result.get("answer") or "任务未获得足够证据形成最终回答。"
    run.status = "completed" if finish_reason == "completed" else "failed"
    run.finish_reason = finish_reason
    run.evidence_refs = list(dict.fromkeys(result.get("evidence_refs", [])))
    run.steps_count = step_counter[0]
    run.ended_at = utcnow()
    db.commit()
    return AgentRunOut.model_validate(run)
