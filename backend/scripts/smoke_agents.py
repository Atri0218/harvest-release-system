"""业务智能体回归自检：把答辩要演示的外部依赖和两条边界一次跑完。

用法（在 backend 目录下执行）：
    ./.venv/Scripts/python.exe scripts/smoke_agents.py
    ./.venv/Scripts/python.exe scripts/smoke_agents.py --skip-llm   # 只查外部服务，不调模型

检查内容：
1. MCP 工具服务：4 个只读工具可发现，SOP 原文可读
2. Dify 工作流：用固定事实真正跑一次，输出非空（不是只查配置）
3. LangSmith：一次真实运行后能拿到 trace 链接（证明上报成功）
4. 边界一：查询类任务不会被强制写入（不产生待确认、不调 create_spray_event）
5. 边界二：重新核查属于写操作，只生成待确认，不直接落库

退出码 0 表示全部通过，1 表示有失败项。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402

from app.agents import dify_client, mcp_client, tracing  # noqa: E402
from app.agents.gateway import ToolGateway  # noqa: E402
from app.agents.react_agent import run_medication_agent  # noqa: E402
from app.agents.runtime import finish_run, start_run  # noqa: E402
from app.agents.tool_specs import SKILL_LEDGER, get_spec  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.models.agent import AgentPendingAction  # noqa: E402
from app.models.business import HarvestLot  # noqa: E402
from app.models.system import User  # noqa: E402

EXPECTED_MCP_TOOLS = {
    "query_residue_statistics",
    "read_sop_document",
    "query_lot_snapshot",
    "list_pesticide_registrations",
}

DIFY_FACTS = {
    "任务": "智能体平台自检",
    "检测记录数": 12,
    "超标条数": 1,
    "超标清单": [
        {"批次": "H-20261102-001", "作物": "黄瓜", "结果": "0.08", "限量": "0.05"},
    ],
}

_CACHE: dict[str, dict] = {}


class Checker:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str]] = []

    def run(self, name: str, fn, *, skip: str | None = None) -> None:
        if skip:
            self.rows.append((name, "SKIP", skip))
            return
        try:
            detail = fn() or ""
            self.rows.append((name, "PASS", str(detail)))
        except Exception as exc:  # 自检脚本：任何异常都算失败，但要打出来
            self.rows.append((name, "FAIL", f"{type(exc).__name__}: {exc}"))

    def report(self) -> int:
        width = max(len(r[0]) for r in self.rows) + 2
        for name, status, detail in self.rows:
            mark = {"PASS": "✓", "FAIL": "✗", "SKIP": "-"}[status]
            print(f"{mark} {name.ljust(width)} {detail}")
        failed = [r for r in self.rows if r[1] == "FAIL"]
        print()
        if failed:
            print(f"未通过 {len(failed)} 项：{', '.join(r[0] for r in failed)}")
            return 1
        print("全部通过")
        return 0


def _admin(db):
    user = db.scalar(select(User).where(User.username == "admin"))
    if user is None:
        raise AssertionError("找不到 admin 账号，先执行 python -m app.seed")
    return user


def check_mcp() -> str:
    names = {t["name"] for t in mcp_client.list_tools()}
    missing = EXPECTED_MCP_TOOLS - names
    if missing:
        raise AssertionError(f"缺少工具 {sorted(missing)}，先启动 python -m mcp_server.server")
    doc = mcp_client.call_tool("read_sop_document", {"doc_id": "SOP-01"})
    if not doc or "found" not in str(doc):
        raise AssertionError("SOP-01 读取失败")
    return f"{len(names)} 个工具，SOP-01 可读"


def check_dify() -> str:
    if not dify_client.dify_available():
        raise AssertionError("Dify 未配置（检查 DIFY_ENABLED / DIFY_API_KEY）")
    focus = dify_client.build_focus(dify_client.MODE_TEST, "智能体自检")
    result = dify_client.run_workflow(focus, DIFY_FACTS, user="smoke-test", timeout=60)
    text = (result.text or "").strip()
    if len(text) < 30:
        raise AssertionError(f"工作流输出过短：{text[:60]!r}")
    return f"{len(text)} 字 / {result.elapsed_seconds:.1f}s / run={result.workflow_run_id or '-'}"


def _medication_run() -> dict:
    """跑一次真实的查询任务，供 LangSmith 与边界检查共用，避免重复调用模型。"""
    if "medication" not in _CACHE:
        db = SessionLocal()
        try:
            user = _admin(db)
            payload = run_medication_agent(db, user, "A3-03 黄瓜最近打过什么药")
            _CACHE["medication"] = payload
        finally:
            db.close()
    return _CACHE["medication"]


def check_langsmith() -> str:
    if not tracing.enabled():
        raise AssertionError("LangSmith 未启用（检查 LANGSMITH_TRACING / API_KEY）")
    payload = _medication_run()
    url = payload.get("trace_url")
    if not url:
        raise AssertionError("本次运行没有 trace_url，说明 Trace 未上报成功")
    return url


def check_query_no_write() -> str:
    payload = _medication_run()
    called = {s.get("tool_name") for s in payload.get("steps") or [] if s.get("tool_name")}
    if "create_spray_event" in called:
        raise AssertionError("查询任务调用了写工具 create_spray_event")
    if payload.get("finish_reason") == "pending_confirmation":
        raise AssertionError("查询任务被强制生成了待确认写入")
    if not payload.get("answer"):
        raise AssertionError("没有给出答复")
    return f"finish_reason={payload.get('finish_reason')}，工具={sorted(called)}"


def check_rerun_requires_confirm() -> str:
    spec = get_spec("rerun_lot_check")
    if spec is None or spec.kind != "write":
        raise AssertionError(f"rerun_lot_check 的 kind 应为 write，实际 {spec and spec.kind}")

    db = SessionLocal()
    try:
        user = _admin(db)
        lot = db.scalar(select(HarvestLot).order_by(HarvestLot.id))
        if lot is None:
            raise AssertionError("库里没有批次可测")
        run, ctx, trace = start_run(
            db,
            user,
            task="自检：重新核查必须经过待确认",
            agent_type="react",
            trace_name="smoke-rerun-guard",
            max_seconds=30,
        )
        gateway = ToolGateway(ctx, agent_name="自检", skill=SKILL_LEDGER)
        outcome = gateway.call("rerun_lot_check", {"lot_no": lot.lot_no})
        token = outcome.pending_token
        # 清理：只删自检生成的待确认记录，业务数据一个字没动
        if token:
            row = db.scalar(select(AgentPendingAction).where(AgentPendingAction.token == token))
            if row is not None:
                db.delete(row)
                db.commit()
        finish_run(
            ctx,
            trace,
            status="succeeded",
            finish_reason="smoke",
            answer=f"rerun_lot_check pending={bool(token)}",
        )
        if not token:
            raise AssertionError(
                f"未生成待确认，说明绕过了确认机制：{outcome.error_code} {outcome.summary}"
            )
        return f"{lot.lot_no} 只生成待确认（run #{run.id}），未直接落库"
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="业务智能体回归自检")
    parser.add_argument("--skip-llm", action="store_true", help="跳过需要模型与 LangSmith 的检查")
    args = parser.parse_args()
    skip = "--skip-llm 已指定" if args.skip_llm else None

    checker = Checker()
    checker.run("MCP 工具服务", check_mcp)
    checker.run("Dify 工作流", check_dify)
    checker.run("LangSmith Trace", check_langsmith, skip=skip)
    checker.run("查询任务不写库", check_query_no_write, skip=skip)
    checker.run("重新核查需确认", check_rerun_requires_confirm)
    return checker.report()


if __name__ == "__main__":
    raise SystemExit(main())
