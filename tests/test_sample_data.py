from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from calibrate_tool.boards import detect_board
from calibrate_tool.calibration import calibrate_mono, calibrate_stereo
from calibrate_tool.hand_eye import PoseInputConfig, calibrate_hand_eye, parse_pose_text, solve_target_poses
from calibrate_tool.models import BoardConfig, BoardKind, DistortionModel, HandEyeType
from calibrate_tool.sample_data import (
    generate_mono_sample_set,
    generate_stereo_sample_set,
    generate_hand_eye_sample_set,
    write_sample_set,
)
from calibrate_tool.web.app import create_app
from calibrate_tool.web.users import USER_ID_HEADER


def test_mono_sample_views_recover_ground_truth_intrinsics() -> None:
    """示例图按真实相机模型合成：走真实检测 + 张氏标定后，内参必须逼近已知真值。"""
    board = BoardConfig(kind=BoardKind.CHESSBOARD, rows=6, cols=9, square_size_mm=20.0)
    sample_set = generate_mono_sample_set(board, seed=7, view_count=12)
    truth = sample_set.truth

    objects, images = [], []
    for view in sample_set.views:
        result = detect_board(view.image, board)
        assert result.ok, result.message
        objects.append(result.detection.object_points)
        images.append(result.detection.image_points)

    output = calibrate_mono(objects, images, sample_set.frame_size, DistortionModel.STANDARD_5)
    estimated = output.data["camera_matrix"]
    width, height = sample_set.frame_size
    assert estimated[0, 0] == pytest.approx(truth.camera_matrix[0, 0], rel=0.02)
    assert estimated[1, 1] == pytest.approx(truth.camera_matrix[1, 1], rel=0.02)
    assert estimated[0, 2] == pytest.approx(width / 2, abs=0.02 * width)
    assert estimated[1, 2] == pytest.approx(height / 2, abs=0.02 * height)
    assert output.rms < 0.5
    # 每个视图的板位姿应与真值一致：旋转差 < 0.5°、平移差 < 1 mm。
    # 真值位姿按 detect_board 返回的角点顺序改写（sample_data 内部做对称性配对），估计值应直接吻合。
    for estimated_rvec, estimated_tvec, view in zip(
        output.data["rvecs"], output.data["tvecs"], sample_set.views, strict=True
    ):
        relative = cv2.Rodrigues(estimated_rvec)[0].T @ cv2.Rodrigues(view.rvec)[0]

        def angle(matrix: np.ndarray) -> float:
            return float(np.degrees(np.arccos(np.clip((np.trace(matrix) - 1) / 2, -1, 1))))

        assert angle(relative) < 0.5
        assert np.linalg.norm(estimated_tvec.ravel() - view.tvec) < 1.0


@pytest.mark.parametrize(
    "board",
    [
        BoardConfig(kind=BoardKind.CIRCLES, rows=5, cols=8, square_size_mm=20.0),
        BoardConfig(kind=BoardKind.CIRCLES, rows=5, cols=8, square_size_mm=20.0, asymmetric=True),
        BoardConfig(kind=BoardKind.CHARUCO, rows=5, cols=7, square_size_mm=30.0, marker_size_mm=22.0),
    ],
    ids=["circles", "asymmetric-circles", "charuco"],
)
def test_every_board_kind_recoveres_ground_truth_intrinsics(board: BoardConfig) -> None:
    """三种标定板的纹理→毫米映射都必须正确：合成 → 检测 → 张氏，内参逼近真值。"""
    sample_set = generate_mono_sample_set(board, seed=11, view_count=10)
    objects, images = [], []
    for view in sample_set.views:
        result = detect_board(view.image, board)
        assert result.ok, result.message
        objects.append(result.detection.object_points)
        images.append(result.detection.image_points)
    output = calibrate_mono(objects, images, sample_set.frame_size, DistortionModel.STANDARD_5)
    estimated = output.data["camera_matrix"]
    assert estimated[0, 0] == pytest.approx(sample_set.truth.camera_matrix[0, 0], rel=0.03)
    assert output.rms < 0.6
    if board.kind == BoardKind.CHARUCO:
        # ChArUco 角点 id 唯一、无对称歧义：tvec 逼近真值才能证明纹理原点偏移正确。
        for estimated_tvec, view in zip(output.data["tvecs"], sample_set.views, strict=True):
            assert np.allclose(estimated_tvec.ravel(), view.tvec, atol=1.0)


