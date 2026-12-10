"""Agent 2：天气风险研判。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.agents.gateway import ToolGateway
from app.agents.llm import LLM
from app.agents.prompt_ctx import today_hint
from app.agents.react_agent import run_react
from app.agents.runtime import finish_run, serialize_run, start_run
from app.agents.tool_specs import SKILL_WEATHER
from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.system import User
from app.services.agent_runtime_service import get_runtime_config

SYSTEM_WEATHER = """你是「天气风险研判」助手，服务对象是基地生产统计员和质量人员。

职责：
1. 查询默认研判地点未来 1~14 天天气，默认地点为安徽省阜阳市太和县。
2. 解释降雨、大风、高温和低温风险对施药、采收、运输及大棚设施的潜在影响。
3. 对大棚和露地分别提示；室外降雨不能直接推断棚内受雨。
4. 只使用天气工具返回的数据，不得自行编造温度、降雨量或预警。
5. 天气只是风险提示，不能修改采收计划、调用放行工具或代替田间核查。

输出要求：
- 先给综合风险等级。
- 按日期列出关键天气。
- 明确“适合关注/需要调整”的农事窗口。
- 无风险时直接说明，不制造焦虑。
"""


def run_weather_agent(db: Session, user: User, task: str) -> dict[str, Any]:
    config, service = get_runtime_config(db, "weather")
    if config is not None and config.enabled != 1:
        raise AppError("AGENT_DISABLED", "天气风险研判智能体已停用", 409)
    run, ctx, trace = start_run(
        db,
        user,
        task=task,
        agent_type="weather_risk",
        trace_name="agent-weather-risk",
        max_seconds=config.timeout_seconds if config else 60,
        max_tool_calls=min(config.max_steps, settings.agent_tool_max_calls)
        if config
        else 2,
    )
    result: dict[str, Any] = {"answer": "", "finish_reason": "failed", "pending": []}
    try:
        llm = LLM(
            db,
            temperature=float(config.temperature) if config else 0.1,
            service=service,
        )
        allowed = set(config.enabled_tools) if config and config.enabled_tools else None
        gateway = ToolGateway(
            ctx,
            agent_name="天气风险研判",
            skill=SKILL_WEATHER,
            allowed=allowed,
        )
        system_prompt = config.system_prompt if config else SYSTEM_WEATHER
        result = run_react(
            ctx,
            llm,
            gateway,
            trace,
            system=f"{system_prompt}\n\n{today_hint()}",
            task=task,
            agent_name="天气风险研判",
            max_steps=config.max_steps if config else 3,
            ensure_tool="get_weather_forecast",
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


__all__ = ["SYSTEM_WEATHER", "run_weather_agent"]
