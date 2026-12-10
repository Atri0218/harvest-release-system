from datetime import date

from pydantic import Field

from app.schemas.common import APIModel


class HarvestWindowItem(APIModel):
    """一块地、一个茬口的可采日判定结果。"""

    cycle_id: int
    base_id: int
    base_name: str | None = None
    plot_id: int
    plot_code: str
    plot_name: str
    crop_code: str
    crop_name: str
    variety: str | None = None
    season: str
    variety_profile_id: int | None = None
    plant_date: date | None = None
    planned_harvest_date: date | None = None
    maturity_days_min: int | None = None
    maturity_days_max: int | None = None
    maturity_basis: str | None = None
    harvest_type: str | None = None
    maturity_source: str | None = None
    maturity_start_date: date | None = None
    maturity_end_date: date | None = None
    latest_spray_date: date | None = None
    phi_days: int | None = None
    phi_clear_date: date | None = None
    earliest_harvest_date: date | None = None
    # >0 表示还要等几天；<=0 表示已经可以采
    remaining_days: int | None = None
    status: str
    status_text: str
    blocking_item: str | None = None
    unconfirmed_items: int = 0
    missing_phi_items: int = 0
    prediction_basis: str | None = None
    active_lot_id: int | None = None
    active_lot_no: str | None = None
    note: str = ""


class HarvestWindowSummary(APIModel):
    ready: int
    waiting: int
    conflict: int
    unknown: int


class HarvestWindowOut(APIModel):
    generated_at: date
    horizon_days: int
    items: list[HarvestWindowItem] = Field(default_factory=list)
    summary: HarvestWindowSummary
