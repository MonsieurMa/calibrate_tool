from __future__ import annotations

import cv2
import numpy as np

from .models import BoardConfig, Detection


def sharpness(gray_or_frame: np.ndarray) -> float:
    gray = gray_or_frame
    if gray.ndim == 3:
        gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
    # OpenCV 5 直接返回 numpy 数组，不再提供 cv::Scalar 风格的 .variance()。
    variance = float(np.var(cv2.Laplacian(gray, cv2.CV_64F)))
    # 分辨率归一化，避免同一场景因分辨率变大而“变清晰”。
    pixels = max(1, gray.shape[0] * gray.shape[1])
    return float(variance / pixels * 1_000_000)


def area_ratio(detection: Detection, frame_size: tuple[int, int]) -> float:
    if detection.point_count < 3:
        return 0.0
    points = detection.image_points.astype(np.float32)
    hull = cv2.convexHull(points)
    board_area = max(1.0, float(cv2.contourArea(hull)))
    frame_area = float(frame_size[0] * frame_size[1])
    return board_area / frame_area


def evaluate_detection(
    gray_or_frame: np.ndarray,
    detection: Detection,
    config: BoardConfig,
    frame_size: tuple[int, int],
    min_area_ratio: float,
) -> tuple[float, float, float, str | None]:
    """返回 sharpness, area_ratio, spread, rejection_reason。"""
    sharp = sharpness(gray_or_frame)
    ratio = area_ratio(detection, frame_size)
    spread = detection.spread_ratio(frame_size)
    reasons: list[str] = []
    if sharp < 10.0:
        reasons.append("图像偏模糊")
    if ratio < min_area_ratio:
        reasons.append("标定板面积过小")
    min_points = config.charuco_min_corners if config.kind.value == "charuco" else 12
    if detection.point_count < min_points:
        reasons.append("可用角点过少")
    if spread < 0.25:
        reasons.append("角点空间分布过窄")
    return sharp, ratio, spread, "; ".join(reasons) if reasons else None
