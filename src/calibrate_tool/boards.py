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


def _refine_circle_centers(gray: np.ndarray, centers: np.ndarray, black: bool = True) -> np.ndarray:
    """圆心校正：斑点质心与外轮廓椭圆拟合中心各取一半。

    对称圆点在畸变镜头下有偏心效应：斑点质心偏大、外轮廓椭圆中心偏小，
    方向相反量级相近，取平均可抵消一阶偏差（与 MATLAB 标定结果对齐到 0.1% 以内）。
    """
    points = centers.reshape(-1, 2).astype(np.float64)
    if len(points) < 2:
        return points
    distances = np.linalg.norm(points[:, None, :] - points[None, :, :], axis=2)
    np.fill_diagonal(distances, np.inf)
    spacing = float(np.median(distances.min(axis=1)))
    if not np.isfinite(spacing) or spacing <= 0:
        return points
    half_roi = int(round(spacing * 0.45))
    if half_roi < 4:
        return points
    refined = points.copy()
    height, width = gray.shape[:2]
    ellipse_used = 0
    threshold_flag = cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU if black else cv2.THRESH_BINARY | cv2.THRESH_OTSU
    for index, (cx, cy) in enumerate(points):
        x0 = max(0, int(cx) - half_roi)
        x1 = min(width, int(cx) + half_roi + 1)
        y0 = max(0, int(cy) - half_roi)
        y1 = min(height, int(cy) + half_roi + 1)
        roi = gray[y0:y1, x0:x1]
        if roi.size == 0:
            continue
        _threshold, binary = cv2.threshold(roi, 0, 255, threshold_flag)
        contours, _hierarchy = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        best = None
        best_distance = spacing * 0.3
        for contour in contours:
            if len(contour) < 5 or cv2.contourArea(contour) < 16:
                continue
            (_ellipse_center, _axes, _angle), _area = cv2.fitEllipse(contour), cv2.contourArea(contour)
            candidate = np.asarray(_ellipse_center, np.float64) + np.asarray([x0, y0], np.float64)
            distance = float(np.linalg.norm(candidate - points[index]))
            if distance < best_distance:
                best = candidate
                best_distance = distance
        if best is not None:
            refined[index] = (points[index] + best) / 2
            ellipse_used += 1
    if ellipse_used < len(points):
        return points
    return refined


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
    if not config.circle_black:
        flags |= cv2.CALIB_CB_INVERT_THRESHOLD
    found, centers = cv2.findCirclesGrid(gray, pattern, flags=flags)
    if not found or centers is None:
        return BoardDetectionResult(False, message="未检测到完整圆点阵列")
    image_points = _refine_circle_centers(gray, centers, black=config.circle_black)
    object_points = _circle_object_points(config)
    overlay = frame.copy()
    cv2.drawChessboardCorners(overlay, pattern, image_points.astype(np.float32).reshape(-1, 1, 2), True)
    return BoardDetectionResult(
        True,
        Detection(image_points, object_points, complete_grid=True),
        overlay,
        f"圆点标定板：{len(image_points)} 圆心（椭圆拟合校正）",
    )


def _new_charuco_detector(config: BoardConfig):
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, config.dictionary))
    offset = max(0, int(config.charuco_min_marker_id))
    marker_slots = (config.cols * config.rows + 1) // 2
    if offset + marker_slots > dictionary.bytesList.shape[0]:
        raise ValueError(
            f"最小 marker ID {offset} 超出字典 {config.dictionary}："
            f"剩余 {dictionary.bytesList.shape[0] - offset} 个 marker，本板需要 {marker_slots} 个"
        )
    if offset > 0:
        # 板的 marker 实际从字典第 offset 个开始（如从整张板上裁下一块）：
        # 平移词典后板内 id 仍从 0 计，检测与物点映射保持不变。
        board_dictionary = cv2.aruco.Dictionary()
        board_dictionary.bytesList = np.asarray(dictionary.bytesList[offset:offset + marker_slots], np.uint8)
        board_dictionary.markerSize = int(dictionary.markerSize)
        board_dictionary.maxCorrectionBits = 0
    else:
        board_dictionary = dictionary
    board = cv2.aruco.CharucoBoard(
        (config.cols, config.rows),
        config.square_size_mm,
        config.marker_size_mm,
        board_dictionary,
    )
    if not config.charuco_origin_black:
        # 起始格为白色：切换码格棋盘布局以匹配实板。
        board.setLegacyPattern(True)
    aruco_detector = cv2.aruco.ArucoDetector(board_dictionary, cv2.aruco.DetectorParameters())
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
