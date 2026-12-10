"""免登录的公开查询接口。

只服务于合格证扫码验真：不返回用药明细、不返回主体精确门牌与完整电话，
避免把内部生产数据暴露在公网。
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.business import Certificate, HarvestLot

router = APIRouter(prefix="/public", tags=["public"])

# 批次一旦被暂停或作废，证面信息仍然可查（可追溯），但对外必须显示为不可用，
# 否则消费者扫到的还是「证书真实有效」，等于替问题批次背书。
LOT_STATUS_NOTICE = {
    "suspended": "该批次已被暂停，证书暂不可用，请与生产者核实",
    "cancelled": "该批次已作废，证书不可作为合格凭证",
    "planned": "该批次尚未放行，证书不可作为合格凭证",
    "pending_release": "该批次尚未放行，证书不可作为合格凭证",
}


def certificate_availability(cert_status: str, lot_status: str | None) -> tuple[bool, str | None]:
    """证书对外是否可用：证书本身有效、且批次仍处于可销售状态。"""
    if cert_status != "issued":
        return False, "该证书已作废"
    if lot_status in LOT_STATUS_NOTICE:
        return False, LOT_STATUS_NOTICE[lot_status]
    return True, None


def _mask_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    digits = phone.strip()
    if len(digits) < 7:
        return digits
    return f"{digits[:3]}****{digits[-4:]}"


@router.get("/certificates/{verify_code}")
def verify_certificate(verify_code: str, db: Session = Depends(get_db)) -> dict:
    code = (verify_code or "").strip()[:32]
    if not code.isalnum():
        raise HTTPException(status_code=404, detail="未找到该合格证")
    certificate = db.scalar(select(Certificate).where(Certificate.verify_code == code))
    if certificate is None:
        raise HTTPException(status_code=404, detail="未找到该合格证")
    lot = db.get(HarvestLot, certificate.lot_id)
    lot_status = lot.status if lot else None
    available, notice = certificate_availability(certificate.status, lot_status)
    snapshot = certificate.snapshot_json or {}
    test_summary = snapshot.get("test_summary") or {}
    return {
        "cert_no": certificate.cert_no,
        "status": certificate.status,
        "available": available,
        "lot_status": lot_status,
        "notice": notice,
        "issuer_org": snapshot.get("issuer_org"),
        "origin_place": snapshot.get("origin_place"),
        "contact_name": snapshot.get("contact_name"),
        "contact_phone": _mask_phone(snapshot.get("contact_phone")),
        "product_name": snapshot.get("product_name"),
        "variety": snapshot.get("variety"),
        "quantity": snapshot.get("quantity"),
        "quantity_unit": snapshot.get("quantity_unit"),
        "harvest_date": snapshot.get("harvest_date"),
        "tested": bool(test_summary.get("count")),
        "test_passed": bool(test_summary.get("passed")),
        "test_items": test_summary.get("items") or [],
        "test_count": test_summary.get("count") or 0,
        "declaration": snapshot.get("declaration"),
        "issued_at": certificate.issued_at,
        "issuer": certificate.issuer,
        "verify_code": code,
    }
