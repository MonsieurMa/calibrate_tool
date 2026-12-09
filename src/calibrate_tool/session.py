from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import yaml

from .models import to_plain


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_session(root: Path, prefix: str = "session") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now():%Y%m%d-%H%M%S}-{prefix}"
    session = root / name
    (session / "raw").mkdir(parents=True, exist_ok=True)
    return session


def _write_node(storage: cv2.FileStorage, key: str, value: Any) -> None:
    """把 Python 结构写成 OpenCV FileStorage 节点（YAML）。"""
    if isinstance(value, dict):
        storage.startWriteStruct(key, cv2.FileNode_MAP)
        for name, item in value.items():
            _write_node(storage, str(name), item)
        storage.endWriteStruct()
        return
    if isinstance(value, np.ndarray):
        storage.write(key, value)
        return
    if isinstance(value, (list, tuple)):
        if value and all(isinstance(item, dict) for item in value):
            storage.startWriteStruct(key, cv2.FileNode_SEQ)
            for item in value:
                _write_node(storage, "", item)
            storage.endWriteStruct()
            return
        array = np.asarray(value)
        if array.dtype != object:
            storage.write(key, array)
            return
        storage.startWriteStruct(key, cv2.FileNode_SEQ)
        for item in value:
            _write_node(storage, "", item)
        storage.endWriteStruct()
        return
    if value is None:
        storage.write(key, "null")
        return
    if isinstance(value, bool):
        storage.write(key, int(value))
        return
    storage.write(key, value)


def write_yaml_json(path_without_suffix: Path | str, data: dict[str, Any]) -> tuple[Path, Path]:
    """YAML 为权威结果，JSON 作为外部系统友好的副本。

    YAML 由 ``cv2.FileStorage`` 直接写出，保证 OpenCV 生态（含 C++ 工具）
    可以无损读回，而不是只能被 PyYAML 解析。
    """
    base = Path(path_without_suffix)
    plain = to_plain(data)
    yaml_path = base.with_suffix(".yaml")
    json_path = base.with_suffix(".json")
    yaml_path.parent.mkdir(parents=True, exist_ok=True)
    storage = cv2.FileStorage(
        str(yaml_path), cv2.FILE_STORAGE_WRITE | cv2.FILE_STORAGE_FORMAT_YAML, encoding="utf-8"
    )
    try:
        if not storage.isOpened():
            raise RuntimeError(f"无法写入 YAML：{yaml_path}")
        for key, value in plain.items():
            _write_node(storage, str(key), value)
    finally:
        storage.release()
    json_path.write_text(
        json.dumps(plain, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return yaml_path, json_path


def write_samples(session_dir: Path | str, records: list[dict[str, Any]]) -> Path:
    """把样本元数据写入会话目录，供结果追溯（图像路径、评分、每视图误差）。"""
    path = Path(session_dir) / "samples.yaml"
    path.write_text(
        yaml.safe_dump(to_plain(records), allow_unicode=True, sort_keys=False, width=120),
        encoding="utf-8",
    )
    return path
