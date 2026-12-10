"""业务智能体的边界回归测试。

覆盖复核提的几条硬风险，全部不依赖真实模型/网络，可以在 CI 里跑：
1. 重新核查复用了既有核查记录时，撤销**不能**删除历史核查与它的处置任务；
2. 只有本次新建的核查才允许在撤销时删除；
3. 待确认操作只能被抢占一次（双击/并发不会重复写库）；
4. 工具超时后调用方 Session 仍可用（工作线程用独立 Session）；
5. 连续失败会熔断，执行槽位占满会快速拒绝；
6. 查询/录入意图的关键词兜底。
"""

from __future__ import annotations

import time
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import date

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.agents import gateway, react_agent, tools
from app.api.routers.agent_platform import _claim
from app.core.database import Base
from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.agent import AgentPendingAction
from app.models.business import CheckRun, CorrectiveTask, CropCycle, HarvestLot, Plot, Site
from app.models.system import User
from app.services.lot_service import run_check_with_meta


@pytest.fixture()
def session_factory():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture()
def db(session_factory):
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def _seed(db: Session) -> tuple[User, HarvestLot]:
    site = Site(base_code="T-01", base_name="测试基地", status=1)
    db.add(site)
    db.flush()
    plot = Plot(base_id=site.id, plot_code="T-A01", name="测试棚", status=1)
    db.add(plot)
    db.flush()
    cycle = CropCycle(plot_id=plot.id, crop_code="CUCUMBER", crop_name="黄瓜", season="测试")
    db.add(cycle)
    db.flush()
    user = User(
        username="qc",
        display_name="质检员",
        password_hash="unused",
        role="qc",
        base_id=site.id,
        status=1,
    )
    db.add(user)
    db.flush()
    lot = HarvestLot(
        lot_no="H-T-001",
        crop_cycle_id=cycle.id,
        planned_harvest_date=date(2026, 11, 8),
        status="planned",
    )
    db.add(lot)
    db.commit()
    return user, lot


def _task_count(db: Session, check_id: int) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(CorrectiveTask)
            .where(CorrectiveTask.check_run_id == check_id)
        )
        or 0
    )


def test_rerun_reuses_same_check_when_input_unchanged(db: Session) -> None:
    """输入没变化时必须复用核查记录，这正是撤销逻辑最容易踩坑的分支。"""
    user, lot = _seed(db)
    first, created_first = run_check_with_meta(db, lot, user)
    second, created_second = run_check_with_meta(db, db.get(HarvestLot, lot.id), user)

    assert created_first is True
    assert created_second is False
    assert second.id == first.id


def test_undo_keeps_history_when_check_was_reused(db: Session) -> None:
    """复核指出的 bug：复用旧核查后撤销，不能把那条历史核查和它的处置任务删掉。"""
    user, lot = _seed(db)
    first, _ = run_check_with_meta(db, lot, user)
    tasks_before = _task_count(db, first.id)
    assert tasks_before > 0, "前置条件：该批次应生成处置任务，才能验证不会被误删"

    reused, created = run_check_with_meta(db, db.get(HarvestLot, lot.id), user)
    assert created is False

    result = tools.undo(
        {
            "kind": "revert_lot_check",
            "lot_id": lot.id,
            "check_id": reused.id,
            "created": False,
            "prev_status": "planned",
            "prev_check_id": None,
        },
        db,
        user,
    )

    assert db.get(CheckRun, first.id) is not None, "历史核查记录必须保留"
    assert _task_count(db, first.id) == tasks_before, "历史核查的处置任务必须保留"
    assert result["data"]["created_check"] is False
    refreshed = db.get(HarvestLot, lot.id)
    assert refreshed.latest_check_run_id is None
    assert refreshed.status == "planned"


def test_undo_deletes_only_check_created_by_this_run(db: Session) -> None:
    """本次新建的核查才允许删除，连带它自动生成的处置任务。"""
    user, lot = _seed(db)
    first, created = run_check_with_meta(db, lot, user)
    assert created is True
    assert _task_count(db, first.id) > 0

    result = tools.undo(
        {
            "kind": "revert_lot_check",
            "lot_id": lot.id,
            "check_id": first.id,
            "created": True,
            "prev_status": "planned",
            "prev_check_id": None,
        },
        db,
        user,
    )

    assert db.get(CheckRun, first.id) is None
    assert _task_count(db, first.id) == 0
    assert result["data"]["created_check"] is True
    assert db.get(HarvestLot, lot.id).status == "planned"


def test_undo_refuses_when_check_is_no_longer_latest(db: Session) -> None:
    """核查已被后续运行取代后，它已是历史记录，不能删。"""
    user, lot = _seed(db)
    first, _ = run_check_with_meta(db, lot, user)

    lot.planned_harvest_date = date(2026, 11, 9)  # 改变输入 → 产生新核查
    db.commit()
    second, created = run_check_with_meta(db, db.get(HarvestLot, lot.id), user)
    assert created is True and second.id != first.id

    with pytest.raises(AppError) as exc:
        tools.undo(
            {
                "kind": "revert_lot_check",
                "lot_id": lot.id,
                "check_id": first.id,
                "created": True,
                "prev_status": "planned",
                "prev_check_id": None,
            },
            db,
            user,
        )
    assert exc.value.code == "UNDO_STALE_CHECK"


