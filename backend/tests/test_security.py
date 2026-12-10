import pytest
from fastapi import HTTPException

from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_password_is_hashed_and_verified() -> None:
    encoded = hash_password("StrongPassword123!")
    assert encoded != "StrongPassword123!"
    assert verify_password("StrongPassword123!", encoded)
    assert not verify_password("wrong-password", encoded)


def test_access_token_contains_identity_without_password() -> None:
    token = create_access_token(user_id=7, role="qc", base_id=3)
    payload = decode_access_token(token)
    assert payload["sub"] == "7"
    assert payload["role"] == "qc"
    assert payload["base_id"] == 3
    assert "password" not in payload


def test_invalid_token_rejected() -> None:
    with pytest.raises(HTTPException):
        decode_access_token("not-a-token")


def test_public_certificate_unavailable_when_lot_suspended() -> None:
    """批次暂停后，扫码仍能查到证面信息，但必须显示为不可用。"""
    from app.api.routers.public import certificate_availability

    available, notice = certificate_availability("issued", "released")
    assert available is True and notice is None

    available, notice = certificate_availability("issued", "harvested")
    assert available is True

    available, notice = certificate_availability("issued", "suspended")
    assert available is False
    assert "暂停" in (notice or "")

    available, notice = certificate_availability("revoked", "released")
    assert available is False
    assert "作废" in (notice or "")
