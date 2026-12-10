"""工具网关：模型唯一能碰到数据的入口。

每一层拦截对应一条验收要求：
- 工具白名单 / Skill 隔离   → 越权工具直接拒绝
- 必填参数校验              → 缺参返回 TOOL_BAD_PARAMS，不进入执行
- 角色与基地范围            → 由 handler 内的 _scoped_* 二次校验
- 调用次数上限              → 达到上限返回 stop=True，循环必须终止
- 单次超时                  → 超时如实回报，不伪造结果
- 重复调用拒绝              → 同名同参再次调用直接报错，防止原地打转
- 写操作两阶段              → prepare 只生成待确认记录，confirm 才落库
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.agents import mcp_client, tools
from app.agents.context import RunContext, ToolCallRecord
from app.agents.tool_specs import ToolSpec, get_spec, specs_for_skill
from app.core.database import SessionLocal
from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.agent import AgentPendingAction
from app.models.system import User


class ToolBusy(Exception):
    """没有空闲执行槽位：拒绝新调用，而不是无限排队把线程拖死。"""


class CircuitOpen(Exception):
    """连续失败后短路，快速失败避免把慢查询堆到数据库上。"""


# 工具执行的隔离层：
# - 固定大小线程池，避免每次调用新建/销毁线程；
# - 信号量做「队列上限」，槽位占满直接拒绝，不排队；
# - 熔断器在连续超时/异常后短暂短路。
_TOOL_POOL: ThreadPoolExecutor | None = None
_TOOL_SLOTS: threading.BoundedSemaphore | None = None
_POOL_LOCK = threading.Lock()

_CIRCUIT_LOCK = threading.Lock()
_CIRCUIT = {"failures": 0, "open_until": 0.0}


def _pool() -> tuple[ThreadPoolExecutor, threading.BoundedSemaphore]:
    global _TOOL_POOL, _TOOL_SLOTS
    with _POOL_LOCK:
        if _TOOL_POOL is None:
            _TOOL_POOL = ThreadPoolExecutor(
                max_workers=settings.tool_max_workers,
                thread_name_prefix="tool-call",
            )
            _TOOL_SLOTS = threading.BoundedSemaphore(settings.tool_max_workers)
        assert _TOOL_SLOTS is not None
        return _TOOL_POOL, _TOOL_SLOTS


def _circuit_wait_seconds() -> float:
    with _CIRCUIT_LOCK:
        return max(0.0, _CIRCUIT["open_until"] - time.monotonic())


def _circuit_record(ok: bool) -> None:
    with _CIRCUIT_LOCK:
        if ok:
            _CIRCUIT["failures"] = 0
            _CIRCUIT["open_until"] = 0.0
            return
        _CIRCUIT["failures"] += 1
        if _CIRCUIT["failures"] >= settings.tool_circuit_threshold:
            _CIRCUIT["open_until"] = time.monotonic() + settings.tool_circuit_reset_seconds
            _CIRCUIT["failures"] = 0


def reset_tool_runtime() -> None:
    """测试用：清空熔断状态。"""
    with _CIRCUIT_LOCK:
        _CIRCUIT["failures"] = 0
        _CIRCUIT["open_until"] = 0.0


def _apply_session_guards(session: Session) -> None:
    """给工作线程自己的 Session 加数据库级超时。

    MySQL 的 max_execution_time 单位毫秒、只对 SELECT 生效，正好覆盖只读工具；
    写入都在用户确认阶段同步执行，不经过线程池。
    """
    try:
        dialect = session.get_bind().dialect.name
    except Exception:  # pragma: no cover - 绑定异常时不影响工具本身
        return
    if dialect != "mysql":
        return
    try:
        session.execute(text(f"SET SESSION max_execution_time = {int(settings.tool_sql_timeout_ms)}"))
        session.execute(text("SET SESSION innodb_lock_wait_timeout = 5"))
    except Exception:  # pragma: no cover
        session.rollback()


def _invoke_isolated(handler: Callable[..., dict[str, Any]], user_id: int, args: dict[str, Any]) -> dict[str, Any]:
    """在工作线程里用**独立 Session** 执行工具。

    原先把调用方的 Session 直接传进线程池：超时后调用方继续用这个 Session，
    被放弃的线程也在用它——而 SQLAlchemy Session 不是线程安全的，
    两边同时访问会污染事务状态。现在每个工作线程自己开、自己关。
    """
    session = SessionLocal()
    try:
        _apply_session_guards(session)
        user = session.get(User, user_id)
        if user is None:
            raise AppError("TOOL_USER_MISSING", "执行账号不存在或已停用", 401)
        return handler(session, user, args)
    finally:
        session.close()


@dataclass
class CallOutcome:
    name: str
    ok: bool
    summary: str
    data: Any = None
    evidence: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error_code: str | None = None
    pending_token: str | None = None
    latency_ms: int = 0
    stop: bool = False
    stop_reason: str | None = None

    def as_observation(self) -> str:
        """喂回模型的观察文本，控制长度避免撑爆上下文。"""
        if not self.ok:
            return f"工具 {self.name} 调用失败：{self.error_code} {self.summary}"
        payload = {
            "ok": True,
            "summary": self.summary,
            "data": self.data,
            "warnings": self.warnings,
        }
        if self.pending_token:
            payload["pending_confirmation"] = {
                "token": self.pending_token,
                "note": "该操作会改动数据，已生成待确认记录，必须提示用户确认后才生效",
            }
        return json.dumps(payload, ensure_ascii=False, default=str)[:3500]


class ToolGateway:
    def __init__(
        self,
        ctx: RunContext,
        *,
        agent_name: str,
        skill: str | None = None,
        allowed: set[str] | None = None,
    ) -> None:
        self.ctx = ctx
        self.db: Session = ctx.db
        self.user: User = ctx.user
        self.agent_name = agent_name
        self.skill = skill
        self.allowed = allowed
        self._seen: dict[str, int] = {}
        self.denied: list[dict[str, Any]] = []

    # -- 工具清单 --------------------------------------------------------
    def specs(self) -> list[ToolSpec]:
        items = specs_for_skill(self.skill)
        if self.allowed is not None:
            items = [s for s in items if s.name in self.allowed]
        return items

    def schemas(self) -> list[dict[str, Any]]:
        return [s.tool_schema() for s in self.specs()]

    def tool_names(self) -> list[str]:
        return [s.name for s in self.specs()]

    # -- 调用 ------------------------------------------------------------
    def call(self, name: str, arguments: dict[str, Any] | None) -> CallOutcome:
        started = time.perf_counter()
        args = arguments or {}

        if self.ctx.tool_calls >= self.ctx.max_tool_calls:
            return self._fail(
                name,
                "TOOL_BUDGET_EXCEEDED",
                f"已达到工具调用上限 {self.ctx.max_tool_calls} 次，停止执行",
                stop=True,
                stop_reason="max_tool_calls",
                latency=started,
            )
        if self.ctx.timed_out:
            return self._fail(
                name,
                "AGENT_TIMEOUT",
                "总耗时超过限制，停止执行",
                stop=True,
                stop_reason="timeout",
                latency=started,
            )

        spec = get_spec(name)
        if spec is None or spec not in self.specs():
            self.denied.append({"tool": name, "reason": "not_allowed"})
            return self._fail(
                name,
                "TOOL_NOT_ALLOWED",
                f"当前智能体无权调用工具 {name}",
                latency=started,
            )

        if self.user.role not in spec.roles:
            self.denied.append({"tool": name, "reason": "role"})
            return self._fail(
                name,
                "TOOL_FORBIDDEN_ROLE",
                f"当前账号角色 {self.user.role} 无权调用 {name}",
                latency=started,
            )

        normalized, missing, type_error = self._validate(spec, args)
        if missing:
            return self._fail(
                name,
                "TOOL_BAD_PARAMS",
                f"缺少必填参数：{', '.join(missing)}",
                data={"missing": missing, "required": list(spec.required)},
                latency=started,
            )
        if type_error:
            return self._fail(name, "TOOL_BAD_PARAMS", type_error, latency=started)

        signature = f"{name}:{json.dumps(normalized, sort_keys=True, ensure_ascii=False, default=str)}"
        if signature in self._seen:
            return self._fail(
                name,
                "TOOL_DUPLICATE_CALL",
                "相同参数的调用已执行过，请改用其他参数或直接基于已有结果作答",
                latency=started,
            )
        self._seen[signature] = 1
        self.ctx.tool_calls += 1

        try:
            if spec.kind == "write":
                outcome = self._prepare_write(spec, normalized)
            elif spec.kind == "mcp":
                outcome = self._call_mcp(spec, normalized)
            else:
                outcome = self._call_local(spec, normalized)
        except AppError as exc:
            outcome = self._fail(name, exc.code, exc.message, data=exc.details, latency=started)
        except CircuitOpen as exc:
            outcome = self._fail(name, "TOOL_CIRCUIT_OPEN", str(exc), latency=started)
        except ToolBusy as exc:
            outcome = self._fail(name, "TOOL_BUSY", str(exc), latency=started)
        except FutureTimeout:
            outcome = self._fail(
                name,
                "TOOL_TIMEOUT",
                f"工具执行超过 {settings.tool_timeout_seconds}s，未取得结果",
                latency=started,
            )
        except Exception as exc:  # 兜底：任何异常都要如实回报，不能伪装成功
            outcome = self._fail(
                name,
                "TOOL_ERROR",
                f"工具执行异常：{type(exc).__name__}: {str(exc)[:150]}",
                latency=started,
            )

        outcome.latency_ms = int((time.perf_counter() - started) * 1000)
        self.ctx.observe(
            ToolCallRecord(
                tool_name=name,
                arguments=normalized,
                ok=outcome.ok,
                result=outcome.data,
                error_code=outcome.error_code,
                latency_ms=outcome.latency_ms,
            )
        )
        status = "ok" if outcome.ok else "error"
        if outcome.pending_token:
            status = "pending"
        self.ctx.record_step(
            agent_name=self.agent_name,
            decision=None,
            tool_name=name,
            arguments=normalized,
            status=status,
            result_summary=outcome.summary,
            evidence_refs=outcome.evidence,
            error_code=outcome.error_code,
            latency_ms=outcome.latency_ms,
        )
        self.db.commit()
        return outcome

    # -- 参数校验 --------------------------------------------------------
    def _validate(
        self, spec: ToolSpec, args: dict[str, Any]
    ) -> tuple[dict[str, Any], list[str], str | None]:
        normalized: dict[str, Any] = {}
        missing = [key for key in spec.required if args.get(key) in (None, "", [])]
        for key, value in args.items():
            if value is None:
                continue
            declared = spec.properties.get(key, {}).get("type")
            try:
                if declared == "integer":
                    normalized[key] = int(value)
                elif declared == "number":
                    normalized[key] = float(value)
                elif declared == "boolean":
                    normalized[key] = value if isinstance(value, bool) else str(value).lower() in {"1", "true", "yes"}
                elif declared == "array":
                    if not isinstance(value, list):
                        return normalized, missing, f"参数 {key} 应为数组"
                    normalized[key] = value
                else:
                    normalized[key] = str(value)
            except (TypeError, ValueError):
                return normalized, missing, f"参数 {key} 类型应为 {declared}"
        return normalized, missing, None

    # -- 执行分支 --------------------------------------------------------
    def _call_local(self, spec: ToolSpec, args: dict[str, Any]) -> CallOutcome:
        handler = tools.READERS.get(spec.name) or tools.EXECUTORS.get(spec.name)
        if handler is None:
            raise AppError("TOOL_NOT_IMPLEMENTED", f"工具 {spec.name} 尚未实现", 500)
        result = self._run_with_timeout(_invoke_isolated, handler, self.user.id, args)
        return CallOutcome(
            name=spec.name,
            ok=True,
            summary=result.get("summary", ""),
            data=result.get("data"),
            evidence=result.get("evidence") or [],
            warnings=result.get("warnings") or [],
        )

    def _call_mcp(self, spec: ToolSpec, args: dict[str, Any]) -> CallOutcome:
        payload = mcp_client.call_tool(spec.name, args, timeout=settings.tool_timeout_seconds)
        data = payload.get("data")
        if data is None:
            # 空返回视为工具异常，不能当成“查无结果”糊弄过去
            raise AppError("MCP_EMPTY_RESULT", f"MCP 工具 {spec.name} 未返回结果", 502)
        summary = _mcp_summary(spec.name, data)
        return CallOutcome(
            name=spec.name,
            ok=True,
            summary=summary,
            data=data,
            evidence=[f"mcp:{spec.name}"],
        )

    def _prepare_write(self, spec: ToolSpec, args: dict[str, Any]) -> CallOutcome:
        previewer = tools.PREVIEWERS.get(spec.name)
        if previewer is None:
            # 非破坏性写（如导出台账）直接执行
            executor = tools.EXECUTORS[spec.name]
            result = self._run_with_timeout(_invoke_isolated, executor, self.user.id, args)
            return CallOutcome(
                name=spec.name,
                ok=True,
                summary=result.get("summary", ""),
                data=result.get("data"),
                evidence=result.get("evidence") or [],
                warnings=result.get("warnings") or [],
            )
        preview = self._run_with_timeout(_invoke_isolated, previewer, self.user.id, args)
        token = uuid.uuid4().hex
        action = AgentPendingAction(
            token=token,
            run_id=self.ctx.run.id,
            user_id=self.user.id,
            tool_name=spec.name,
            action_type=preview.get("action_type") or spec.name,
            target_type=preview.get("target_type") or "unknown",
            target_id=str(preview.get("target_id") or ""),
            payload_json=args,
            preview_json=preview.get("preview") or {},
            undo_json=preview.get("undo") or {},
            status="pending",
            expires_at=datetime.utcnow() + timedelta(minutes=30),
        )
        self.db.add(action)
        self.db.commit()
        return CallOutcome(
            name=spec.name,
            ok=True,
            summary="已生成待确认操作，需用户确认后才会写入",
            data={"preview": preview.get("preview"), "token": token},
            warnings=preview.get("warnings") or [],
            pending_token=token,
        )

    def _run_with_timeout(self, fn: Callable[..., Any], *fn_args: Any) -> dict[str, Any]:
        """在隔离线程池里执行工具，超时立即返回。

        三点约束：
        1. 不能用 `with ThreadPoolExecutor()`——退出 with 会 shutdown(wait=True)，
           超时后调用方又被拖回去等慢任务；
        2. 槽位用信号量限流，占满时立刻抛 ToolBusy，任务不排队；
        3. 超时/异常计入熔断，连续多次失败后短路一段时间，保护数据库。
        """
        wait = _circuit_wait_seconds()
        if wait > 0:
            raise CircuitOpen(f"工具服务连续失败已熔断，请 {wait:.0f}s 后重试")

        pool, slots = _pool()
        if not slots.acquire(blocking=False):
            raise ToolBusy("工具执行并发已满，请稍后重试")

        try:
            future = pool.submit(fn, *fn_args)
        except RuntimeError as exc:  # 池已关闭（进程退出中）
            slots.release()
            raise CircuitOpen("工具执行线程池已关闭") from exc
        future.add_done_callback(lambda _f: slots.release())

        try:
            result = future.result(timeout=settings.tool_timeout_seconds)
        except FutureTimeout:
            # cancel() 只能拦住还没开始的任务；已在跑的线程会自己跑完，
            # 但它用的是独立 Session，不会影响调用方这条事务
            future.cancel()
            _circuit_record(False)
            raise
        except AppError:
            # 业务校验类错误说明链路是通的，不参与熔断计数
            raise
        except Exception:
            _circuit_record(False)
            raise
        _circuit_record(True)
        return result

    def _fail(
        self,
        name: str,
        code: str,
        message: str,
        *,
        data: Any = None,
        stop: bool = False,
        stop_reason: str | None = None,
        latency: float | None = None,
    ) -> CallOutcome:
        latency_ms = int((time.perf_counter() - latency) * 1000) if latency else 0
        self.ctx.record_step(
            agent_name=self.agent_name,
            decision=None,
            tool_name=name,
            arguments={},
            status="denied" if code.startswith("TOOL_NOT") or code.startswith("TOOL_FORBIDDEN") else "error",
            result_summary=message,
            error_code=code,
            latency_ms=latency_ms,
        )
        self.db.commit()
        return CallOutcome(
            name=name,
            ok=False,
            summary=message,
            data=data,
            error_code=code,
            latency_ms=latency_ms,
            stop=stop,
            stop_reason=stop_reason,
        )


def _mcp_summary(name: str, data: dict[str, Any]) -> str:
    if name == "query_residue_statistics":
        if not data.get("total"):
            return f"{data.get('month')} 没有检测记录"
        return (
            f"{data.get('month')} 检测 {data['total']} 条，合格 {data['passed']} 条，"
            f"超标 {data['failed']} 条，合格率 {data.get('pass_rate')}%"
        )
    if name == "query_lot_snapshot" and data.get("found"):
        return f"批次 {data.get('lot_no')} 状态 {data.get('status')}，门禁 {data.get('gate_status')}"
    if name == "read_sop_document":
        return f"已读取 {data.get('title')}" if data.get("found") else "未找到该制度文档"
    if name == "list_pesticide_registrations":
        return f"共 {data.get('count')} 份农药登记证"
    return "MCP 工具返回结果"


def execute_pending(db: Session, user: User, action: AgentPendingAction) -> dict[str, Any]:
    """用户确认后执行写操作。"""
    executor = tools.EXECUTORS.get(action.tool_name)
    if executor is None:
        raise AppError("TOOL_NOT_IMPLEMENTED", f"工具 {action.tool_name} 无法执行", 500)
    result = executor(db, user, action.payload_json or {})
    action.status = "executed"
    action.executed_at = datetime.utcnow()
    action.executed_by = user.username
    action.undo_json = {**(action.undo_json or {}), **(result.get("undo") or {})}
    db.commit()
    return result


def undo_pending(db: Session, user: User, action: AgentPendingAction) -> dict[str, Any]:
    result = tools.undo(action.undo_json or {}, db, user)
    action.status = "undone"
    action.undone_at = datetime.utcnow()
    db.commit()
    return result


__all__ = ["CallOutcome", "ToolGateway", "execute_pending", "undo_pending"]