def test_sample_set_is_reproducible_for_a_seed_and_writes_ground_truth(tmp_path: Path) -> None:
    board = BoardConfig(kind=BoardKind.CHESSBOARD, rows=5, cols=8)
    first = generate_mono_sample_set(board, seed=3, view_count=4)
    second = generate_mono_sample_set(board, seed=3, view_count=4)
    for left, right in zip(first.views, second.views, strict=True):
        assert np.array_equal(left.image, right.image)
    assert generate_mono_sample_set(board, seed=4, view_count=4).views[0].image.tobytes() != first.views[0].image.tobytes()

    manifest = write_sample_set(first, tmp_path)
    assert manifest.ground_truth_path.is_file()
    assert len(list((tmp_path / "mono").glob("*.bmp"))) == 4
    assert cv2.imread(str(tmp_path / "mono" / first.views[0].file_name), cv2.IMREAD_UNCHANGED) is not None


def test_stereo_sample_set_recoveres_known_baseline() -> None:
    """双目示例：右相机相对左相机沿 x 平移 60 mm；走真实双目标定应恢复这一基线。"""
    board = BoardConfig(kind=BoardKind.CHESSBOARD, rows=6, cols=9, square_size_mm=20.0)
    sample_set = generate_stereo_sample_set(board, seed=5, pair_count=8, baseline_mm=60.0)
    # OpenCV 约定 P_right = R·P_left + T：右相机在 +x 处 ⇒ T = (-60, 0, 0)
    assert sample_set.truth.translation == pytest.approx((-60.0, 0.0, 0.0), abs=1e-9)

    objects, lefts, rights = [], [], []
    for pair in sample_set.pairs:
        left = detect_board(pair.left.image, board)
        right = detect_board(pair.right.image, board)
        assert left.ok and right.ok, (left.message, right.message)
        objects.append(left.detection.object_points)
        lefts.append(left.detection.image_points)
        rights.append(right.detection.image_points)
    output = calibrate_stereo(objects, lefts, rights, sample_set.frame_size, DistortionModel.STANDARD_5)
    assert output.data["translation"].ravel() == pytest.approx((-60.0, 0.0, 0.0), abs=2.0)
    assert np.allclose(output.data["rotation"], np.eye(3), atol=0.02)


@pytest.mark.parametrize("eye", [HandEyeType.EYE_IN_HAND, HandEyeType.EYE_TO_HAND], ids=["in-hand", "to-hand"])
def test_hand_eye_sample_set_recoveres_known_transform(eye: HandEyeType) -> None:
    """手眼示例：已知手眼矩阵与法兰位姿合成图像；走真实 PnP + 手眼标定应恢复该矩阵。"""
    board = BoardConfig(kind=BoardKind.CHESSBOARD, rows=6, cols=9, square_size_mm=20.0)
    sample_set = generate_hand_eye_sample_set(eye, board, seed=9, pose_count=8)
    truth = sample_set.truth
    rotations, translations = parse_pose_text(sample_set.pose_text, PoseInputConfig())
    assert len(rotations) == 8

    objects, images = [], []
    for view in sample_set.views:
        result = detect_board(view.image, board)
        assert result.ok, result.message
        objects.append(result.detection.object_points)
        images.append(result.detection.image_points)
    rvecs, tvecs = solve_target_poses(objects, images, truth.camera_matrix, truth.distortion)
    output = calibrate_hand_eye(eye, "CALIB_HAND_EYE_TSAI", rotations, translations, rvecs, tvecs)
    assert output.data["translation"].ravel() == pytest.approx(truth.translation, abs=1.0)
    relative = output.data["rotation"].T @ truth.rotation
    angle = np.degrees(np.arccos(np.clip((np.trace(relative) - 1) / 2, -1, 1)))
    assert angle < 0.5
