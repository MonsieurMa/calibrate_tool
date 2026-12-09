from __future__ import annotations

import cv2
import numpy as np

from calibrate_tool.quality import area_ratio, evaluate_detection, sharpness
from calibrate_tool.models import BoardConfig, BoardKind, Detection


def test_sharpness_is_higher_for_sharp_image() -> None:
    rng = np.random.default_rng(0)
    noise = rng.integers(0, 256, (240, 320, 3), dtype=np.uint8)
    blurred = cv2.GaussianBlur(noise, (31, 31), 0)
    sharp_value = sharpness(noise)
    blurred_value = sharpness(blurred)
    assert isinstance(sharp_value, float)
    assert sharp_value > blurred_value > 0.0


def test_area_ratio_matches_board_hull() -> None:
    image_points = np.asarray([[10.0, 10.0], [110.0, 10.0], [110.0, 60.0], [10.0, 60.0]])
    detection = Detection(image_points, np.zeros((4, 3)))
    ratio = area_ratio(detection, (200, 100))
    assert ratio == np.float64(0.25)


def test_evaluate_detection_rejects_tiny_board() -> None:
    frame = np.zeros((1000, 1000, 3), np.uint8)
    image_points = np.asarray([[10.0, 10.0], [40.0, 10.0], [40.0, 40.0], [10.0, 40.0]])
    detection = Detection(image_points, np.zeros((4, 3)))
    config = BoardConfig(kind=BoardKind.CHESSBOARD, rows=2, cols=2)

    sharp, ratio, spread, reason = evaluate_detection(frame, detection, config, (1000, 1000), 0.08)

    assert ratio < 0.08
    assert reason is not None
    assert "面积过小" in reason
