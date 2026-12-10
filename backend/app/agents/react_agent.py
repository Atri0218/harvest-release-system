"""ReAct 引擎与 Agent 1：用药记录智能录入。

ReAct = 思考 → 调工具 → 看结果 → 再思考。
为什么不写死流程：口述里缺什么、药剂是否超范围、能不能直接落库，
完全取决于每一步工具返回什么，无法预先枚举。
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.agents.context import RunContext
from app.agents.gateway import CallOutcome, ToolGateway
from app.agents.llm import LLM
from app.agents.prompt_ctx import today_hint
from app.agents.runtime import finish_run, serialize_run, start_run
from app.agents.tool_specs import SKILL_MEDICATION, specs_for_skill
from app.agents.tracing import TraceSession
from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.system import User
from app.services import pesticide_lexicon

logger = logging.getLogger(__name__)

SYSTEM_MEDICATION = """你是「用药记录智能录入」助手，服务对象是种植基地的管理人员。

用户会用口语描述一次施药，例如「昨天下午 3 号棚打了吡虫啉 20 毫升」。
你必须把这句话变成一条规范、可追溯的施药台账。

先分清用户要什么：
- 要录入：描述了一次具体施药，希望记进台账 → 走下面 1~4 步。
- 只查询：想知道过去打过什么药、某药能不能用、间隔期多少 → 只用查询类工具，
  把查到的事实列清楚即可，不要索要剂量与日期，也不要写台账。

工作流程（按需执行，不必机械走完）：
1. 定位茬口：调用 find_cycles，用地块编码或作物名查，拿到 cycle_id。绝对不能凭猜测填 id。
2. 核对药剂：调用 get_pesticide_registration，确认该药是否登记在这个作物上、安全间隔期多少天。
3. 补全信息：日期、地块/作物、药剂、剂量四项缺任何一项，都要先向用户反问，一次问不超过两项。
   宁可反问，也不许编造剂量或日期。
4. 写入台账：四项信息齐全后，立刻调用 create_spray_event，不要再用 list_recent_sprays
   去"核对近况"，那属于多余动作。系统会生成「待确认操作」，你要把将要写入的内容和
   受影响批次讲清楚并请用户确认；在用户确认前不能说「已写入」。
5. 制度问题：涉及规则依据时调用 search_knowledge 或 read_sop_document。

纪律：
- 所有数字来自工具返回或用户原话，禁止估算。
- 药剂超出登记作物范围要明确提示，但事实该记还得记，不能替用户隐瞒。
- 工具报错时如实说明「系统暂时查不到」，不得假装成功。
- 你没有真正调用写入工具时，不能编造「已生成待确认记录」这种话。
- 若收到「[系统预处理]」提示，说明药名疑似同音错字已被纠正，按纠正后的标准名查询，
  并在答复中明确告知用户「已把 X 识别为 Y」，让用户有机会否认；raw_text 仍保留原话。
"""

INTENT_SYSTEM = """判断用户这句话属于哪种意图：

- record：要新增一条施药记录。用户描述了某次具体施药，或明确说"录入/记一条/补一条"。
- query：只想查询已有信息。用户想知道打过什么药、某药能不能用、安全间隔期多久、看看记录。

