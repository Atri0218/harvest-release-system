"""MCP 客户端：Agent 作为 Client 连接独立的 MCP 工具服务。

调用链：Agent → 工具网关 → 本模块 → HTTP(Streamable) → mcp_server 进程 → 数据库
工具实现不在 Agent 进程内，符合「新工具以 MCP 服务形式部署」的要求。
"""

from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.core.exceptions import AppError
from app.core.settings import settings

# 本机配置了 HTTP_PROXY，默认会劫持 127.0.0.1，必须显式关闭代理
_NO_PROXY = {"trust_env": False}


def _run_sync(coro: Any, *, timeout: float) -> Any:
    """在同步上下文里跑协程；若已处于事件循环中则改用独立线程。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(asyncio.wait_for(coro, timeout=timeout))
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(lambda: asyncio.run(asyncio.wait_for(coro, timeout=timeout)))
        return future.result(timeout=timeout + 2)


async def _list_tools(url: str) -> list[dict[str, Any]]:
    client = httpx2.AsyncClient(timeout=15.0, **_NO_PROXY)
    try:
        async with streamable_http_client(url, http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.list_tools()
                return [
                    {
                        "name": tool.name,
                        "description": tool.description or "",
                        "input_schema": getattr(tool, "input_schema", None)
                        or getattr(tool, "inputSchema", None)
                        or {},
                    }
                    for tool in result.tools
                ]
    finally:
        await client.aclose()


async def _call_tool(
    url: str, name: str, arguments: dict[str, Any], timeout: float
) -> dict[str, Any]:
    client = httpx2.AsyncClient(timeout=timeout + 5, **_NO_PROXY)
    try:
        async with streamable_http_client(url, http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(name, arguments, read_timeout_seconds=timeout)
                texts = [
                    getattr(item, "text", "")
                    for item in (result.content or [])
                    if getattr(item, "type", "") == "text"
                ]
                payload = "\n".join(t for t in texts if t)
                if getattr(result, "isError", False):
                    raise AppError(
                        "MCP_TOOL_ERROR",
                        f"MCP 工具 {name} 执行失败",
                        502,
                        {"detail": payload[:300]},
                    )
                try:
                    return {"ok": True, "data": json.loads(payload), "raw": payload}
                except json.JSONDecodeError:
                    return {"ok": True, "data": None, "raw": payload}
    finally:
        await client.aclose()


def server_ready() -> bool:
    return settings.mcp_enabled and bool(settings.mcp_server_url)


def list_tools() -> list[dict[str, Any]]:
    if not server_ready():
        raise AppError("MCP_DISABLED", "MCP 工具服务未启用", 503)
    try:
        return _run_sync(_list_tools(settings.mcp_server_url), timeout=settings.mcp_timeout_seconds)
    except AppError:
        raise
    except Exception as exc:  # 连接失败/超时统一收敛
        raise AppError(
            "MCP_UNAVAILABLE",
            "MCP 工具服务不可用",
            502,
            {"url": settings.mcp_server_url, "reason": f"{type(exc).__name__}: {exc}"[:200]},
        ) from exc


def call_tool(name: str, arguments: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any]:
    if not server_ready():
        raise AppError("MCP_DISABLED", "MCP 工具服务未启用", 503)
    limit = timeout or settings.mcp_timeout_seconds
    try:
        return _run_sync(
            _call_tool(settings.mcp_server_url, name, arguments, limit), timeout=limit + 3
        )
    except AppError:
        raise
    except Exception as exc:
        raise AppError(
            "MCP_UNAVAILABLE",
            "MCP 工具服务不可用",
            502,
            {"tool": name, "reason": f"{type(exc).__name__}: {exc}"[:200]},
        ) from exc


__all__ = ["call_tool", "list_tools", "server_ready"]
