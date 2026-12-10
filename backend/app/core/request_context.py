"""请求上下文：为每个请求生成 request_id，并随日志、响应头一起传递。

设计要点：
- request_id 用 contextvar 存，异步任务与线程池里都能取到（contextvars 在
  asyncio.to_thread / run_in_executor 中的传播由 Python 3.9+ 保证）
- 只从 JWT 里解出 user_id / role，不查库：这是每个请求都要跑的中间件，
  多一次 SQL 就是给所有接口加一次数据库往返
- 中间件自己吞掉未捕获异常并返回 500，保证 5xx 响应也带上 X-Request-ID，
  方便前端把它抄给运维、直接 grep 日志
"""

from __future__ import annotations

import contextvars
import logging
import re
import time
import uuid
from typing import Any

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.security import decode_access_token
from app.core.settings import settings

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id", default="-"
)
request_user_var: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar(
    "request_user", default={}
)

_access_logger = logging.getLogger("app.access")

# 健康检查与文档页不产生访问日志，否则每分钟几十条噪音
_SKIP_PATHS = frozenset(
    {
        "/health",
        "/favicon.ico",
        "/openapi.json",
        "/docs",
        "/docs/oauth2-redirect",
        "/redoc",
    }
)


def current_request_id() -> str:
    return request_id_var.get()


def current_user_context() -> dict[str, Any]:
    return request_user_var.get()


def bind_user_identity(
    request: Request,
    *,
    user_id: int | None,
    username: str | None,
    role: str | None,
) -> None:
    """在路由内部回填身份，供中间件记录行为日志。

    登录接口本身没有 Authorization 头，中间件从 JWT 解不出人；由路由在
    鉴权成功后调用本函数，中间件在 call_next 返回后即可读到身份。
    """
    identity = {"user_id": user_id, "username": username, "role": role}
    request.state.identity = identity
    request_user_var.set(identity)


def _new_request_id() -> str:
    return uuid.uuid4().hex[:16]


# 只接受字母数字、下划线、短横线，长度上限 40：既能接住 nginx 的 $request_id，
# 也挡掉把换行、控制字符塞进日志的行为
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def _parse_user(request: Request) -> dict[str, Any]:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return {}
    try:
        payload = decode_access_token(header[7:].strip())
        user_id = int(payload["sub"])
    except (HTTPException, KeyError, ValueError, TypeError):
        return {}
    return {
        "user_id": user_id,
        "role": payload.get("role"),
        "username": payload.get("username"),
    }


def _client_ip(request: Request) -> str:
    # 只有明确配置了反向代理才信 X-Forwarded-For，否则客户端可以随意伪造
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    client = request.client
    return (client.host if client else "-")[:64]


def _user_label() -> str:
    user = request_user_var.get()
    if not user:
        return "anon"
    return f"{user.get('user_id')}:{user.get('role')}"


def _log_access(request: Request, status_code: int, duration_ms: float) -> None:
    path = request.url.path
    if path in _SKIP_PATHS:
        return
    args = (
        request.method,
        path,
        status_code,
        duration_ms,
        _user_label(),
        _client_ip(request),
    )
    if status_code >= 500:
        _access_logger.error("access %s %s -> %d %.0fms user=%s ip=%s", *args)
    elif status_code >= 400:
        _access_logger.warning("access %s %s -> %d %.0fms user=%s ip=%s", *args)
    elif duration_ms >= settings.log_slow_request_ms:
        _access_logger.warning("slow %s %s -> %d %.0fms user=%s ip=%s", *args)
    else:
        _access_logger.info("access %s %s -> %d %.0fms user=%s ip=%s", *args)


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        raw = request.headers.get("x-request-id", "").strip()
        request_id = raw if _VALID_REQUEST_ID.match(raw) else _new_request_id()
        request_id_token = request_id_var.set(request_id)
        user_token = request_user_var.set(_parse_user(request))
        started = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception:
                duration_ms = (time.perf_counter() - started) * 1000
                _access_logger.exception(
                    "access %s %s -> 500 %.0fms user=%s ip=%s unhandled",
                    request.method,
                    request.url.path,
                    duration_ms,
                    _user_label(),
                    _client_ip(request),
                )
                _record(request, 500, duration_ms)
                # 这里直接把异常转成响应，5xx 也能带 request_id 回前端
                return _server_error(request_id)
            duration_ms = (time.perf_counter() - started) * 1000
            _log_access(request, response.status_code, duration_ms)
            _record(request, response.status_code, duration_ms)
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            request_id_var.reset(request_id_token)
            request_user_var.reset(user_token)


def _record(request: Request, status_code: int, duration_ms: float) -> None:
    # 延迟导入：行为日志服务要读本模块的 contextvar，放在模块顶部会循环导入
    from app.services.operation_log_service import record_request

    record_request(request, status_code, duration_ms)


def _server_error(request_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={
            "code": "INTERNAL_ERROR",
            "message": "服务内部错误",
            "details": {"request_id": request_id},
        },
        headers={"X-Request-ID": request_id},
    )