def test_undo_refuses_after_release(db: Session) -> None:
    """批次已放行时撤销核查会破坏凭证链，必须拒绝。"""
    user, lot = _seed(db)
    first, _ = run_check_with_meta(db, lot, user)
    lot.status = "released"
    db.commit()

    with pytest.raises(AppError) as exc:
        tools.undo(
            {
                "kind": "revert_lot_check",
                "lot_id": lot.id,
                "check_id": first.id,
                "created": True,
                "prev_status": "planned",
                "prev_check_id": None,
            },
            db,
            user,
        )
    assert exc.value.code == "UNDO_NOT_ALLOWED"


def test_rerun_rejected_for_released_lot(db: Session) -> None:
    """已放行批次不允许重新核查，避免出现「能执行但不能撤销」的不可逆副作用。"""
    user, lot = _seed(db)
    lot.status = "released"
    db.commit()

    with pytest.raises(AppError) as exc:
        tools.preview_rerun_lot_check(db, user, {"lot_no": lot.lot_no})
    assert exc.value.code == "RERUN_NOT_ALLOWED"


def _pending(db: Session, user: User) -> AgentPendingAction:
    action = AgentPendingAction(
        token="token-claim-test",
        run_id=None,
        user_id=user.id,
        tool_name="create_spray_event",
        action_type="create_spray_event",
        target_type="harvest_lot",
        target_id="1",
        payload_json={},
        preview_json={},
        undo_json={},
        status="pending",
    )
    db.add(action)
    db.commit()
    return action


def test_pending_can_only_be_claimed_once(db: Session) -> None:
    """双击/并发时只有一个请求能从 pending 抢到执行权。"""
    user, _ = _seed(db)
    action = _pending(db, user)

    first = _claim(db, action.id, expected="pending", new_status="executing", executed_by="qc")
    db.commit()
    second = _claim(db, action.id, expected="pending", new_status="executing", executed_by="qc")
    db.commit()

    assert first is True
    assert second is False
    assert db.get(AgentPendingAction, action.id).status == "executing"


def test_undo_claim_blocks_double_undo(db: Session) -> None:
    user, _ = _seed(db)
    action = _pending(db, user)
    action.status = "executed"
    db.commit()

    first = _claim(db, action.id, expected="executed", new_status="undoing", require_not_undone=True)
    db.commit()
    second = _claim(db, action.id, expected="executed", new_status="undoing", require_not_undone=True)
    db.commit()

    assert first is True
    assert second is False


def test_tool_timeout_returns_and_leaves_caller_session_usable(
    session_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """工作线程必须用独立 Session：超时后调用方这条 Session 不能被污染。"""
    db = session_factory()
    user, _ = _seed(db)
    monkeypatch.setattr(gateway, "SessionLocal", session_factory)
    monkeypatch.setattr(settings, "tool_timeout_seconds", 1)
    gateway.reset_tool_runtime()

    def slow_handler(_session, _user, _args):
        time.sleep(2.5)
        return {"summary": "慢工具跑完了"}

    target = object.__new__(gateway.ToolGateway)
    started = time.perf_counter()
    try:
        with pytest.raises(FutureTimeout):
            target._run_with_timeout(gateway._invoke_isolated, slow_handler, user.id, {})
        elapsed = time.perf_counter() - started
        assert elapsed < 2.0, f"超时应在 1s 左右返回，实际 {elapsed:.2f}s"
        # 调用方 Session 依然能正常查询，说明没被工作线程搞坏
        assert db.scalar(select(func.count()).select_from(HarvestLot)) == 1
    finally:
        db.close()
        gateway.reset_tool_runtime()


def test_circuit_opens_after_repeated_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    gateway.reset_tool_runtime()
    monkeypatch.setattr(settings, "tool_circuit_threshold", 2)
    monkeypatch.setattr(settings, "tool_circuit_reset_seconds", 30)

    def boom() -> dict:
        raise RuntimeError("database is gone")

    target = object.__new__(gateway.ToolGateway)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            target._run_with_timeout(boom)

    with pytest.raises(gateway.CircuitOpen):
        target._run_with_timeout(boom)
    gateway.reset_tool_runtime()


def test_busy_slots_reject_instead_of_queueing() -> None:
    """槽位占满时立刻拒绝，而不是无限排队把请求一起拖到超时。"""
    gateway.reset_tool_runtime()
    _, slots = gateway._pool()
    # 把当前剩余槽位全部占满（前面的超时用例可能还有线程在收尾）
    acquired = 0
    while slots.acquire(blocking=False):
        acquired += 1
    assert acquired > 0
    try:
        target = object.__new__(gateway.ToolGateway)
        started = time.perf_counter()
        with pytest.raises(gateway.ToolBusy):
            target._run_with_timeout(lambda: {"summary": "never runs"})
        assert time.perf_counter() - started < 0.5
    finally:
        for _ in range(acquired):
            slots.release()
        gateway.reset_tool_runtime()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A3-03 黄瓜最近打过什么药", "query"),
        ("查一下 3 号棚的用药记录", "query"),
        ("昨天下午3号棚打了吡虫啉20毫升", "record"),
        ("A3-03 黄瓜棚打了吡虫啉 20ml/亩", "record"),
    ],
)
def test_fallback_intent_keeps_query_and_record_apart(text: str, expected: str) -> None:
    assert react_agent._fallback_intent(text) == expected
