from datetime import date, datetime
from decimal import Decimal

from pydantic import Field

from app.schemas.common import APIModel


# 收货方类型：监管报表和市场索证按这几类统计去向，
# 不允许自由填写，否则台账没法汇总
CONSIGNEE_TYPES = (
    "wholesale_market",  # 批发市场
    "supermarket",  # 商超
    "processor",  # 加工企业
    "restaurant",  # 餐饮
    "retail",  # 零售门店
    "ecommerce",  # 电商仓
    "other",  # 其他
)


class ShipmentCreate(APIModel):
    certificate_id: int
    shipped_at: date
    quantity: Decimal = Field(gt=0, description="本次出库数量，累计不得超过证面数量")
    quantity_unit: str = Field(default="公斤", max_length=10)
    consignee_name: str = Field(min_length=2, max_length=120)
    consignee_type: str = Field(default="other", pattern=r"^(wholesale_market|supermarket|processor|restaurant|retail|ecommerce|other)$")
    consignee_contact: str | None = Field(default=None, max_length=40)
    consignee_phone: str | None = Field(default=None, max_length=30)
    destination: str | None = Field(default=None, max_length=200)
    transport_no: str | None = Field(default=None, max_length=40)
    remark: str | None = Field(default=None, max_length=500)


class ShipmentVoid(APIModel):
    reason: str = Field(min_length=2, max_length=255)


class ShipmentOut(APIModel):
    id: int
    shipment_no: str
    certificate_id: int
    cert_no: str | None = None
    lot_id: int
    lot_no: str | None = None
    crop_name: str | None = None
    base_name: str | None = None
    shipped_at: date
    quantity: Decimal
    quantity_unit: str
    consignee_name: str
    consignee_type: str
    consignee_contact: str | None
    consignee_phone: str | None
    destination: str | None
    transport_no: str | None
    status: str
    voided_reason: str | None
    voided_by: str | None
    voided_at: datetime | None
    operator: str | None
    remark: str | None
    created_at: datetime
    updated_at: datetime


class PendingShipmentOut(APIModel):
    """已开证但还没出完的货：出库登记的下拉来源。"""

    certificate_id: int
    cert_no: str
    verify_code: str | None = None
    lot_id: int
    lot_no: str
    crop_name: str | None = None
    plot_code: str | None = None
    base_name: str | None = None
    issued_at: datetime | None = None
    quantity: Decimal | None = None
    quantity_unit: str
    shipped_quantity: Decimal
    remaining_quantity: Decimal | None = None
    shipment_count: int
    lot_status: str


class CertificateLedgerOut(APIModel):
    """证—货—去向：一张证对应多少货、发给了谁、还剩多少。"""

    certificate_id: int
    cert_no: str
    verify_code: str | None = None
    status: str
    issuer: str | None
    issued_at: datetime | None
    lot_id: int
    lot_no: str
    crop_name: str | None = None
    base_name: str | None = None
    quantity: Decimal | None = None
    quantity_unit: str
    shipped_quantity: Decimal
    remaining_quantity: Decimal | None = None
    shipment_count: int
    consignee_summary: list[dict] = Field(default_factory=list)
    shipments: list[ShipmentOut] = Field(default_factory=list)


class ShipmentStats(APIModel):
    today_count: int
    today_quantity: Decimal
    pending_certificates: int
    total_shipped: Decimal
    consignee_types: list[dict] = Field(default_factory=list)
