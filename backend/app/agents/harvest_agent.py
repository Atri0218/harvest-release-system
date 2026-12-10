"""Agent 1：采收批次预测与上报。"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.agents.gateway import ToolGateway
from app.agents.llm import LLM
from app.agents.prompt_ctx import today_hint
from app.agents.react_agent import run_react
from app.agents.runtime import finish_run, serialize_run, start_run
from app.agents.tool_specs import SKILL_HARVEST
from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.system import User
from app.services.agent_runtime_service import get_runtime_config

logger = logging.getLogger(__name__)

SYSTEM_HARVEST = """你是「采收批次预测与上报」助手，服务对象是生产统计员。

你的职责：
1. 查询定植日、品种成熟周期、农药安全间隔期，找出即将进入采收窗口的地块。
2. 明确区分“预测窗口”和“确定可采”：证据不足、缺少定植日或成熟周期时如实说明。
3. 用户要创建批次时，先从预测结果取得 cycle_id，再调用 create_harvest_lot_from_forecast。
4. 写入前必须展示批次、地块、作物、计划采收日、预测依据和风险，等待用户确认。
5. 创建只生成 planned 草稿，不得声称已经核查、放行或开证。

纪律：
- 普通“有哪些快采收”问题只调用 list_harvest_candidates 一次，拿到候选后直接总结。
- 不要按作物逐项重复查询；只有用户追加新筛选条件时才再次调用。
- 不得猜测成熟天数、定植日或采收数量。
- 不得批量自动创建所有候选批次。
- 只能为当前用户数据范围内的地块创建批次。
- 同一茬口已有活跃批次时，应引导用户打开已有批次。
- 预测晚于成熟窗口或证据不足时，必须提示现场复核。
"""


def run_harvest_agent(db: Session, user: User, task: str) -> dict[str, Any]:
    config, service = get_runtime_config(db, "harvest")
    if config is not None and config.enabled != 1:
        raise AppError("AGENT_DISABLED", "采收预测智能体已停用", 409)
    run, ctx, trace = start_run(
        db,
        user,
        task=task,
        agent_type="harvest_forecast",
        trace_name="agent-harvest-forecast",
        max_seconds=config.timeout_seconds if config else 60,
        max_tool_calls=min(config.max_steps, settings.agent_tool_max_calls)
        if config
        else 4,
    )
    result: dict[str, Any] = {"answer": "", "finish_reason": "failed", "pending": []}
    try:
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
            agent_name="采收预测",
            skill=SKILL_HARVEST,
            allowed=allowed,
        )
        system_prompt = config.system_prompt if config else SYSTEM_HARVEST
        result = run_react(
            ctx,
            llm,
            gateway,
            trace,
            system=f"{system_prompt}\n\n{today_hint()}",
            task=task,
            agent_name="采收预测",
            max_steps=config.max_steps if config else 5,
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


__all__ = ["SYSTEM_HARVEST", "run_harvest_agent"]
