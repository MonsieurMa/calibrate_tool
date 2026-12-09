from __future__ import annotations

import string
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from .deps import require_user
from .users import User

IMAGE_SUFFIXES = {".bmp", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}

router = APIRouter(prefix="/api/paths", tags=["paths"])


def filesystem_roots() -> list[str]:
    """Windows：存在的盘符；Linux/macOS：根目录。"""
    if sys.platform == "win32":
        return [f"{letter}:\\" for letter in string.ascii_uppercase if Path(f"{letter}:\\").exists()]
    return ["/"]


def list_directory(path: Path) -> dict:
    entries = []
    for child in sorted(path.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower())):
        if child.name.startswith(".") and not sys.platform.startswith("win"):
            continue  # Linux 隐藏文件不参与目录浏览
        entries.append(
            {
                "name": child.name,
                "path": str(child),
                "is_dir": child.is_dir(),
                "is_image": child.suffix.lower() in IMAGE_SUFFIXES,
            }
        )
    return {"path": str(path), "parent": str(path.parent), "entries": entries}


@router.get("/roots")
def roots(user: User = Depends(require_user)) -> dict:
    return {"roots": filesystem_roots(), "home": str(Path.home())}


@router.get("/list")
def list_path(path: str, user: User = Depends(require_user)) -> dict:
    target = Path(path)
    if not target.is_absolute():
        raise HTTPException(status_code=400, detail="请输入绝对路径")
    if not target.is_dir():
        raise HTTPException(status_code=404, detail=f"目录不存在：{path}")
    try:
        return list_directory(target)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=f"没有权限读取目录：{path}") from exc
