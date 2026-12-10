"""Dify 工作流调用封装。

定位：Dify 只做「文书生成的最后一公里」，不承担数据查询。
Agent 先用自己的工具从库里查出真实数据，再把结构化事实交给工作流成文，
这样「结果来自真实工具输出」这条底线始终握在我们自己手里。
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.exceptions import AppError
from app.core.settings import settings

# 需与 Dify 应用的开始 / 输出节点保持一致
DIFY_INPUT_FACTS = "facts_json"
DIFY_INPUT_FOCUS = "focus"
DIFY_OUTPUT_KEY = "report"

# 业务口径标签：写在 focus 的方括号前缀里，工作流据此切换任务模式
MODE_MEDICATION = "用药台账"
MODE_TEST = "检测核验"
MODE_LEDGER = "台账汇总"
MODE_POLICY = "制度依据"

DIFY_MODES = (MODE_MEDICATION, MODE_TEST, MODE_LEDGER, MODE_POLICY)


@dataclass
class DifyResult:
    text: str
    focus: str
    elapsed_seconds: float
    total_tokens: int = 0
    workflow_run_id: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


def build_focus(mode: str, title: str) -> str:
    """拼装任务主题，形如 `[台账汇总] 2026年10月施药台账`。"""
    if mode not in DIFY_MODES:
        raise AppError("DIFY_BAD_MODE", f"未知的业务口径：{mode}", 400, {"allowed": list(DIFY_MODES)})
    return f"[{mode}] {title}"


def _api_key() -> str:
    """优先读 .env 中的直接配置，其次读同名系统环境变量。"""
    return (settings.dify_api_key or os.getenv(settings.dify_api_key_env, "")).strip()


def dify_available() -> bool:
    """是否具备可用配置：开关打开且密钥存在。"""
    return settings.dify_enabled and bool(_api_key())


def _require_key() -> str:
    key = _api_key()
    if not settings.dify_enabled or not key:
        raise AppError(
            "DIFY_NOT_CONFIGURED",
            "低代码工作流未配置，暂时无法生成文书",
            503,
            {"env": settings.dify_api_key_env},
        )
    return key


def _dump_facts(facts: Any) -> str:
    if isinstance(facts, str):
        return facts
    try:
        return json.dumps(facts, ensure_ascii=False, default=str)
    except (TypeError, ValueError) as exc:
        raise AppError("DIFY_BAD_FACTS", "业务数据无法序列化", 400, {"reason": str(exc)[:150]}) from exc


def run_workflow(
    focus: str,
    facts: Any,
    *,
    user: str = "harvest-agent",
    timeout: float | None = None,
) -> DifyResult:
    """阻塞式执行 Dify 工作流，返回文书正文。

    失败一律抛出结构化错误，绝不返回伪造内容——
    上层 Agent 捕获后应如实告知"文书生成服务不可用"。
    """
    key = _require_key()
    url = f"{settings.dify_base_url.rstrip('/')}/workflows/run"
    payload = {
        "inputs": {
            DIFY_INPUT_FOCUS: focus,
            DIFY_INPUT_FACTS: _dump_facts(facts),
        },
        "response_mode": "blocking",
        "user": user,
    }
    started = time.perf_counter()
    try:
        response = httpx.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            timeout=timeout or settings.dify_timeout_seconds,
            # 本地服务不走系统代理，避免代理返回的 5xx 被误判成业务失败
            trust_env=False,
        )
    except httpx.ConnectError as exc:
        raise AppError(
            "DIFY_UNAVAILABLE",
            "文书生成服务未启动或无法连接",
            502,
            {"url": url, "reason": str(exc)[:150]},
        ) from exc
    except httpx.TimeoutException as exc:
        raise AppError(
            "DIFY_TIMEOUT",
            f"文书生成超时（{timeout or settings.dify_timeout_seconds}s），请稍后重试",
            504,
        ) from exc
    except httpx.HTTPError as exc:
        raise AppError(
            "DIFY_UNAVAILABLE",
            "文书生成服务不可用，请稍后重试",
            502,
            {"reason": str(exc)[:200]},
        ) from exc

    elapsed = round(time.perf_counter() - started, 2)
    if response.status_code >= 400:
        raise AppError(
            "DIFY_REJECTED",
            "文书生成服务拒绝了请求",
            response.status_code if response.status_code < 500 else 502,
            {"status": response.status_code, "body": response.text[:300]},
        )

    body = response.json()
    data = body.get("data") or {}
    status = data.get("status")
    if status and status != "succeeded":
        raise AppError(
            "DIFY_WORKFLOW_FAILED",
            "文书工作流执行失败",
            502,
            {"status": status, "error": str(data.get("error"))[:300]},
        )

    outputs = data.get("outputs") or {}
    text = outputs.get(DIFY_OUTPUT_KEY)
    if not isinstance(text, str) or not text.strip():
        # 兼容输出节点变量被改名的情况：取第一个非空字符串
        fallback = next((v for v in outputs.values() if isinstance(v, str) and v.strip()), None)
        if fallback is None:
            raise AppError(
                "DIFY_EMPTY_OUTPUT",
                "文书工作流没有返回内容",
                502,
                {"outputs": list(outputs.keys())},
            )
        text = fallback

    return DifyResult(
        text=text.strip(),
        focus=focus,
        elapsed_seconds=elapsed,
        total_tokens=int(data.get("total_tokens") or 0),
        workflow_run_id=data.get("id"),
        raw=outputs,
    )


__all__ = [
    "DIFY_MODES",
    "DIFY_INPUT_FACTS",
    "DIFY_INPUT_FOCUS",
    "DIFY_OUTPUT_KEY",
    "MODE_LEDGER",
    "MODE_MEDICATION",
    "MODE_POLICY",
    "MODE_TEST",
    "DifyResult",
    "build_focus",
    "dify_available",
    "run_workflow",
]
