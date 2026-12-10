from datetime import date

from app.engine.phi import earliest_allowed_date


def test_phi_uses_spray_day_as_day_zero() -> None:
    assert earliest_allowed_date([(date(2026, 11, 1), 7)]) == date(2026, 11, 8)


def test_phi_uses_latest_requirement_across_sprays() -> None:
    assert earliest_allowed_date(
        [
            (date(2026, 11, 1), 7),
            (date(2026, 11, 3), 10),
        ]
    ) == date(2026, 11, 13)
