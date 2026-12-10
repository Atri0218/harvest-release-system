"""业务智能体目录：给前端展示的元数据 + 统一调度入口。"""

from __future__ import annotations

from typing import Any, Callable

from sqlalchemy.orm import Session

from app.agents import dify_client, mcp_client, tracing
from app.agents.harvest_agent import run_harvest_agent
from app.agents.router_agent import SKILL_PROFILES, run_router_agent
from app.agents.tool_specs import SKILL_HARVEST, SKILL_WEATHER, specs_for_skill
from app.agents.weather_agent import run_weather_agent
from app.core.exceptions import AppError
from app.models.system import User


def _tool_view(skill: str | None) -> list[dict[str, Any]]:
    return [
        {"name": s.name, "title": s.title, "kind": s.kind, "required": list(s.required)}
        for s in specs_for_skill(skill)
    ]


AGENT_DEFS: list[dict[str, Any]] = [
    {
        "key": "harvest",
        "name": "采收批次预测与上报",
        "architecture": "Rules + ReAct",
        "architecture_note": "确定性规则计算成熟窗口与安全间隔期，Agent 负责查询、解释和确认后上报",
        "summary": "找出即将进入采收窗口的地块，说明预测依据，并由生产统计员确认创建采收批次草稿",
        "capabilities": [
            "按定植日和品种成熟周期预测采收窗口",
            "叠加农药安全间隔期计算综合可采日",
            "识别缺成熟周期、缺登记证和计划冲突",
            "用户确认后才创建批次草稿，不自动放行",
        ],
        "examples": [
            "未来15天有哪些菠菜和小白菜快采收了",
            "A3-03 黄瓜什么时候进入采收窗口",
            "给 A3-03 黄瓜创建下周的采收批次草稿",
        ],
        "runner": run_harvest_agent,
        "skill": SKILL_HARVEST,
    },
    {
        "key": "weather",
        "name": "天气风险研判",
        "architecture": "Weather API + Rules + ReAct",
        "architecture_note": "天气工具提供逐日预报，规则识别降雨、大风、高温和低温风险，Agent 负责解释农事影响",
        "summary": "查询默认研判地点未来天气，提示施药、采收、运输和大棚管理风险，不直接修改业务计划",
        "capabilities": [
            "查询未来 1～14 天逐日天气",
            "识别明显降雨、大风、高温和低温风险",
            "区分大棚与露地的农事影响",
            "提示施药、采收和运输窗口",
            "天气异常时明确数据来源和不确定性",
        ],
        "examples": [
            "未来7天太和县天气是否适合施药和采收",
            "未来3天有没有大雨或大风，哪些农事需要注意",
            "结合未来天气说明大棚和露地的风险",
        ],
        "runner": run_weather_agent,
        "skill": SKILL_WEATHER,
    },
    {
        "key": "steward",
        "name": "基地内勤助手",
        "architecture": "Router + Skill",
        "architecture_note": "先判意图，再路由到现场代录与标签合规 / 阻断清单 / 客户索证三个 Skill，工具集互不可见",
        "summary": "一个入口处理三类日常事务，每个 Skill 有独立工具集与知识范围",
        "capabilities": [
            "路由到最合适的 Skill 并说明理由",
            "每个 Skill 只能看到自己的工具",
            "现场代录整理口述并完成登记证、剂量、次数和间隔期预检",
            "阻断清单下载批次、原因、责任角色和未闭环任务",
            "客户索证 Skill 只读，不能改业务数据",
            "追溯材料区分客户可发送内容与内部核验信息",
        ],
        "examples": [
            "D03 辣椒 2026-11-16 使用登记证 DEMO-INS-01，20ml/亩，帮我代录并检查合规性",
            "下载当前采收批次阻断清单",
            "客户索证：合格证 QC-20261111-A14B90 的追溯材料",
        ],
        "runner": run_router_agent,
        "skill": None,
    },
]


def list_agents() -> list[dict[str, Any]]:
    items = []
    for spec in AGENT_DEFS:
        item = {k: v for k, v in spec.items() if k not in {"runner", "skill"}}
        if spec["key"] == "steward":
            item["skills"] = [
                {
                    "key": key,
                    "title": profile["title"],
                    "desc": profile["desc"],
                    "knowledge": profile["knowledge"],
                    "tools": _tool_view(key),
                }
                for key, profile in SKILL_PROFILES.items()
            ]
            item["tools"] = [
                {"name": s.name, "title": s.title, "kind": s.kind, "required": list(s.required)}
                for s in specs_for_skill()
            ]
        else:
            item["tools"] = _tool_view(spec["skill"])
        items.append(item)
    return items


def get_agent(key: str) -> dict[str, Any]:
    for spec in AGENT_DEFS:
        if spec["key"] == key:
            return spec
    raise AppError("AGENT_NOT_FOUND", f"智能体 {key} 不存在", 404)


def run_agent(db: Session, user: User, key: str, task: str) -> dict[str, Any]:
    spec = get_agent(key)
    if not task.strip():
        raise AppError("AGENT_BAD_TASK", "任务内容不能为空", 422)
    runner: Callable[..., dict[str, Any]] = spec["runner"]
    return runner(db, user, task)


def platform_health() -> dict[str, Any]:
    """工具与外部服务的可用状态，前端用来提示降级。"""
    mcp_ok, mcp_error, mcp_tools = False, None, []
    try:
        mcp_tools = [t["name"] for t in mcp_client.list_tools()]
        mcp_ok = True
    except AppError as exc:
        mcp_error = exc.message
    return {
        "mcp": {"ok": mcp_ok, "tools": mcp_tools, "error": mcp_error},
        "dify": {"ok": dify_client.dify_available()},
        "langsmith": {"ok": tracing.enabled()},
        "limits": {"max_tool_calls": 5, "tool_timeout_seconds": 8},
    }


__all__ = ["AGENT_DEFS", "get_agent", "list_agents", "platform_health", "run_agent"]
