import logging
import os
import asyncio
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.routers import (
    agent_platform,
    agents,
    auth,
    chat,
    dashboard,
    evaluations,
    knowledge,
    lots,
    master_data,
    operations,
    public,
    shipments,
    sprays,
    system_logs,
    users,
)
from app.core.database import Base, SessionLocal, engine
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.request_context import RequestContextMiddleware
from app.core.settings import settings
from app.models import *  # noqa: F403
from app.services.operation_log_service import start_worker, stop_worker
from app.services.operations_service import sync_alerts

# 必须在创建 app、挂中间件之前完成配置，否则 uvicorn 的默认 handler 会先接管
setup_logging()

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info(
        "应用启动 env=%s api_prefix=%s log_dir=%s mcp=%s dify=%s tracing=%s",
        settings.app_env,
        settings.api_prefix,
        settings.resolve_path(settings.log_dir),
        settings.mcp_enabled,
        settings.dify_enabled,
        settings.langsmith_tracing,
    )
    if settings.auto_create_tables:
        Base.metadata.create_all(bind=engine)
    async def alert_scheduler() -> None:
        while True:
            try:
                db = SessionLocal()
                try:
                    sync_alerts(db)
                finally:
                    db.close()
            except Exception as exc:
                logger.warning("Alert synchronization failed: %s", type(exc).__name__)
            await asyncio.sleep(600)

    alert_task = asyncio.create_task(alert_scheduler())
    start_worker()
    yield
    alert_task.cancel()
    try:
        await alert_task
    except asyncio.CancelledError:
        pass
    # 把队列里还没落库的行为日志刷出去，避免重启丢最后一批
    await stop_worker()
    logger.info("应用已关闭")


app = FastAPI(
    # 对外展示名称由 APP_NAME 统一配置，技术包名和数据库名保持稳定。
    title=settings.app_name,
    version="0.1.0",
    description="基地采收放行、知识检索与多 Agent 辅助复核系统",
    lifespan=lifespan,
)
# 先加请求上下文、后加 CORS：add_middleware 是后进先出，
# CORS 因此位于最外层，连 500 响应也能带上跨域头
app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)
register_exception_handlers(app)


@app.get("/health", tags=["系统"])
def health() -> dict[str, Any]:
    database_ok = False
    database_error: str | None = None
    try:
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
            database_ok = True
        finally:
            db.close()
    except Exception as exc:
        database_error = type(exc).__name__
        logger.warning("健康检查：数据库不可用 err=%s", database_error)
    ollama_ok = False
    try:
        response = httpx.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags", timeout=3)
        ollama_ok = response.is_success
        if not ollama_ok:
            logger.warning("健康检查：Ollama 返回 %s", response.status_code)
    except Exception as exc:
        logger.warning("健康检查：Ollama 不可达 err=%s", type(exc).__name__)
    return {
        "status": "ok" if database_ok and ollama_ok else "degraded",
        "components": {
            "database": {
                "ok": database_ok,
                "engine": "mysql",
                "error": database_error,
            },
            "ollama": {
                "ok": ollama_ok,
                "embedding_model": settings.ollama_embed_model,
                "base_url": settings.ollama_base_url,
            },
            "chat_model": {
                "configured": bool(os.getenv(settings.chat_api_key_env)),
                "model": settings.chat_model,
                "base_url": settings.chat_base_url,
            },
        },
    }


app.include_router(auth.router, prefix=settings.api_prefix)
app.include_router(dashboard.router, prefix=settings.api_prefix)
app.include_router(lots.router, prefix=settings.api_prefix)
app.include_router(master_data.router, prefix=settings.api_prefix)
app.include_router(sprays.router, prefix=settings.api_prefix)
app.include_router(knowledge.router, prefix=settings.api_prefix)
app.include_router(evaluations.router, prefix=settings.api_prefix)
app.include_router(agents.router, prefix=settings.api_prefix)
app.include_router(agent_platform.router, prefix=settings.api_prefix)
app.include_router(chat.router, prefix=settings.api_prefix)
app.include_router(operations.router, prefix=settings.api_prefix)
app.include_router(shipments.router, prefix=settings.api_prefix)
app.include_router(users.router, prefix=settings.api_prefix)
app.include_router(system_logs.router, prefix=settings.api_prefix)
app.include_router(public.router, prefix=settings.api_prefix)
