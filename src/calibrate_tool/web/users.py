from __future__ import annotations

import json
import secrets
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ..session import utc_now

USER_ID_HEADER = "X-User-Id"

# 易读字母表：去掉 0/O/1/I，用户 ID 可以从屏幕读出来再手输到另一台设备。
READABLE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
USER_ID_LENGTH = 8

router = APIRouter(prefix="/api/users", tags=["users"])


@dataclass(slots=True, frozen=True)
class User:
    id: str
    nickname: str
    created_at: str


def format_user_id(user_id: str) -> str:
    """展示用分组：``7QK2X9MF`` → ``7QK2-X9MF``。"""
    return "-".join(user_id[index : index + 4] for index in range(0, len(user_id), 4))


class UserStore:
    """用户记录持久化在 ``<data_root>/users/<id>.json``；用户 ID 即凭证。"""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, user_id: str) -> Path:
        return self._root / f"{user_id}.json"

    def register(self, nickname: str | None = None) -> User:
        user_id = "".join(secrets.choice(READABLE_ALPHABET) for _ in range(USER_ID_LENGTH))
        user = User(
            id=user_id,
            nickname=nickname or f"用户-{user_id[-4:]}",
            created_at=utc_now(),
        )
        self._path(user_id).write_text(
            json.dumps(asdict(user), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return user

    def get(self, user_id: str) -> User | None:
        path = self._path(user_id)
        if not path.is_file():
            return None
        return User(**json.loads(path.read_text(encoding="utf-8")))

    def rename(self, user_id: str, nickname: str) -> User:
        user = self.get(user_id)
        if user is None:
            raise KeyError(user_id)
        renamed = User(id=user.id, nickname=nickname.strip() or user.nickname, created_at=user.created_at)
        self._path(user_id).write_text(
            json.dumps(asdict(renamed), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return renamed


def get_user_store(request: Request) -> UserStore:
    return request.app.state.user_store


class NicknameRequest(BaseModel):
    nickname: str


@router.post("", status_code=201)
@router.post("/", status_code=201, include_in_schema=False)
def register_user(request: Request) -> User:
    return get_user_store(request).register()


@router.get("/me")
def current_user(request: Request) -> User:
    store = get_user_store(request)
    user = store.get(request.headers.get(USER_ID_HEADER, ""))
    if user is None:
        raise HTTPException(status_code=401, detail="用户不存在，请重新注册或检查用户 ID")
    return user


@router.patch("/me")
def rename_current_user(request: Request, body: NicknameRequest) -> User:
    store = get_user_store(request)
    user_id = request.headers.get(USER_ID_HEADER, "")
    if store.get(user_id) is None:
        raise HTTPException(status_code=401, detail="用户不存在，请重新注册或检查用户 ID")
    return store.rename(user_id, body.nickname)
