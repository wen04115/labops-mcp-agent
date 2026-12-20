from __future__ import annotations

from contextlib import closing

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from app import audit
from app.security import (
    create_access_token,
    decode_access_token,
    verify_password,
)
from mcp_servers import db

router = APIRouter(prefix="/api/auth", tags=["auth"])
bearer_scheme = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


def _public_user(user: dict) -> dict:
    return {
        "id": user["id"],
        "username": user["username"],
        "name": user["name"],
        "role": user["role"],
        "department": user["department"],
    }


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="未登录或登录凭证已失效",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest) -> dict:
    with closing(db.connect()) as connection:
        row = db.get_user_by_username(connection, payload.username)

    if row is None or not row["is_active"]:
        audit.log_event(
            action="auth.login_failed",
            actor_user_id=row["id"] if row is not None else None,
            actor_username=payload.username,
            result="failure",
            details={"reason": "inactive" if row is not None else "unknown_user"},
        )
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    try:
        password_ok = verify_password(payload.password, row["password_hash"] or "")
    except Exception:
        password_ok = False
    if not password_ok:
        audit.log_event(
            action="auth.login_failed",
            actor_user_id=row["id"],
            actor_username=row["username"],
            result="failure",
            details={"reason": "invalid_password"},
        )
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    access_token = create_access_token(row["id"])
    audit.log_event(
        action="auth.login_succeeded",
        actor_user_id=row["id"],
        details={"username": row["username"]},
    )
    user = _public_user(dict(row))
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user,
    }


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict:
    if credentials is None:
        raise _unauthorized()

    try:
        payload = decode_access_token(credentials.credentials)
    except jwt.InvalidTokenError as exc:
        raise _unauthorized() from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail="JWT 配置错误") from exc

    user_id = payload.get("sub")
    if not isinstance(user_id, str) or not user_id:
        raise _unauthorized()

    with closing(db.connect()) as connection:
        result = db.get_user(connection, user_id)
    if not result.get("ok"):
        raise _unauthorized()

    user = result["user"]
    if not user.get("is_active"):
        raise _unauthorized()
    return _public_user(user)


@router.get("/me")
def read_current_user(current_user: dict = Depends(get_current_user)) -> dict:
    return {"user": current_user}


def require_roles(*allowed_roles: str):
    def dependency(current_user: dict = Depends(get_current_user)) -> dict:
        if current_user["role"] not in allowed_roles:
            raise HTTPException(status_code=403, detail="无权执行该操作")
        return current_user

    return dependency
