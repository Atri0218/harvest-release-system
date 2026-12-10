"""LangSmith 追踪：把「模型选了什么工具、传了什么参数、拿了什么结果」记成可回看的 Trace。

设计原则：追踪是旁路能力。
- 未配置 Key 或网络异常时自动降级为 none，绝不影响业务执行
- 所有上报都包在 try/except 里，失败只记日志
"""

from __future__ import annotations

import logging
import os
from typing import Any

from app.core.settings import settings

logger = logging.getLogger(__name__)


def _api_key() -> str:
    return (settings.langsmith_api_key or os.getenv(settings.langsmith_api_key_env, "")).strip()


def enabled() -> bool:
    return bool(settings.langsmith_tracing and _api_key())


def _client():
    from langsmith import Client

    return Client(api_key=_api_key(), api_url=settings.langsmith_endpoint)


class TraceSession:
    """一次 Agent 运行的根 Run，可挂子 Run 记录每一步。"""

    def __init__(self, name: str, inputs: dict[str, Any]) -> None:
        self.run_tree = None
        self.url: str | None = None
        self.run_id: str | None = None
        try:
            from langsmith.run_trees import RunTree

            self.run_tree = RunTree(
                name=name,
                run_type="chain",
                inputs=inputs,
                project_name=settings.langsmith_project,
                client=_client(),
            )
            self.run_tree.post()
            self.run_id = str(self.run_tree.id)
            self.url = self.run_tree.get_url()
        except Exception as exc:  # 追踪失败不影响业务
            logger.warning("LangSmith 追踪未启用：%s", exc)
            self.run_tree = None

    def child(
        self,
        name: str,
        *,
        run_type: str = "tool",
        inputs: dict[str, Any] | None = None,
        outputs: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        if self.run_tree is None:
            return
        try:
            sub = self.run_tree.create_child(
                name=name, run_type=run_type, inputs=inputs or {}
            )
            sub.post()
            sub.end(outputs=outputs or ({"error": error} if error else {}), error=error)
            sub.patch()
        except Exception as exc:
            logger.debug("LangSmith 子 Run 记录失败：%s", exc)

    def finish(self, outputs: dict[str, Any], error: str | None = None) -> None:
        if self.run_tree is None:
            return
        try:
            self.run_tree.end(outputs=outputs, error=error)
            self.run_tree.patch()
        except Exception as exc:
            logger.debug("LangSmith 根 Run 结束失败：%s", exc)


def null_trace() -> TraceSession:
    session = TraceSession.__new__(TraceSession)
    session.run_tree = None
    session.url = None
    session.run_id = None
    return session


def start(name: str, inputs: dict[str, Any]) -> TraceSession:
    if not enabled():
        try:
            os.environ.setdefault("LANGSMITH_PROJECT", settings.langsmith_project)
        except Exception:
            pass
        return null_trace()
    return TraceSession(name, inputs)


__all__ = ["TraceSession", "enabled", "null_trace", "start"]
