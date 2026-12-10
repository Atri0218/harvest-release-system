from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.database import get_db
from app.core.exceptions import AppError
from app.core.security import hash_password
from app.models.business import Site
from app.models.system import User
from app.schemas.auth import UserCreate, UserListOut, UserOut, UserUpdate
from app.schemas.common import MessageResponse
from app.services.audit_service import write_audit


router = APIRouter(prefix="/users", tags=["用户管理"])


def _user_out(db: Session, user: User) -> UserListOut:
    base = db.get(Site, user.base_id) if user.base_id else None
    return UserListOut(
        **UserOut.model_validate(user).model_dump(),
        created_at=user.created_at,
        base_name=base.base_name if base else None,
    )


@router.get("", response_model=list[UserListOut])
def get_users(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> list[UserListOut]:
    rows = db.scalars(select(User).order_by(User.id)).all()
    return [_user_out(db, row) for row in rows]


@router.post("", response_model=UserListOut)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    current: User = Depends(require_roles("admin")),
) -> UserListOut:
    if db.scalar(select(User.id).where(User.username == payload.username)):
        raise AppError("USERNAME_EXISTS", "用户名已存在", 409)
    if payload.role == "admin" and payload.base_id is not None:
        raise AppError("INVALID_USER_SCOPE", "管理员账号不能绑定单一基地", 422)
    if payload.role != "admin" and payload.base_id is None:
        raise AppError("INVALID_USER_SCOPE", "业务账号必须绑定基地", 422)
    if payload.base_id and db.get(Site, payload.base_id) is None:
        raise AppError("BASE_NOT_FOUND", "基地不存在", 404)
    user = User(
        username=payload.username,
        display_name=payload.display_name,
        password_hash=hash_password(payload.password),
        role=payload.role,
        base_id=payload.base_id,
        status=payload.status,
    )
    db.add(user)
    db.flush()
    write_audit(
        db,
        current,
        action="create_user",
        entity_type="user",
        entity_id=user.id,
        detail={"username": user.username, "role": user.role},
    )
    db.commit()
    db.refresh(user)
    return _user_out(db, user)


@router.patch("/{user_id}", response_model=UserListOut)
def update_user(
    user_id: int,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    current: User = Depends(require_roles("admin")),
) -> UserListOut:
    user = db.get(User, user_id)
    if user is None:
        raise AppError("USER_NOT_FOUND", "用户不存在", 404)
    values = payload.model_dump(exclude_unset=True)
    if "password" in values:
        password = values.pop("password")
        if password:
            user.password_hash = hash_password(password)
    for key, value in values.items():
        setattr(user, key, value)
    if user.id == current.id and user.status != 1:
        raise AppError("SELF_DISABLE_DENIED", "当前管理员不能停用自己", 409)
    write_audit(
        db,
        current,
        action="update_user",
        entity_type="user",
        entity_id=user.id,
        detail={"fields": sorted(values.keys())},
    )
    db.commit()
    db.refresh(user)
    return _user_out(db, user)


@router.delete("/{user_id}", response_model=MessageResponse)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current: User = Depends(require_roles("admin")),
) -> MessageResponse:
    if user_id == current.id:
        raise AppError("SELF_DELETE_DENIED", "不能删除当前登录账号", 409)
    user = db.get(User, user_id)
    if user is None:
        raise AppError("USER_NOT_FOUND", "用户不存在", 404)
    user.status = 0
    write_audit(
        db,
        current,
        action="disable_user",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()
    return MessageResponse(message="用户已停用")
