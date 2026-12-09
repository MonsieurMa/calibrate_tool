from __future__ import annotations

import cv2
import numpy as np
import pytest

from calibrate_tool.boards import detect_board
from calibrate_tool.calibration import calibrate_nine_point, calibrate_stereo
from calibrate_tool.models import BoardConfig, BoardKind, DistortionModel
from calibrate_tool.nine_point import default_lattice, grid_points
from calibrate_tool.sample_data import generate_mono_sample_set, generate_stereo_sample_set

BOARD = BoardConfig(kind=BoardKind.CHESSBOARD, rows=6, cols=9, square_size_mm=20.0)


def _planar_scene():
    """一张带畸变的板图：默认 3×3 子格作为 9 点，板原点在平台上位于 (120, 50) mm。"""
    sample_set = generate_mono_sample_set(BOARD, seed=21, view_count=1)
    view = sample_set.views[0]
    result = detect_board(view.image, BOARD)
    assert result.ok
    points = grid_points(result.detection, BOARD)
    lattice = default_lattice(points)
    offset = np.array([120.0, 50.0])  # 板原点在平台上的位置（mm）
    return sample_set, view, result, points, lattice, offset


def _mm(point, board: BoardConfig) -> tuple[float, float]:
    return point.col * board.square_size_mm, point.row * board.square_size_mm


def test_nine_point_with_intrinsics_undistorts_image_points_before_homography() -> None:
    """启用内参后：H 作用于去畸变坐标；对未参与拟合的角点，映射误差应远小于不去畸变。"""
    sample_set, view, result, points, lattice, offset = _planar_scene()
    truth = sample_set.truth
    image_points = np.array([point.xy for point in lattice], np.float64)
    platform_points = np.array([_mm(point, BOARD) for point in lattice], np.float64) + offset

    raw = calibrate_nine_point(image_points, platform_points)
    undistorted = calibrate_nine_point(
        image_points, platform_points, intrinsics=(truth.camera_matrix, truth.distortion)
    )
    assert undistorted.data["undistorted"] is True
    assert np.array_equal(undistorted.data["camera_matrix"], truth.camera_matrix)
    assert raw.data.get("undistorted") is not True

    # 留出点：不在这 9 个点里的其他角点。
    held_out = [point for point in points if point not in lattice]
    held_image = np.array([point.xy for point in held_out], np.float64)
    held_platform = np.array([_mm(point, BOARD) for point in held_out], np.float64) + offset

    def worst_error(output, pixels: np.ndarray) -> float:
        mapped = cv2.perspectiveTransform(pixels.reshape(-1, 1, 2), output.data["homography"]).reshape(-1, 2)
        return float(np.linalg.norm(mapped - held_platform, axis=1).max())

    undistorted_pixels = cv2.undistortPoints(
        held_image.reshape(-1, 1, 2), truth.camera_matrix, truth.distortion, P=truth.camera_matrix
    ).reshape(-1, 2)
    error_with = worst_error(undistorted, undistorted_pixels)
    error_without = worst_error(raw, held_image)
    assert error_with < 0.05
    assert error_without > 10 * error_with


def test_stereo_fixed_intrinsics_are_reused_verbatim() -> None:
    """固定内参只解外参：输出 K/d 与引用值逐元素相同，基线仍能恢复。"""
    sample_set = generate_stereo_sample_set(BOARD, seed=5, pair_count=8, baseline_mm=60.0)
    truth = sample_set.truth
    objects, lefts, rights = [], [], []
    for pair in sample_set.pairs:
        left = detect_board(pair.left.image, BOARD)
        right = detect_board(pair.right.image, BOARD)
        objects.append(left.detection.object_points)
        lefts.append(left.detection.image_points)
        rights.append(right.detection.image_points)
    reference = (truth.camera_matrix, truth.distortion)

    fixed = calibrate_stereo(
        objects, lefts, rights, sample_set.frame_size, DistortionModel.STANDARD_5,
        left_intrinsics=reference, right_intrinsics=reference, intrinsics_mode="fix",
    )
    assert np.array_equal(fixed.data["left_camera_matrix"], truth.camera_matrix)
    assert np.array_equal(fixed.data["left_distortion"], truth.distortion)
    assert fixed.data["translation"].ravel() == pytest.approx((-60.0, 0.0, 0.0), abs=2.0)
    # 每对图的板位姿（左相机坐标系）与每视图误差也要带出来，供 3D“本次结果”展示。
    assert len(fixed.data["rvecs"]) == 8 and len(fixed.data["tvecs"]) == 8
    assert len(fixed.per_view_errors) == 8 and max(fixed.per_view_errors) < 0.5
    center_mm = np.array([(BOARD.cols - 1) * BOARD.square_size_mm / 2, (BOARD.rows - 1) * BOARD.square_size_mm / 2, 0.0])
    rotation = cv2.Rodrigues(np.asarray(fixed.data["rvecs"][0], np.float64))[0]
    board_center_left = rotation @ center_mm + np.asarray(fixed.data["tvecs"][0], np.float64).ravel()
    truth_rotation = cv2.Rodrigues(sample_set.pairs[0].left.rvec)[0]
    truth_center = truth_rotation @ center_mm + sample_set.pairs[0].left.tvec
    assert np.linalg.norm(board_center_left - truth_center) < 5.0  # mm


def test_stereo_guess_intrinsics_are_refined_toward_truth() -> None:
    """初值模式：故意把 fx 抬高 8%，结果应比初值更接近真值。"""
    sample_set = generate_stereo_sample_set(BOARD, seed=5, pair_count=8, baseline_mm=60.0)
    truth = sample_set.truth
    objects, lefts, rights = [], [], []
    for pair in sample_set.pairs:
        left = detect_board(pair.left.image, BOARD)
        right = detect_board(pair.right.image, BOARD)
        objects.append(left.detection.object_points)
        lefts.append(left.detection.image_points)
        rights.append(right.detection.image_points)
    guess = truth.camera_matrix.copy()
    guess[0, 0] *= 1.08
    guess[1, 1] *= 1.08
    guess_fx = guess[0, 0]  # OpenCV 在 guess 模式下会原地改写传入的 K，先快照
    reference = (guess, truth.distortion)

    refined = calibrate_stereo(
        objects, lefts, rights, sample_set.frame_size, DistortionModel.STANDARD_5,
        left_intrinsics=reference, right_intrinsics=reference, intrinsics_mode="guess",
    )
    estimated_fx = refined.data["left_camera_matrix"][0, 0]
    truth_fx = truth.camera_matrix[0, 0]
    assert abs(estimated_fx - truth_fx) < 0.5 * abs(guess_fx - truth_fx)
