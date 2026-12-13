from __future__ import annotations

import time

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from calibrate_tool.boards import detect_board
from calibrate_tool.calibration import calibrate_nine_point, calibrate_stereo
from calibrate_tool.hand_eye import solve_target_poses
from calibrate_tool.models import BoardConfig, BoardKind, DistortionModel
from calibrate_tool.nine_point import default_lattice, grid_points
from calibrate_tool.sample_data import generate_mono_sample_set, generate_stereo_sample_set
from calibrate_tool.web.app import create_app
from calibrate_tool.web.users import USER_ID_HEADER

BOARD = BoardConfig(kind=BoardKind.CHESSBOARD, rows=6, cols=9, square_size_mm=20.0)

FISHEYE_K = np.array([[900.0, 0.0, 640.0], [0.0, 910.0, 480.0], [0.0, 0.0, 1.0]])
FISHEYE_D = np.array([0.06, -0.02, 0.004, -0.001])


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


def test_nine_point_with_fisheye_reference_recovers_pinhole_projection() -> None:
    """引用 fisheye 内参：去畸变必须按鱼眼模型进行，fit 点与理想针孔投影逐点一致（< 1e-6 px）。"""
    rvec = np.asarray([-0.15, 0.1, 0.05], np.float64).reshape(3, 1)
    tvec = np.asarray([-80.0, -60.0, 700.0], np.float64).reshape(3, 1)
    board_mm = np.asarray(
        [[col * 20.0, row * 20.0, 0.0] for row in range(3) for col in range(3)], np.float64
    )
    image_points, _ = cv2.fisheye.projectPoints(
        board_mm.reshape(-1, 1, 3), rvec, tvec, FISHEYE_K, FISHEYE_D.reshape(-1, 1, 1)
    )
    platform_points = board_mm[:, :2] + np.array([120.0, 50.0])

    output = calibrate_nine_point(
        image_points.reshape(-1, 2), platform_points,
        intrinsics=(FISHEYE_K, FISHEYE_D, DistortionModel.FISHEYE.value),
    )
    pinhole, _ = cv2.projectPoints(board_mm.reshape(-1, 1, 3), rvec, tvec, FISHEYE_K, None)
    np.testing.assert_allclose(output.data["fit_image_points"], pinhole.reshape(-1, 2), atol=1e-6)


def test_hand_eye_target_poses_with_fisheye_reference_match_truth() -> None:
    """引用 fisheye 内参：先按鱼眼模型去畸变再 PnP，标定板位姿与真值差 < 1e-6。"""
    board_mm = np.asarray(
        [[col * 20.0, row * 20.0, 0.0] for row in range(6) for col in range(9)], np.float64
    )
    poses = [
        (np.asarray([-0.2, 0.12, 0.06]), np.asarray([-90.0, -70.0, 720.0])),
        (np.asarray([0.18, -0.1, 0.28]), np.asarray([-60.0, -40.0, 660.0])),
    ]
    objects, images = [], []
    for rvec, tvec in poses:
        projected, _ = cv2.fisheye.projectPoints(
            board_mm.reshape(-1, 1, 3), rvec.reshape(3, 1), tvec.reshape(3, 1),
            FISHEYE_K, FISHEYE_D.reshape(-1, 1, 1),
        )
        objects.append(board_mm)
        images.append(projected.reshape(-1, 2))

    rvecs, tvecs = solve_target_poses(
        objects, images, FISHEYE_K, FISHEYE_D, DistortionModel.FISHEYE.value
    )
    for (truth_rvec, truth_tvec), rvec, tvec in zip(poses, rvecs, tvecs, strict=True):
        rotation_error = np.abs(
            cv2.Rodrigues(np.asarray(rvec, np.float64))[0] - cv2.Rodrigues(truth_rvec.reshape(3, 1))[0]
        ).max()
        assert rotation_error < 1e-6
        assert np.linalg.norm(np.asarray(tvec, np.float64).ravel() - truth_tvec) < 1e-6


def _run_job(client: TestClient, headers: dict, kind: str, payload: dict) -> dict:
    created = client.post("/api/jobs", json={"kind": kind, "payload": payload}, headers=headers)
    assert created.status_code == 202, created.text
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        snapshot = client.get(f"/api/jobs/{created.json()['id']}", headers=headers).json()
        if snapshot["status"] in ("done", "failed"):
            return snapshot
        time.sleep(0.05)
    raise AssertionError("任务超时")


def test_stereo_referenced_intrinsics_with_mismatched_distortion_model_fail(tmp_path) -> None:
    """双目引用的畸变模型与本次所选不一致时必须报错，不继续计算。"""
    client = TestClient(create_app(tmp_path))
    headers = {USER_ID_HEADER: client.post("/api/users").json()["id"]}
    session_id = client.post("/api/sessions", headers=headers).json()["id"]
    base = f"/api/sessions/{session_id}"

    # 先用鱼眼模型标定一版张氏结果作为引用来源
    assert client.post(f"{base}/mono/sample-data", json={"seed": 7}, headers=headers).status_code == 201
    assert client.put(f"{base}/mono/config", json={"model": "fisheye"}, headers=headers).status_code == 200
    mono_final = _run_job(client, headers, "mono.calibrate", {"session_id": session_id})
    assert mono_final["status"] == "done", mono_final
    fisheye_result_id = mono_final["result"]["id"]

    assert client.post(f"{base}/stereo/sample-data", json={"seed": 5, "pair_count": 4}, headers=headers).status_code == 201
    source = {"kind": "result", "result_id": fisheye_result_id, "text": ""}
    assert client.put(
        f"{base}/stereo/config",
        json={"left_intrinsics_source": source, "right_intrinsics_source": source, "intrinsics_mode": "fix"},
        headers=headers,
    ).status_code == 200
    final = _run_job(client, headers, "stereo.calibrate", {"session_id": session_id})
    assert final["status"] == "failed", final
    assert "畸变模型" in final["error"] and "不一致" in final["error"]
