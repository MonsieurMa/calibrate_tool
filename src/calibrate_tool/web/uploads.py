from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile

from .deps import require_user
from .users import User

CHUNK_SIZE = 1 << 20
_BAD_COMPONENT = re.compile(r"[\x00:*?\"<>|]")

router = APIRouter(prefix="/api/sessions/{session_id}", tags=["uploads"])


def safe_relative_path(filename: str) -> PurePosixPath | None:
    """上传文件名可以是 ``left/left_0001.bmp``；拒绝绝对路径、``..``、盘符与 Windows 非法字符。"""
    normalized = filename.replace("\\", "/")
    if not normalized or normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        return None
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." or _BAD_COMPONENT.search(part) for part in parts):
        return None
    return PurePosixPath(*parts)


@router.post("/uploads", status_code=201)
async def upload_images(
    session_id: str,
    request: Request,
    files: list[UploadFile] = File(...),
    user: User = Depends(require_user),
) -> list[dict]:
    from .sessions import HIDDEN_SESSION_MESSAGE, SessionHidden

    store = request.app.state.session_store
    try:
        store.get(user, session_id)
    except SessionHidden as exc:
        raise HTTPException(status_code=403, detail=HIDDEN_SESSION_MESSAGE) from exc

    targets: list[tuple[PurePosixPath, UploadFile]] = []
    for upload in files:
        relative = safe_relative_path(upload.filename or "")
        if relative is None:
            raise HTTPException(status_code=400, detail=f"非法的文件名：{upload.filename}")
        targets.append((relative, upload))

    session_dir = store.data_dir(user.id, session_id) / "uploads"
    written: list[dict] = []
    for relative, upload in targets:
        target = session_dir / Path(*relative.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with target.open("wb") as handle:
            while chunk := await upload.read(CHUNK_SIZE):
                handle.write(chunk)
                size += len(chunk)
        written.append({"path": f"uploads/{relative.as_posix()}", "name": relative.name, "size": size})
    return written
