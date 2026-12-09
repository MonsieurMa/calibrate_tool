"""标定原理解析的“计算过程”：各模块独立的纯函数，从同一输入重算中间量，不改动求解器。"""

from __future__ import annotations

import numpy as np

PRECISION = 6


def fmt(value) -> float:
    return float(f"{float(value):.{PRECISION}g}")


def matrix(name: str, values, note: str = "") -> dict:
    array = np.asarray(values, np.float64)
    return {
        "name": name,
        "rows": int(array.shape[0]),
        "cols": int(array.shape[1]) if array.ndim > 1 else 1,
        "values": [[fmt(item) for item in row] for row in array.reshape(array.shape[0], -1).tolist()],
        "note": note,
    }


def step(identifier: str, title: str, formula: str, text: str, matrices=None, values=None) -> dict:
    return {
        "id": identifier,
        "title": title,
        "formula": formula,
        "text": text,
        "matrices": list(matrices or []),
        "values": {
            key: (val if isinstance(val, (int, float, str, list)) else fmt(val))
            for key, val in (values or {}).items()
        },
    }
