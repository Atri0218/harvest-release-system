from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.system import User
from app.services.operations_service import export_csv, weekly_report


def test_empty_weekly_report_and_csv_are_safe() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(
            username="admin",
            display_name="管理员",
            password_hash="unused",
            role="admin",
            status=1,
        )
        db.add(user)
        db.commit()
        report = weekly_report(db, user, period_start=None, period_end=None)
        assert report.lots_created == 0
        assert report.completion_rate == 100.0
        content, filename = export_csv(db, user, "lots")
        assert filename == "harvest_lots.csv"
        assert content.startswith(b"\xef\xbb\xbf")
