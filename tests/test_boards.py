import cv2
import numpy as np

from calibrate_tool.boards import detect_board
from calibrate_tool.models import BoardConfig, BoardKind


def test_board_config_coerces_kind_from_plain_string() -> None:
    """Qt 的 QVariant 会把 str 枚举降级成 str，配置必须能还原。"""
    config = BoardConfig(kind="circles")
    assert config.kind is BoardKind.CIRCLES


def make_chessboard() -> np.ndarray:
    image = np.full((900, 1200), 255, np.uint8)
    square = 100
    # OpenCV 的 patternSize 是内角点数：9x12 个方格产生 8x11 个内角点。
    for row in range(9):
        for col in range(12):
            if (row + col) % 2 == 0:
                y0, x0 = row * square, col * square
                image[y0:y0 + square, x0:x0 + square] = 0
    return image


def test_chessboard_detection() -> None:
    config = BoardConfig(kind=BoardKind.CHESSBOARD, rows=8, cols=11, square_size_mm=25)
    result = detect_board(make_chessboard(), config)
    assert result.ok
    assert result.detection is not None
    assert result.detection.point_count == 8 * 11


def test_charuco_partial_detection() -> None:
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_5X5_250)
    board = cv2.aruco.CharucoBoard((7, 5), 20.0, 12.0, dictionary)
    image = board.generateImage((1200, 900))
    config = BoardConfig(
        kind=BoardKind.CHARUCO,
        rows=5,
        cols=7,
        square_size_mm=20.0,
        marker_size_mm=12.0,
        charuco_min_markers=6,
        charuco_min_corners=8,
    )
    result = detect_board(image, config)
    assert result.ok
    assert result.detection is not None
    assert result.detection.complete_grid is False
    assert result.detection.point_count >= 8


def test_circles_detection() -> None:
    image = np.full((900, 1200, 3), 255, np.uint8)
    config = BoardConfig(kind=BoardKind.CIRCLES, rows=4, cols=11, square_size_mm=20.0)
    square_px = 100
    for row in range(config.rows):
        for col in range(config.cols):
            center = (
                50 + col * square_px,
                100 + row * square_px,
            )
            cv2.circle(image, center, 24, (0, 0, 0), -1, cv2.LINE_AA)
    result = detect_board(image, config)
    assert result.ok
    assert result.detection is not None
    assert result.detection.point_count == config.rows * config.cols


def test_asymmetric_circles_object_points_offset_alternating_rows() -> None:
    config = BoardConfig(
        kind=BoardKind.CIRCLES,
        # OpenCV 的非对称圆点拓扑要求行数为奇数，偶数行无法闭合网格。
        rows=5,
        cols=11,
        square_size_mm=20.0,
        asymmetric=True,
    )
    image = np.full((700, 1300, 3), 255, np.uint8)
    square_px = 100
    for row in range(config.rows):
        for col in range(config.cols):
            center = (
                100 + col * square_px + (50 if row % 2 else 0),
                100 + row * square_px,
            )
            cv2.circle(image, center, 24, (0, 0, 0), -1, cv2.LINE_AA)
    result = detect_board(image, config)
    assert result.ok
    assert result.detection is not None
    object_points = result.detection.object_points
    assert np.allclose(object_points[0], [0.0, 0.0, 0.0])
    assert np.allclose(object_points[1], [20.0, 0.0, 0.0])
    assert np.allclose(object_points[config.cols], [10.0, 20.0, 0.0])


def test_asymmetric_circles_with_even_rows_reports_actionable_error() -> None:
    config = BoardConfig(
        kind=BoardKind.CIRCLES,
        rows=4,
        cols=11,
        square_size_mm=20.0,
        asymmetric=True,
    )
    image = np.full((600, 1300, 3), 255, np.uint8)
    for row in range(config.rows):
        for col in range(config.cols):
            center = (
                100 + col * 100 + (50 if row % 2 else 0),
                100 + row * 100,
            )
            cv2.circle(image, center, 24, (0, 0, 0), -1, cv2.LINE_AA)
    result = detect_board(image, config)
    assert not result.ok
    assert "奇数行" in result.message
