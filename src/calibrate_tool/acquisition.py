from __future__ import annotations

import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import cv2
import numpy as np

try:
    from cv2_enumerate_cameras import enumerate_cameras as _enumerate_cameras
except ImportError:
    _enumerate_cameras = None


BACKEND_NAMES = {
    getattr(cv2, "CAP_ARAVIS", 2100): "aravis",
    getattr(cv2, "CAP_V4L2", 200): "v4l2",
    getattr(cv2, "CAP_MSMF", 1400): "msmf",
    getattr(cv2, "CAP_DSHOW", 700): "dshow",
    getattr(cv2, "CAP_AVFOUNDATION", 1200): "avfoundation",
    getattr(cv2, "CAP_ANY", 0): "any",
}


@dataclass(slots=True)
class CameraInfo:
    index: int
    backend: int
    backend_name: str
    name: str


def default_backends() -> list[int]:
    system = platform.system()
    if system == "Windows":
        return [cv2.CAP_MSMF, cv2.CAP_DSHOW]
    if system == "Linux":
        return [cv2.CAP_ARAVIS, cv2.CAP_V4L2]
    if system == "Darwin":
        return [cv2.CAP_AVFOUNDATION]
    return [cv2.CAP_ANY]


def discover_cameras(max_index: int = 5, timeout_ms: int = 3000) -> list[CameraInfo]:
    found: list[CameraInfo] = []
    seen: set[tuple[int, int]] = set()
    for backend in default_backends():
        if _enumerate_cameras is not None:
            try:
                for item in _enumerate_cameras(backend):
                    key = (int(item.index), backend)
                    if key not in seen:
                        seen.add(key)
                        found.append(CameraInfo(int(item.index), backend, BACKEND_NAMES[backend], item.name))
                continue
            except Exception:
                pass
        for index in range(max_index):
            cap = cv2.VideoCapture(index, backend, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, timeout_ms])
            opened = cap.isOpened()
            cap.release()
            if opened:
                key = (index, backend)
                if key not in seen:
                    seen.add(key)
                    found.append(CameraInfo(index, backend, BACKEND_NAMES[backend], f"camera {index}"))
    return found


def open_camera(
    index: int,
    backend: int | None = None,
    width: int | None = None,
    height: int | None = None,
    timeout_ms: int = 3000,
) -> cv2.VideoCapture:
    backend = backend if backend is not None else default_backends()[0]
    params: list[int] = []
    if hasattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC"):
        params.extend([cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, timeout_ms])
    cap = cv2.VideoCapture(index, backend, params)
    if not cap.isOpened():
        cap.release()
        raise RuntimeError(f"无法打开相机 {index}（{BACKEND_NAMES.get(backend, backend)}）")
    if width is not None:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    if height is not None:
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    return cap


def save_bmp_raw(path: Path | str, frame: np.ndarray) -> dict:
    """保存 OpenCV 返回帧为未压缩 BMP。

    第一版不做像素位深伪装：OpenCV/后端返回 uint8 BGR 时保存 8-bit；元数据记录实际 dtype。
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if frame.dtype != np.uint8:
        raise RuntimeError(
            f"当前 backend 返回 {frame.dtype}，OpenCV BMP 保存第一版只接受 uint8；"
            "请记录元数据或等待 GenICam/Aravis 原生位深版本"
        )
    params = [cv2.IMWRITE_BMP_COMPRESSION, cv2.IMWRITE_BMP_COMPRESSION_RGB]
    if not cv2.imwrite(str(target), frame, params):
        raise RuntimeError(f"BMP 写入失败：{target}")
    return {
        "path": str(target),
        "width": int(frame.shape[1]),
        "height": int(frame.shape[0]),
        "channels": 1 if frame.ndim == 2 else int(frame.shape[2]),
        "dtype": str(frame.dtype),
        "compression": "none",
    }
