from __future__ import annotations

import json
import re
import secrets
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..session import utc_now
from .deps import require_user
from .users import READABLE_ALPHABET, User

SESSION_ID_LENGTH = 16
SESSION_ID_PATTERN = re.compile(rf"[{READABLE_ALPHABET}]{{{SESSION_ID_LENGTH}}}")
HIDDEN_SESSION_MESSAGE = "会话不存在或无权访问"

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


@dataclass(slots=True, frozen=True)
class SessionInfo:
    id: str
    user_id: str
    title: str
    created_at: str
    updated_at: str
    is_sample: bool = False


class SessionStore:
    """标定会话持久化在 ``sessions/<user_id>/<session_id>/``，元数据写 ``session.json``。"""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._root.mkdir(parents=True, exist_ok=True)

    def data_dir(self, user_id: str, session_id: str) -> Path:
        return self._root / user_id / session_id

    def _meta_path(self, user_id: str, session_id: str) -> Path:
        return self.data_dir(user_id, session_id) / "session.json"

    def create(self, user: User, title: str = "", is_sample: bool = False) -> SessionInfo:
        session_id = "".join(secrets.choice(READABLE_ALPHABET) for _ in range(SESSION_ID_LENGTH))
        now = utc_now()
        info = SessionInfo(
            id=session_id,
            user_id=user.id,
            title=title.strip() or f"会话 {now[:10]}",
            created_at=now,
            updated_at=now,
            is_sample=is_sample,
        )
        session_dir = self.data_dir(user.id, session_id)
        (session_dir / "raw").mkdir(parents=True)
        self._write(info)
        return info

    def _write(self, info: SessionInfo) -> None:
        self._meta_path(info.user_id, info.id).write_text(
            json.dumps(asdict(info), ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _load(self, user_id: str, session_id: str) -> SessionInfo | None:
        path = self._meta_path(user_id, session_id)
        if not path.is_file():
            return None
        return SessionInfo(**json.loads(path.read_text(encoding="utf-8")))

    def list(self, user_id: str) -> list[SessionInfo]:
        user_dir = self._root / user_id
        if not user_dir.is_dir():
            return []
        sessions = [
            info
            for path in sorted(user_dir.glob("*/session.json"))
            if (info := self._load(user_id, path.parent.name)) is not None
        ]
        return sorted(sessions, key=lambda item: item.updated_at, reverse=True)

    def get(self, user: User, session_id: str) -> SessionInfo:
        """归属者才能加载；ID 非法、不存在、属于他人一律抛 ``SessionHidden``。"""
        if not SESSION_ID_PATTERN.fullmatch(session_id):
            raise SessionHidden()
        info = self._load(user.id, session_id)
        if info is None or info.user_id != user.id:
            raise SessionHidden()
        return info

    def rename(self, user: User, session_id: str, title: str) -> SessionInfo:
        info = self.get(user, session_id)
        renamed = SessionInfo(
            id=info.id,
            user_id=info.user_id,
            title=title.strip() or info.title,
            created_at=info.created_at,
            updated_at=utc_now(),
            is_sample=info.is_sample,
        )
        self._write(renamed)
        return renamed

    def touch(self, user: User, session_id: str) -> SessionInfo:
        """更新 updated_at（历史列表按最近使用排序）。"""
        info = self.get(user, session_id)
        touched = SessionInfo(
            id=info.id, user_id=info.user_id, title=info.title,
            created_at=info.created_at, updated_at=utc_now(), is_sample=info.is_sample,
        )
        self._write(touched)
        return touched

    def mark_sample(self, user: User, session_id: str) -> SessionInfo:
        info = self.get(user, session_id)
        marked = SessionInfo(
            id=info.id, user_id=info.user_id, title=info.title,
            created_at=info.created_at, updated_at=utc_now(), is_sample=True,
        )
        self._write(marked)
        return marked

    def delete(self, user: User, session_id: str) -> None:
        self.get(user, session_id)
        target = self.data_dir(user.id, session_id).resolve()
        root = self._root.resolve()
        # 双保险：ID 已经过白名单校验，这里再确认解析后的路径仍在 sessions 根内。
        if not target.is_relative_to(root):
            raise SessionHidden()
        shutil.rmtree(target)


class SessionHidden(Exception):
    """会话不存在或无权访问——对外统一文案，不区分两种情况。"""


class CreateSessionRequest(BaseModel):
    title: str = ""


class RenameSessionRequest(BaseModel):
    title: str


def _store(request: Request) -> SessionStore:
    return request.app.state.session_store


def _owned(request: Request, user: User, session_id: str) -> SessionInfo:
    try:
        return _store(request).get(user, session_id)
    except SessionHidden as exc:
        raise HTTPException(status_code=403, detail=HIDDEN_SESSION_MESSAGE) from exc


@router.post("", status_code=201)
@router.post("/", status_code=201, include_in_schema=False)
def create_session(
    request: Request, user: User = Depends(require_user), body: CreateSessionRequest | None = None
) -> SessionInfo:
    return _store(request).create(user, body.title if body else "")


@router.get("")
@router.get("/", include_in_schema=False)
def list_sessions(request: Request, user: User = Depends(require_user)) -> list[SessionInfo]:
    return _store(request).list(user.id)


@router.get("/{session_id}")
def get_session(session_id: str, request: Request, user: User = Depends(require_user)) -> SessionInfo:
    return _owned(request, user, session_id)


@router.patch("/{session_id}")
def rename_session(
    session_id: str, body: RenameSessionRequest, request: Request, user: User = Depends(require_user)
) -> SessionInfo:
    _owned(request, user, session_id)
    return _store(request).rename(user, session_id, body.title)


@router.delete("/{session_id}", status_code=204)
def delete_session(session_id: str, request: Request, user: User = Depends(require_user)) -> None:
    _owned(request, user, session_id)
    _store(request).delete(user, session_id)
