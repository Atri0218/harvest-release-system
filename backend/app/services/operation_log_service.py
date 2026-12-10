"""用户行为日志：采集判定、动作解析、异步批量落库。

三条硬约束：
1. 不阻塞请求。入队失败或队列满时写降级文件，绝不抛异常给业务。
2. 不复用请求的 Session。请求结束时那个 Session 可能已回滚或关闭，
   后台 consumer 自己开 SessionLocal。
3. 数据库挂了也不能丢。批量写失败时整批追加到 logs/operation_fallback.jsonl。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any
from urllib.parse import parse_qsl

from starlette.requests import Request

from app.core.logging import get_log_dir
from app.core.masking import mask_mapping, mask_query_string
from app.core.request_context import current_request_id, current_user_context
from app.core.settings import settings
from app.models.mixins import utcnow
from app.models.system import OperationLog

logger = logging.getLogger("app.operation")

_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# GET 只记录「读了什么值得追溯」的接口，其余交给文件日志，避免把库刷大
_KEY_READ_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"^/api/v1/operations/exports/",
        r"^/api/v1/operations/(certificates|tests|audit-logs)$",
        r"^/api/v1/assistant/runs/\d+$",
        r"^/api/v1/agent-runs/\d+$",
        r"^/api/v1/knowledge/documents/\d+/chunks$",
        r"^/api/v1/chat/conversations/\d+$",
    )
)

# 这些路径不产生行为日志：健康检查、文档、以及日志查询自身（否则读日志会写日志）
_SKIP_PREFIXES = (
    "/health",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/api/v1/system/logs",
)

# 高频业务动作用语义化别名，避免出现 lots.checks 这种机器味
_ACTION_ALIASES: dict[tuple[str, str], str] = {
    ("POST", "/auth/login"): "auth.login",
    ("POST", "/auth/logout"): "auth.logout",
    ("POST", "/lots"): "lot.create",
    ("POST", "/lots/{lot_id}/checks"): "lot.check",
    ("POST", "/lots/{lot_id}/decisions"): "lot.decide",
    ("POST", "/lots/{lot_id}/tests"): "lot.add_test",
    ("POST", "/lots/{lot_id}/test-reports"): "lot.add_test_report",
    ("POST", "/lots/{lot_id}/test-reports/{report_id}/review"): "lot.review_test_report",
    ("POST", "/lots/{lot_id}/certificate/evaluate"): "lot.certificate_evaluate",
    ("POST", "/lots/{lot_id}/certificate/issue"): "lot.certificate_issue",
    ("POST", "/sprays"): "spray.create",
    ("POST", "/assistant/runs"): "agent.run",
    ("POST", "/knowledge/documents"): "knowledge.upload",
    ("POST", "/knowledge/ask"): "knowledge.ask",
    ("POST", "/knowledge/search"): "knowledge.search",
    ("POST", "/evaluations/cases/import-defaults"): "eval.import_cases",
    ("POST", "/evaluations/runs"): "eval.run",
    ("GET", "/operations/exports/{kind}"): "operations.export",
    ("GET", "/operations/certificates"): "operations.certificates_view",
    ("GET", "/operations/tests"): "operations.tests_view",
    ("GET", "/operations/test-reports"): "operations.test_reports_view",
    ("GET", "/operations/audit-logs"): "audit.view",
    ("GET", "/assistant/runs/{run_id}"): "agent.run_detail",
    ("GET", "/knowledge/documents/{document_id}/chunks"): "knowledge.chunks_view",
}

_METHOD_ACTIONS = {
    "POST": "create",
    "PUT": "update",
    "PATCH": "update",
    "DELETE": "delete",
    "GET": "view",
}

_queue: asyncio.Queue[dict[str, Any]] | None = None
_worker: asyncio.Task[None] | None = None
_dropped_notice_at = 0.0

def strip_prefix(path: str) -> str:
    prefix = settings.api_prefix.rstrip("/")
    if prefix and path.startswith(prefix):
        return path[len(prefix):] or "/"
    return path


def should_record(method: str, path: str) -> bool:
    if path.startswith(_SKIP_PREFIXES):
        return False
    if method.upper() in _WRITE_METHODS:
        return True
    if method.upper() != "GET":
        return False
    return any(pattern.match(path) for pattern in _KEY_READ_PATTERNS)


def resolve_action(method: str, template: str) -> str:
    """把路由模板翻译成稳定动作名。模板来自 scope["route"].path，不含查询串。"""
    method = method.upper()
    path = strip_prefix(template or "/")
    alias = _ACTION_ALIASES.get((method, path))
    if alias:
        return alias

    parts = [part for part in path.split("/") if part]
    if not parts:
        return f"http.{method.lower()}"

    resource = parts[0]
    tail = parts[-1]
    if tail.startswith("{") or tail == resource:
        action = _METHOD_ACTIONS.get(method, method.lower())
    else:
        action = tail.replace("-", "_")
    return f"{resource}.{action}"


def extract_entity(path: str) -> tuple[str | None, str | None]:
    parts = [part for part in strip_prefix(path).split("/") if part]
    if not parts:
        return None, None
    entity_type = parts[0][:40]
    for part in parts[1:]:
        if part.isdigit():
            return entity_type, part[:64]
    return entity_type, None


def classify_result(status_code: int) -> str:
    if status_code < 400:
        return "success"
    if status_code in (401, 403):
        return "denied"
    return "failed"


def _client_ip(request: Request) -> str | None:
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    client = request.client
    return (client.host if client else None)


def build_record(request: Request, status_code: int, duration_ms: float) -> dict[str, Any]:
    path = request.url.path
    route = request.scope.get("route")
    template = getattr(route, "path", None) or path
    # 登录接口没有 token，由路由把身份回填到 request.state，这里优先取
    user = getattr(request.state, "identity", None) or current_user_context()
    entity_type, entity_id = extract_entity(path)
    raw_query = request.url.query or ""
    masked_query = mask_query_string(raw_query, max_len=450)
    detail: dict[str, Any] = {}
    if raw_query:
        detail["query"] = mask_mapping(dict(parse_qsl(raw_query, keep_blank_values=True)))

    return {
        "created_at": utcnow(),
        "request_id": current_request_id()[:40],
        "user_id": user.get("user_id"),
        "username": user.get("username"),
        "role": user.get("role"),
        "action": resolve_action(request.method, template)[:60],
        "method": request.method[:10],
        "path": path[:255],
        "query": masked_query or None,
        "status_code": status_code,
        "result": classify_result(status_code),
        "duration_ms": int(duration_ms),
        "client_ip": _client_ip(request),
        "user_agent": (request.headers.get("user-agent") or "")[:255] or None,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "detail_json": detail,
    }


def _fallback_file():
    log_dir = get_log_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / "operation_fallback.jsonl"


def write_fallback(records: list[dict[str, Any]]) -> None:
    """数据库不可用时的兜底：按行追加，后续可人工补录或直接 grep。"""
    try:
        with _fallback_file().open("a", encoding="utf-8") as handle:
            for record in records:
                payload = {key: value for key, value in record.items() if key != "created_at"}
                payload["created_at"] = str(record.get("created_at") or utcnow())
                handle.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
    except Exception as exc:  # noqa: BLE001 - 兜底路径自身失败只能记日志
        logger.error("行为日志降级写入失败 err=%s", type(exc).__name__)


def write_batch(records: list[dict[str, Any]], session_factory=None) -> int:
    if not records:
        return 0
    from app.core.database import SessionLocal

    factory = session_factory or SessionLocal
    db = None
    try:
        db = factory()
        db.bulk_insert_mappings(OperationLog, records)
        db.commit()
        return len(records)
    except Exception as exc:  # noqa: BLE001 - 写库失败不能让调用方感知
        if db is not None:
            db.rollback()
        logger.warning("行为日志批量入库失败，转写文件 err=%s", type(exc).__name__)
        write_fallback(records)
        return 0
    finally:
        if db is not None:
            db.close()


def enqueue(record: dict[str, Any]) -> None:
    global _dropped_notice_at
    if not settings.operation_log_enabled:
        return
    if _queue is None:
        # 事件循环还没起（如脚本里直接调用），直接落文件
        write_fallback([record])
        return
    try:
        _queue.put_nowait(record)
    except asyncio.QueueFull:
        write_fallback([record])
        now = time.monotonic()
        if now - _dropped_notice_at > 60:
            _dropped_notice_at = now
            logger.warning("行为日志队列已满，已降级写入文件")


def record_request(request: Request, status_code: int, duration_ms: float) -> None:
    if not should_record(request.method, request.url.path):
        return
    try:
        enqueue(build_record(request, status_code, duration_ms))
    except Exception as exc:  # noqa: BLE001 - 采集成败绝不影响响应
        logger.warning("行为日志采集失败 path=%s err=%s", request.url.path, type(exc).__name__)


async def _consume() -> None:
    queue = _queue
    if queue is None:
        return
    loop = asyncio.get_running_loop()
    while True:
        first = await queue.get()
        batch = [first]
        deadline = loop.time() + settings.operation_log_flush_interval
        while len(batch) < settings.operation_log_flush_size:
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                batch.append(await asyncio.wait_for(queue.get(), remaining))
            except asyncio.TimeoutError:
                break
        await asyncio.to_thread(write_batch, batch)


def start_worker() -> None:
    global _queue, _worker
    if not settings.operation_log_enabled or _worker is not None:
        return
    _queue = asyncio.Queue(maxsize=settings.operation_log_queue_size)
    _worker = asyncio.create_task(_consume(), name="operation-log-consumer")
    logger.info("行为日志采集已启动 queue=%d", settings.operation_log_queue_size)


async def stop_worker() -> None:
    global _worker
    if _worker is not None:
        _worker.cancel()
        try:
            await _worker
        except BaseException:  # noqa: BLE001 - 取消与写入异常都在关闭路径上，统一吞掉
            pass
        _worker = None
    drained: list[dict[str, Any]] = []
    if _queue is not None:
        while not _queue.empty():
            drained.append(_queue.get_nowait())
    if drained:
        await asyncio.to_thread(write_batch, drained)
