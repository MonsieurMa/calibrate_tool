from __future__ import annotations

import logging
from dataclasses import dataclass

import cv2
import numpy as np

from .models import BoardConfig, BoardKind, Detection

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class BoardDetectionResult:
    ok: bool
    detection: Detection | None = None
    overlay: np.ndarray | None = None
    message: str = ""


def _gray(frame: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame


def _chessboard_object_points(config: BoardConfig) -> np.ndarray:
    square = config.square_size_mm
    points = np.zeros((config.rows * config.cols, 3), np.float32)
    points[:, :2] = np.mgrid[0:config.cols, 0:config.rows].T.reshape(-1, 2) * square
    return points


def _circle_object_points(config: BoardConfig) -> np.ndarray:
    spacing = config.square_size_mm
    xs, ys = np.meshgrid(
        np.arange(config.cols, dtype=np.float64),
        np.arange(config.rows, dtype=np.float64),
    )
    if config.asymmetric:
        # 非对称圆点标定板：奇数行整体右移半个间距。
        xs[1::2, :] += 0.5
    points = np.column_stack([xs.ravel() * spacing, ys.ravel() * spacing, np.zeros(xs.size)])
    return points.astype(np.float32)


def _charuco_object_points(
    config: BoardConfig, ids: np.ndarray
) -> np.ndarray:
    side = config.square_size_mm
    corners_x = config.cols - 1
    points = np.zeros((len(ids), 3), np.float32)
    for index, marker_id in enumerate(np.asarray(ids).ravel()):
        col = int(marker_id) % corners_x
        row = int(marker_id) // corners_x
        points[index] = [col * side, row * side, 0.0]
    return points


def _detect_chessboard(
    frame: np.ndarray, gray: np.ndarray, config: BoardConfig
) -> BoardDetectionResult:
    pattern = (config.cols, config.rows)
    found, corners = cv2.findChessboardCornersSB(
        gray,
        pattern,
        flags=cv2.CALIB_CB_ACCURACY,
    )
    if not found and corners is None:
        found, corners = cv2.findChessboardCorners(
            gray,
            pattern,
            cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE,
        )
        if found:
            criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.001)
            corners = cv2.cornerSubPix(gray, corners, (11, 11), (-1, -1), criteria)
    if not found:
        return BoardDetectionResult(False, message="未检测到完整棋盘格")
    object_points = _chessboard_object_points(config)
    image_points = corners.reshape(-1, 2).astype(np.float64)
    overlay = frame.copy()
    cv2.drawChessboardCorners(overlay, pattern, corners, found)
    return BoardDetectionResult(
        True,
        Detection(image_points, object_points, complete_grid=True),
        overlay,
        f"棋盘格：{len(image_points)} 角点",
    )


def _detect_circles(
    frame: np.ndarray, gray: np.ndarray, config: BoardConfig
) -> BoardDetectionResult:
    if config.asymmetric and config.rows % 2 == 0:
        return BoardDetectionResult(
            False,
            message=(
                "非对称圆点标定板需要奇数行：偶数行时首末行错位，"
                "OpenCV 无法闭合网格。请把行数改为奇数。"
            ),
        )
    pattern = (config.cols, config.rows)
    flags = cv2.CALIB_CB_CLUSTERING
    flags |= cv2.CALIB_CB_ASYMMETRIC_GRID if config.asymmetric else cv2.CALIB_CB_SYMMETRIC_GRID
    found, centers = cv2.findCirclesGrid(gray, pattern, flags=flags)
    if not found or centers is None:
        return BoardDetectionResult(False, message="未检测到完整圆点阵列")
    image_points = centers.reshape(-1, 2).astype(np.float64)
    object_points = _circle_object_points(config)
    overlay = frame.copy()
    cv2.drawChessboardCorners(overlay, pattern, centers, True)
    return BoardDetectionResult(
        True,
        Detection(image_points, object_points, complete_grid=True),
        overlay,
        f"圆点标定板：{len(image_points)} 圆心",
    )


def _new_charuco_detector(config: BoardConfig):
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, config.dictionary))
    board = cv2.aruco.CharucoBoard(
        (config.cols, config.rows),
        config.square_size_mm,
        config.marker_size_mm,
        dictionary,
    )
    aruco_detector = cv2.aruco.ArucoDetector(dictionary, cv2.aruco.DetectorParameters())
    charuco_detector = cv2.aruco.CharucoDetector(
        board,
        cv2.aruco.CharucoParameters(),
        cv2.aruco.DetectorParameters(),
    )
    return board, aruco_detector, charuco_detector


def _detect_charuco(
    frame: np.ndarray, gray: np.ndarray, config: BoardConfig
) -> BoardDetectionResult:
    _board, aruco_detector, charuco_detector = _new_charuco_detector(config)
    marker_corners, marker_ids, _rejected = aruco_detector.detectMarkers(gray)
    marker_count = 0 if marker_ids is None else len(marker_ids)
    if marker_count < config.charuco_min_markers:
        return BoardDetectionResult(
            False,
            message=f"可见 marker 不足：{marker_count}/{config.charuco_min_markers}",
        )
    charuco_corners, charuco_ids, _, _ = charuco_detector.detectBoard(gray)
    if charuco_corners is None or charuco_ids is None or len(charuco_ids) < config.charuco_min_corners:
        return BoardDetectionResult(
            False,
            message=f"ChArUco 角点不足：{0 if charuco_ids is None else len(charuco_ids)}/{config.charuco_min_corners}",
        )
    image_points = np.concatenate(charuco_corners, axis=0).reshape(-1, 2).astype(np.float64)
    object_points = _charuco_object_points(config, charuco_ids)
    overlay = frame.copy()
    cv2.aruco.drawDetectedMarkers(overlay, marker_corners, marker_ids)
    draw_corners = np.asarray(charuco_corners, np.float64).reshape(-1, 1, 2)
    cv2.aruco.drawDetectedCornersCharuco(overlay, draw_corners, charuco_ids, (0, 0, 255))
    return BoardDetectionResult(
        True,
        Detection(
            image_points,
            object_points,
            marker_ids=marker_ids,
            charuco_ids=charuco_ids,
            complete_grid=False,
        ),
        overlay,
        f"ChArUco：{marker_count} markers，{len(image_points)} 角点",
    )


def detect_board(frame: np.ndarray, config: BoardConfig) -> BoardDetectionResult:
    gray = _gray(frame)
    try:
        if config.kind == BoardKind.CHESSBOARD:
            return _detect_chessboard(frame, gray, config)
        if config.kind == BoardKind.CIRCLES:
            return _detect_circles(frame, gray, config)
        return _detect_charuco(frame, gray, config)
    except Exception as exc:
        LOGGER.exception("标定板检测失败")
        return BoardDetectionResult(False, message=f"检测异常：{exc}")
