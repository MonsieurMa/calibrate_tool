from __future__ import annotations

from fastapi import HTTPException, Request

from .users import USER_ID_HEADER, User, UserStore


def user_store(request: Request) -> UserStore:
    return request.app.state.user_store


def require_user(request: Request) -> User:
    """所有 /api 请求都带 ``X-User-Id``；用户 ID 即凭证。"""
    user = user_store(request).get(request.headers.get(USER_ID_HEADER, ""))
    if user is None:
        raise HTTPException(status_code=401, detail="用户不存在，请重新注册或检查用户 ID")
    return user
