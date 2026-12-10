"""统一日志配置：一个入口、三份输出、一条 request_id 贯穿。

取舍说明：
- 只用标准库 logging，不引入 loguru。少一个依赖，格式和轮转行为都可预期，
  答辩时也讲得清「为什么用标准库」。
- 文件 + 控制台双通道。本地开发看终端，容器部署看 docker logs，事后追查看文件。
- 写盘失败不能影响业务：关掉 logging.raiseExceptions，handler 出错时静默降级。
- uvicorn 自带的 access 日志被关掉，改用我们的中间件（能带用户身份和耗时）；
  uvicorn.error 保留并嫁接到 root，这样启动/关闭日志也会进 app.log。
"""

from __future__ import annotations

import logging
import logging.handlers
import sys

from app.core.request_context import current_request_id
from app.core.settings import settings

LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | req=%(request_id)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_HANDLER_FLAG = "_harvest_log_handler"
_configured = False


class RequestIdFilter(logging.Filter):
    """给每条记录补上 request_id；不在请求上下文里（如定时任务）落到 "-"。"""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = current_request_id()
        return True


def get_log_dir():
    return settings.resolve_path(settings.log_dir)


def setup_logging() -> None:
    global _configured
    root = logging.getLogger()
    if _configured or any(
        getattr(handler, _HANDLER_FLAG, False) for handler in root.handlers
    ):
        return

    log_dir = get_log_dir()
    log_dir.mkdir(parents=True, exist_ok=True)

    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    root.setLevel(level)

    formatter = logging.Formatter(LOG_FORMAT, DATE_FORMAT)
    rid_filter = RequestIdFilter()

    handlers: list[logging.Handler] = []
    if settings.log_console:
        handlers.append(logging.StreamHandler(sys.stdout))

    app_handler = logging.handlers.TimedRotatingFileHandler(
        log_dir / "app.log",
        when="midnight",
        backupCount=max(settings.log_retention_days, 1),
        encoding="utf-8",
        delay=False,
    )
    handlers.append(app_handler)

    error_handler = logging.handlers.RotatingFileHandler(
        log_dir / "error.log",
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
        delay=False,
    )
    error_handler.setLevel(logging.ERROR)
    handlers.append(error_handler)

    for handler in handlers:
        handler.setFormatter(formatter)
        handler.addFilter(rid_filter)
        setattr(handler, _HANDLER_FLAG, True)
        root.addHandler(handler)

    # 写盘异常（磁盘满、权限不足）时不要让业务请求跟着 500
    logging.raiseExceptions = False

    _absorb_uvicorn_logs(level)
    logging.getLogger("app.access").setLevel(level)
    _configured = True


def _absorb_uvicorn_logs(level: int) -> None:
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
        uvicorn_logger.setLevel(level)

    # 访问日志由 RequestContextMiddleware 负责，避免一条请求记两遍
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False
    access.disabled = True

    for name in ("sqlalchemy.engine", "httpx", "httpx2", "httpcore", "urllib3", "watchfiles"):
        logging.getLogger(name).setLevel(logging.WARNING)
