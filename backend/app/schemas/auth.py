from datetime import datetime

from pydantic import Field

from app.schemas.common import APIModel


class LoginRequest(APIModel):
    username: str = Field(min_length=2, max_length=50)
    password: str = Field(min_length=6, max_length=128)


class UserOut(APIModel):
    id: int
    username: str
    display_name: str
    role: str
    base_id: int | None
    status: int


class TokenResponse(APIModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class UserRecord(UserOut):
    created_at: datetime


class UserCreate(APIModel):
    username: str = Field(min_length=2, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    display_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(pattern=r"^(admin|qc|operator|data_steward)$")
    base_id: int | None = None
    status: int = Field(default=1, ge=0, le=1)


class UserUpdate(APIModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    role: str | None = Field(default=None, pattern=r"^(admin|qc|operator|data_steward)$")
    base_id: int | None = None
    status: int | None = Field(default=None, ge=0, le=1)


class UserListOut(UserRecord):
    base_name: str | None = None
