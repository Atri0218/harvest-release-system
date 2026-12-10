import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.request_context import bind_user_identity
from app.core.security import create_access_token, verify_password
from app.core.settings import settings
from app.models.system import User
from app.schemas.auth import LoginRequest, TokenResponse, UserOut
from app.services.audit_service import write_audit

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["认证"])


def _commit_audit(db: Session) -> None:
    """审计写失败不能阻断登录，否则数据库抖动就没人能进系统了。"""
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.warning("登录审计写入失败 err=%s", type(exc).__name__)


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    user = db.scalar(
        select(User).where(
            User.username == payload.username,
            User.status == 1,
        )
    )
    if user is None or not verify_password(payload.password, user.password_hash):
        # 登录失败也要留下"谁在试"，撞库排查靠这个
        bind_user_identity(
            request,
            user_id=user.id if user else None,
            username=user.username if user else payload.username,
            role=user.role if user else None,
        )
        write_audit(
            db,
            None,
            username=payload.username,
            action="auth.login_failed",
            entity_type="user",
            entity_id=user.id if user else None,
            detail={"reason": "bad_password" if user else "account_missing"},
        )
        _commit_audit(db)
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    bind_user_identity(
        request,
        user_id=user.id,
        username=user.username,
        role=user.role,
    )
    token = create_access_token(
        user_id=user.id,
        role=user.role,
        base_id=user.base_id,
        username=user.username,
    )
    write_audit(
        db,
        user,
        action="auth.login",
        entity_type="user",
        entity_id=user.id,
        detail={"role": user.role},
    )
    _commit_audit(db)
    return TokenResponse(
        access_token=token,
        expires_in=settings.jwt_expire_minutes * 60,
        user=UserOut.model_validate(user),
    )


@router.post("/logout")
def logout(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    # JWT 无状态，服务端只留痕，令牌失效由前端清除
    write_audit(
        db,
        user,
        action="auth.logout",
        entity_type="user",
        entity_id=user.id,
    )
    _commit_audit(db)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(user)
