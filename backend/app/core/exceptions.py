import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError


logger = logging.getLogger(__name__)


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


def _error_payload(code: str, message: str, details: Any | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "details": details or {}}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=_error_payload("VALIDATION_ERROR", "请求参数校验失败", exc.errors()),
        )

    @app.exception_handler(IntegrityError)
    async def handle_integrity_error(request: Request, exc: IntegrityError) -> JSONResponse:
        logger.warning(
            "数据完整性冲突 path=%s err=%s", request.url.path, type(exc).__name__
        )
        return JSONResponse(
            status_code=409,
            content=_error_payload("DATA_CONFLICT", "数据已存在或违反唯一约束"),
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_database_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.exception("数据库操作失败 path=%s", request.url.path, exc_info=exc)
        return JSONResponse(
            status_code=500,
            content=_error_payload("DATABASE_ERROR", "数据库操作失败"),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # 正常情况下请求上下文中间件会先兜住异常并返回带 request_id 的 500，
        # 这个 handler 是给中间件之外的调用路径（如直接调用 app）兜底用的
        logger.exception(
            "未捕获异常 path=%s type=%s", request.url.path, type(exc).__name__
        )
        return JSONResponse(
            status_code=500,
            content=_error_payload("INTERNAL_ERROR", "服务内部错误"),
        )
