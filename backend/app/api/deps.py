from collections.abc import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.system import User


bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="请先登录",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(credentials.credentials)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="登录凭证无效")
    user = db.scalar(select(User).where(User.id == int(user_id), User.status == 1))
    if user is None:
        raise HTTPException(status_code=401, detail="用户不存在或已停用")
    return user


def require_roles(*roles: str) -> Callable:
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="当前账号无权执行该操作")
        return user

    return dependency


def assert_base_access(user: User, base_id: int | None) -> None:
    if user.role == "admin":
        return
    if user.base_id is None or base_id != user.base_id:
        raise HTTPException(status_code=404, detail="对象不存在或无权访问")


def assert_admin_or_roles(user: User, *roles: str) -> None:
    if user.role != "admin" and user.role not in roles:
        raise HTTPException(status_code=403, detail="当前账号无权执行该操作")
