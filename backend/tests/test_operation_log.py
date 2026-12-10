from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.core.masking import mask_mapping, mask_query_string
from app.models.mixins import utcnow
from app.models.system import OperationLog
from app.services import operation_log_service as svc


def _record(**overrides: object) -> dict:
    record = {
        "created_at": utcnow(),
        "request_id": "9f2c1a7b3e4d5f60",
        "user_id": 1,
        "username": "admin",
        "role": "admin",
        "action": "lot.check",
        "method": "POST",
        "path": "/api/v1/lots/12/checks",
        "query": None,
        "status_code": 200,
        "result": "success",
        "duration_ms": 18,
        "client_ip": "127.0.0.1",
        "user_agent": "pytest",
        "entity_type": "lots",
        "entity_id": "12",
        "detail_json": {},
    }
    record.update(overrides)
    return record


def test_mask_query_string_hides_credentials() -> None:
    masked = mask_query_string("username=admin&password=secret123&token=abc&page=2")
    assert "secret123" not in masked
    assert "token=abc" not in masked
    assert "username=admin" in masked
    assert "page=2" in masked


def test_mask_mapping_keeps_phone_readable() -> None:
    masked = mask_mapping({"phone": "13812345678", "name": "张三", "nested": {"pwd": "x"}})
    assert masked["phone"].startswith("138") and masked["phone"].endswith("5678")
    assert "*" in masked["phone"]
    assert masked["name"] == "张三"
    assert masked["nested"]["pwd"] == "***"


def test_should_record_covers_writes_and_key_reads() -> None:
    assert svc.should_record("POST", "/api/v1/lots") is True
    assert svc.should_record("DELETE", "/api/v1/users/3") is True
    assert svc.should_record("GET", "/api/v1/operations/exports/lots") is True
    # 普通列表查询只进文件日志，不写库
    assert svc.should_record("GET", "/api/v1/lots") is False
    # 健康检查与日志查询自身不产生行为日志，否则会自激
    assert svc.should_record("GET", "/health") is False
    assert svc.should_record("GET", "/api/v1/system/logs/tail") is False


def test_resolve_action_prefers_semantic_alias() -> None:
    assert svc.resolve_action("POST", "/api/v1/auth/login") == "auth.login"
    assert svc.resolve_action("POST", "/api/v1/lots/{lot_id}/decisions") == "lot.decide"
    assert svc.resolve_action("POST", "/api/v1/sprays") == "spray.create"
    # 未登记的路径按资源 + 尾段落生成，保证不会退化成空动作
    assert svc.resolve_action("POST", "/api/v1/lots/{lot_id}/checks") == "lot.check"
    assert svc.resolve_action("PATCH", "/api/v1/master-data/sites/{site_id}") == "master-data.update"
    # 关键读也要有可读语义，不能退化成 operations.view
    assert svc.resolve_action("GET", "/api/v1/operations/exports/{kind}") == "operations.export"


def test_extract_entity_picks_first_numeric_segment() -> None:
    assert svc.extract_entity("/api/v1/lots/12/checks") == ("lots", "12")
    assert svc.extract_entity("/api/v1/lots") == ("lots", None)
    assert svc.extract_entity("/health") == ("health", None)


def test_classify_result() -> None:
    assert svc.classify_result(200) == "success"
    assert svc.classify_result(401) == "denied"
    assert svc.classify_result(403) == "denied"
    assert svc.classify_result(500) == "failed"


def test_build_record_prefers_identity_bound_by_route() -> None:
    """登录接口没有 token，中间件解不出人，必须能读到路由回填的身份。"""
    from starlette.requests import Request

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/login",
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "scheme": "http",
    }
    request = Request(scope)
    request.state.identity = {"user_id": 7, "username": "admin", "role": "admin"}

    record = svc.build_record(request, 200, 15.0)

    assert record["username"] == "admin"
    assert record["user_id"] == 7
    assert record["role"] == "admin"
    assert record["action"] == "auth.login"


def test_write_batch_persists_records() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    inserted = svc.write_batch(
        [_record(), _record(action="lot.decide", result="denied", status_code=403)],
        session_factory=lambda: Session(engine),
    )
    assert inserted == 2

    with Session(engine) as db:
        total = db.scalar(select(func.count(OperationLog.id)))
        assert total == 2
        row = db.scalars(select(OperationLog).order_by(OperationLog.id)).first()
        assert row is not None
        assert row.action == "lot.check"
        assert row.request_id == "9f2c1a7b3e4d5f60"


def test_write_batch_falls_back_to_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(svc, "get_log_dir", lambda: tmp_path)

    def _broken_factory():
        raise RuntimeError("database down")

    inserted = svc.write_batch(
        [_record(action="lot.release")], session_factory=_broken_factory
    )
    assert inserted == 0

    fallback = tmp_path / "operation_fallback.jsonl"
    assert fallback.exists()
    content = fallback.read_text(encoding="utf-8")
    assert "lot.release" in content
    assert "9f2c1a7b3e4d5f60" in content


def test_enqueue_without_worker_writes_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(svc, "get_log_dir", lambda: tmp_path)
    monkeypatch.setattr(svc, "_queue", None)
    monkeypatch.setattr(svc.settings, "operation_log_enabled", True)

    svc.enqueue(_record(action="lot.certificate_issue"))

    fallback = tmp_path / "operation_fallback.jsonl"
    assert fallback.exists()
    assert "lot.certificate_issue" in fallback.read_text(encoding="utf-8")