只输出 JSON：{"intent": "record|query", "reason": "一句话理由"}
注意：带"最近/之前/查/看看/什么药/能不能/间隔期"且没有要求记录的，一律判 query。"""

_QUERY_MODE_NOTE = (
    "\n\n[本次是查询任务] 只查询并列出已有结果，不要询问剂量与日期，"
    "不要调用写入工具，也不要说「还需要补充信息才能录入」。\n"
    "查询纪律：find_cycles 定位茬口 → list_recent_sprays 取记录，两步就够；"
    "只有用户明确问「这药能不能用 / 间隔期多少」时才查登记证。"
    "总工具调用不超过 3 次，拿到记录就直接总结，不要逐条药剂反复核查。"
)

# 关键词兜底：模型判定失败时才用，宁可少纠偏也不能把查询当录入
_RECORD_HINTS = ("打了", "喷了", "施药", "用了一次", "录入", "记一条", "记录一下", "补一条", "写一条")
_QUERY_HINTS = (
    "什么药", "哪些药", "查一下", "查查", "看看", "有没有打", "打过什么",
    "能不能用", "可以打吗", "间隔期", "多久", "记录吗",
)


def _fallback_intent(task: str) -> str:
    if any(k in task for k in _RECORD_HINTS):
        return "record"
    if any(k in task for k in _QUERY_HINTS):
        return "query"
    return "record"


def classify_medication_intent(llm: LLM, task: str) -> tuple[str, str, int]:
    """判定「查询」还是「录入」。

    这一步必须在进入 ReAct 之前完成：录入任务需要策略纠偏（确保调用写工具），
    查询任务一旦被纠偏，就会出现「已经查到结果却被要求补剂量」的错位。
    """
    messages = [
        {"role": "system", "content": INTENT_SYSTEM},
        {"role": "user", "content": task},
    ]
    try:
        payload, tokens = llm.json(messages, max_tokens=120)
        intent = str(payload.get("intent") or "").strip()
        if intent in {"record", "query"}:
            return intent, str(payload.get("reason") or ""), tokens
    except AppError:
        pass
    return _fallback_intent(task), "模型未给出有效判定，按关键词兜底", 0


def _assistant_message(content: str, calls: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": content or "",
        "tool_calls": [
            {
                "id": call["id"],
                "type": "function",
                "function": {"name": call["name"], "arguments": call["raw"]},
            }
            for call in calls
        ],
    }


def run_react(
    ctx: RunContext,
    llm: LLM,
    gateway: ToolGateway,
    trace: TraceSession,
    *,
    system: str,
    task: str,
    agent_name: str,
    max_steps: int | None = None,
    ensure_tool: str | None = None,
    ensure_tool_after_calls: int | None = None,
) -> dict[str, Any]:
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": task},
    ]
    tools = gateway.schemas()
    ensure_tools = [
        schema
        for schema in tools
        if schema["function"]["name"] == ensure_tool
    ]
    steps_limit = max_steps or settings.agent_max_steps
    answer = ""
    finish_reason = "final_answer"
    pending: list[dict[str, Any]] = []
    ensured = False
    called_tools: set[str] = set()

    for _ in range(steps_limit):
        if ctx.timed_out:
            finish_reason = "timeout"
            break
        active_tools = tools
        if (
            ensure_tool
            and ensure_tool_after_calls is not None
            and not ensured
            and ctx.tool_calls >= ensure_tool_after_calls
            and ensure_tool not in called_tools
            and ensure_tools
        ):
            ensured = True
            active_tools = ensure_tools
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"字段已经完整，上一轮工具结果已经足够。"
                        f"现在必须使用 {ensure_tool} 生成待确认预览；"
                        "不要继续查询其他数据。风险只写入警告，不阻止生成草稿。"
                    ),
                }
            )
        content, calls, tokens = llm.chat_tools(messages, active_tools)
        ctx.tokens += tokens
        trace.child(
            "llm.think",
            run_type="llm",
            inputs={"messages": len(messages), "tools": len(tools)},
            outputs={
                "content": (content or "")[:400],
                "tool_calls": [{"name": c["name"], "args": c["arguments"]} for c in calls],
            },
        )
        if not calls:
            # 策略纠偏：任务要求落库但模型直接作答时，先纠正一轮
            if (
                ensure_tool
                and not ensured
                and ensure_tool not in called_tools
                and ctx.tool_calls < ctx.max_tool_calls
            ):
                ensured = True
                messages.append({"role": "assistant", "content": content or ""})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"你还没有调用 {ensure_tool}。若信息已齐备，必须立即调用它完成写入；"
                            f"若确实缺信息，就明确列出缺哪几项向用户反问。不要直接给出结论。"
                        ),
                    }
                )
                continue
            answer = content
            break

        ctx.record_step(
            agent_name=agent_name,
            decision=content or "决定调用工具",
            status="decision",
        )
        messages.append(_assistant_message(content, calls))

        stop = False
        for call in calls:
            called_tools.add(call["name"])
            outcome: CallOutcome = gateway.call(call["name"], call["arguments"])
            trace.child(
                f"tool.{outcome.name}",
                run_type="tool",
                inputs=call["arguments"],
                outputs={"ok": outcome.ok, "summary": outcome.summary[:300]},
                error=outcome.error_code,
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": outcome.as_observation(),
                }
            )
            if outcome.pending_token:
                pending.append(
                    {"token": outcome.pending_token, "preview": outcome.data.get("preview")}
                )
                stop = True
            if outcome.stop:
                finish_reason = outcome.stop_reason or "stopped"
                stop = True
                break
        if stop:
            if pending:
                finish_reason = "pending_confirmation"
            break
    else:
        finish_reason = "max_steps"

    if pending and finish_reason == "final_answer":
        finish_reason = "pending_confirmation"

    if not answer:
        hint = (
            "写操作尚未生效，需要用户在界面上点击确认后才会执行，请明确告知用户这一点。"
            if pending
            else "请基于以上工具结果直接给出结论，不要再调用工具。"
        )
        messages.append({"role": "user", "content": f"请给出最终答复。{hint}"})
        try:
            content, _calls, tokens = llm.chat_tools(messages, [], max_tokens=800)
            ctx.tokens += tokens
            answer = content
        except AppError as exc:
            logger.warning("最终答复生成失败 %s: %s", exc.code, exc.details)
            answer = f"无法生成最终答复：{exc.message}"
        if finish_reason not in {"timeout"}:
            finish_reason = "pending_confirmation" if pending else finish_reason

    return {
        "answer": answer,
        "finish_reason": finish_reason,
        "pending": pending,
        "tool_names": gateway.tool_names(),
    }


# ---------------------------------------------------------------- Agent 1
def run_medication_agent(db: Session, user: User, task: str) -> dict[str, Any]:
    run, ctx, trace = start_run(
        db,
        user,
        task=task,
        agent_type="react",
        trace_name="agent-medication-react",
        max_seconds=max(settings.agent_max_seconds, 90),
    )
    result: dict[str, Any] = {"answer": "", "finish_reason": "failed", "pending": []}
    try:
        llm = LLM(db, temperature=0.1)
        # 先判意图，再决定给模型哪些工具：查询任务连写工具都不下发，
        # 这样「查询被强制写入」在结构上就不可能发生，而不是靠提示词祈祷
        intent, reason, tokens = classify_medication_intent(llm, task)
        ctx.tokens += tokens
        ctx.record_step(
            agent_name="意图判定",
            decision=f"{'录入' if intent == 'record' else '查询'}：{reason}",
            status="decision",
        )
        trace.child(
            "agent.intent",
            run_type="chain",
            inputs={"task": task},
            outputs={"intent": intent, "reason": reason},
        )
        allowed = None
        if intent == "query":
            allowed = {s.name for s in specs_for_skill(SKILL_MEDICATION) if s.kind != "write"}
        gateway = ToolGateway(ctx, agent_name="用药录入", skill=SKILL_MEDICATION, allowed=allowed)
        # 口语原文可能夹带同音错字（语音识别尤甚），先做一次词表归一化提示，
        # 原文本身不做改写，仍按用户原话存 raw_text
        note = pesticide_lexicon.precheck_note(db, task)
        task_for_agent = f"{task}\n\n{note}" if note else task
        system = f"{SYSTEM_MEDICATION}\n\n{today_hint()}"
        if intent == "query":
            system += _QUERY_MODE_NOTE
        result = run_react(
            ctx,
            llm,
            gateway,
            trace,
            system=system,
            task=task_for_agent,
            agent_name="用药录入",
            ensure_tool="create_spray_event" if intent == "record" else None,
        )
        finish_run(
            ctx,
            trace,
            status="succeeded" if result["answer"] else "failed",
            finish_reason=result["finish_reason"],
            answer=result["answer"],
            extra={"pending": result["pending"]},
        )
    except AppError as exc:
        finish_run(ctx, trace, status="failed", finish_reason=exc.code, answer=exc.message)
    finally:
        db.commit()
    db.refresh(run)
    payload = serialize_run(db, run)
    payload["pending_actions"] = result.get("pending", [])
    return payload


__all__ = ["SYSTEM_MEDICATION", "classify_medication_intent", "run_medication_agent", "run_react"]
