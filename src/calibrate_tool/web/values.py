"""把标定结果数据格式化成可直接复制的文本（矩阵按行、Tab 分隔；向量空格分隔）。"""

from __future__ import annotations

import json

import numpy as np

SKIP_KEYS = {"schema_version", "created_at", "tool_version", "rectify_maps_persisted"}


def _number(value) -> str:
    return f"{float(value):.9g}"


def _array_text(value) -> tuple[str, str] | None:
    """数值数组 → (kind, text)；非数值数组返回 None（交给 JSON 分支）。"""
    try:
        array = np.asarray(value)
    except Exception:
        return None
    if array.size == 0 or array.dtype.kind not in "iuf":
        return None
    # (N,3,1) 这类位姿数组压成 (N,3)，方便按行复制
    while array.ndim > 2 and array.shape[-1] == 1:
        array = array[..., 0]
    if array.ndim == 1:
        return "vector", " ".join(_number(item) for item in array)
    if array.ndim == 2:
        return "matrix", "\n".join("\t".join(_number(item) for item in row) for row in array)
    return None


def format_result_values(payload: dict) -> list[dict]:
    """结果 JSON → [{"key", "kind": scalar|vector|matrix|json, "text"}]，跳过元数据。"""
    entries: list[dict] = []
    for key, value in payload.items():
        if key in SKIP_KEYS or value is None:
            continue
        if isinstance(value, bool) or isinstance(value, str):
            entries.append({"key": key, "kind": "scalar", "text": str(value)})
            continue
        if isinstance(value, (int, float)):
            entries.append({"key": key, "kind": "scalar", "text": _number(value)})
            continue
        array = _array_text(value)
        if array is not None:
            kind, text = array
            entries.append({"key": key, "kind": kind, "text": text})
            continue
        entries.append({"key": key, "kind": "json", "text": json.dumps(value, ensure_ascii=False, indent=2)})
    return entries
