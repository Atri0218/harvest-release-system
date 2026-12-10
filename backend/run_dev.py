import socket
import subprocess
import sys
import time
from pathlib import Path

import uvicorn


BACKEND_DIR = Path(__file__).resolve().parent
MYSQL_EXE = Path(r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe")
MYSQL_DATA = BACKEND_DIR / "data" / "mysql"
MYSQL_PORT = 3307


def port_is_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def ensure_mysql() -> None:
    if port_is_open(MYSQL_PORT):
        return
    if not MYSQL_EXE.exists():
        raise RuntimeError(f"MySQL executable not found: {MYSQL_EXE}")
    if not MYSQL_DATA.exists():
        raise RuntimeError(
            f"Local MySQL data directory not found: {MYSQL_DATA}. "
            "Initialize it or configure DATABASE_URL for an existing MySQL server."
        )
    log_path = BACKEND_DIR / "data" / "mysql-error.log"
    subprocess.Popen(
        [
            str(MYSQL_EXE),
            "--no-defaults",
            "--basedir=C:\\Program Files\\MySQL\\MySQL Server 8.0",
            f"--datadir={MYSQL_DATA}",
            f"--port={MYSQL_PORT}",
            "--bind-address=127.0.0.1",
            "--mysqlx=OFF",
            f"--log-error={log_path}",
        ],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    for _ in range(40):
        if port_is_open(MYSQL_PORT):
            return
        time.sleep(0.5)
    raise RuntimeError(f"MySQL did not start on port {MYSQL_PORT}; see {log_path}")


def use_bundled_mysql() -> bool:
    """只有 DATABASE_URL 指向本项目自带的 3307 实例时，才需要拉起 mysqld。

    连系统常驻的 3306 时（.env 里已切过去），这个函数返回 False，
    避免每次启动都去空等一个用不到的实例。
    """
    from urllib.parse import urlparse

    try:
        from app.core.settings import settings

        return urlparse(settings.database_url).port == MYSQL_PORT
    except Exception:
        # 解析失败时退回老行为，宁可多起一个也不让服务起不来
        return True


def main() -> None:
    if use_bundled_mysql():
        ensure_mysql()
    else:
        print(f"[run_dev] DATABASE_URL 未指向 {MYSQL_PORT}，跳过内置 MySQL 启动")
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "app.seed"],
        cwd=BACKEND_DIR,
        check=True,
    )
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=8011,
        reload=True,
        reload_dirs=[str(BACKEND_DIR / "app")],
    )


if __name__ == "__main__":
    main()
