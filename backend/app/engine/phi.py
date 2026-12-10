from datetime import date, timedelta
from decimal import Decimal
from typing import Iterable


def earliest_allowed_date(
    sprays: Iterable[tuple[date, int]],
) -> date | None:
    values = [spray_date + timedelta(days=phi_days) for spray_date, phi_days in sprays]
    return max(values) if values else None


def dose_exceeds(actual: Decimal | None, maximum: Decimal | None) -> bool:
    return actual is not None and maximum is not None and actual > maximum
