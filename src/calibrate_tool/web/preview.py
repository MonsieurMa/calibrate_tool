from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from ..boards import detect_board
from ..models import BoardConfig
from ..quality import evaluate_detection

PREVIEW_MAX_SIDE = 1280
JPEG_QUALITY = 85


@dataclass(slots=True)
class CameraFrame:
    """一帧采集结果：``raw`` 是全分辨率原始帧，``jpeg`` 是仅供显示的预览帧。"""

    seq: int
    raw: np.ndarray
    jpeg: bytes
    preview_width: int
    preview_height: int
    scale: float
    detection: dict
    overlay: dict


def detection_payload(detection, scale: float) -> dict:
    """检测结果 → JSON 友好字典；坐标按 ``scale`` 缩放（预览用）。"""
    if detection.detection is None:
        return {"ok": False, "message": detection.message, "points": [], "ids": []}
    points = np.asarray(detection.detection.image_points, np.float64).reshape(-1, 2) * scale
    ids = (
        np.asarray(detection.detection.charuco_ids).ravel().tolist()
        if detection.detection.charuco_ids is not None
        else []
    )
    return {
        "ok": True,
        "message": detection.message,
        "points": [[round(float(x), 2), round(float(y), 2)] for x, y in points]
        if scale < 1.0
        else points.tolist(),
        "ids": [int(item) for item in ids],
    }


def build_frame(seq: int, raw: np.ndarray, board_config: BoardConfig, min_area_ratio: float) -> CameraFrame:
    height, width = raw.shape[:2]
    scale = min(1.0, PREVIEW_MAX_SIDE / max(width, height))
    preview = raw if scale >= 1.0 else cv2.resize(raw, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, encoded = cv2.imencode(
        ".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY]
    )
    if not ok:
        raise RuntimeError("预览帧 JPEG 编码失败")
    detection = detect_board(raw, board_config)
    full_resolution = detection_payload(detection, 1.0)
    overlay = detection_payload(detection, scale) if scale < 1.0 else dict(full_resolution)
    if detection.ok and detection.detection is not None:
        sharpness, area, spread, reason = evaluate_detection(
            raw, detection.detection, board_config, (width, height), min_area_ratio
        )
        overlay.update(
            sharpness=round(float(sharpness), 3),
            area_ratio=round(float(area), 4),
            spread=round(float(spread), 4),
            accepted=reason is None,
            rejection_reason=reason,
        )
    return CameraFrame(
        seq=seq,
        raw=raw,
        jpeg=encoded.tobytes(),
        preview_width=int(preview.shape[1]),
        preview_height=int(preview.shape[0]),
        scale=scale,
        detection=full_resolution,
        overlay=overlay,
    )
