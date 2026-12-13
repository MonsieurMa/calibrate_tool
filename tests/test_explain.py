from __future__ import annotations

import cv2
import numpy as np
import pytest

from calibrate_tool.boards import detect_board
from calibrate_tool.calibration import calibrate_mono, calibrate_nine_point, calibrate_stereo
from calibrate_tool.explain import stereo as explain_stereo
from calibrate_tool.explain import hand_eye as explain_hand_eye
from calibrate_tool.explain import mono as explain_mono
from calibrate_tool.explain import nine_point as explain_nine_point
from calibrate_tool.hand_eye import PoseInputConfig, calibrate_hand_eye, parse_pose_text, solve_target_poses
from calibrate_tool.models import BoardConfig, BoardKind, DistortionModel, HandEyeType
from calibrate_tool.nine_point import default_lattice, grid_points
from calibrate_tool.sample_data import generate_hand_eye_sample_set, generate_mono_sample_set, generate_stereo_sample_set

BOARD = BoardConfig(kind=BoardKind.CHESSBOARD, rows=6, cols=9, square_size_mm=20.0)


def _calibrated():
    sample_set = generate_mono_sample_set(BOARD, seed=7, view_count=12)
    objects, images = [], []
    for view in sample_set.views:
        detection = detect_board(view.image, BOARD)
        objects.append(detection.detection.object_points)
        images.append(detection.detection.image_points)
    output = calibrate_mono(objects, images, sample_set.frame_size, DistortionModel.STANDARD_5)
    return sample_set, objects, images, output


def test_mono_calibration_process_reproduces_zhang_closed_form_intrinsics() -> None:
    """标定计算过程：各视图单应 → V b=0 → 内参初值 K0（张氏闭式解），K0 应接近最终 K。"""
    sample_set, objects, images, output = _calibrated()
    process = explain_mono.calibration_process(
        objects, images, sample_set.frame_size, DistortionModel.STANDARD_5,
        final={"camera_matrix": output.data["camera_matrix"], "distortion_coefficients": output.data["distortion_coefficients"],
               "rvecs": output.data["rvecs"], "tvecs": output.data["tvecs"], "per_view_errors": output.per_view_errors},
    )
    step_ids = [step["id"] for step in process["steps"]]
    assert step_ids == ["input", "homographies", "intrinsics_initial", "refined", "extrinsics_and_errors"]
    homographies = process["steps"][1]["matrices"]
    assert len(homographies) == 12
    # 每个单应都应把该视图物点映射回图像点附近；残差主要来自镜头畸变（单应是针孔模型）。
    for view_index, homography in enumerate(homographies):
        h = np.asarray(homography["values"])
        xy = objects[view_index][:, :2].astype(np.float64)
        mapped = cv2.perspectiveTransform(xy.reshape(-1, 1, 2), h).reshape(-1, 2)
        residual = np.linalg.norm(mapped - images[view_index].reshape(-1, 2), axis=1)
        assert residual.max() < 8.0
        # 畸变随 r 增长：离画面中心远的点残差更大。
        center = np.asarray(sample_set.frame_size, np.float64) / 2.0
        radius = np.linalg.norm(images[view_index].reshape(-1, 2) - center, axis=1)
        outer, inner = residual[radius > np.median(radius)], residual[radius <= np.median(radius)]
        assert outer.mean() > inner.mean()
    k0 = np.asarray(process["steps"][2]["matrices"][0]["values"])
    k_final = output.data["camera_matrix"]
    assert k0[0, 0] == pytest.approx(k_final[0, 0], rel=0.05)
    # 闭式解的主点对噪声/畸变敏感，只是初值：允许 ~5% 画幅的偏差，由非线性精修修正。
    assert k0[0, 2] == pytest.approx(k_final[0, 2], abs=60)


def test_mono_application_process_matches_project_points() -> None:
    """应用计算过程：物点 → 旋转平移 → 归一化 → 加畸变 → 像素，最后一步必须与 cv2.projectPoints 一致。"""
    _sample_set, _objects, _images, output = _calibrated()
    point = [40.0, 60.0, 0.0]
    trace = explain_mono.application_process(
        {"camera_matrix": output.data["camera_matrix"], "distortion_coefficients": output.data["distortion_coefficients"],
         "rvecs": output.data["rvecs"], "tvecs": output.data["tvecs"]},
        view_index=3,
        point=point,
    )
    step_ids = [step["id"] for step in trace["steps"]]
    assert step_ids == ["input", "rotate_translate", "normalize", "distort", "pixel"]
    pixel = trace["steps"][-1]["values"]["pixel"]
    expected, _ = cv2.projectPoints(
        np.asarray([point], np.float64), output.data["rvecs"][3], output.data["tvecs"][3],
        output.data["camera_matrix"], output.data["distortion_coefficients"],
    )
    assert pixel == pytest.approx(expected.ravel().tolist(), abs=1e-6)


@pytest.mark.parametrize(
    "model_value",
    ["radial_2", "radial_3", "standard_5", "rational_8", "fisheye"],
)
def test_mono_application_process_matches_opencv_for_every_distortion_model(model_value: str) -> None:
    """五种畸变模型：application_process 最后一步的像素与 OpenCV 投影一致（< 1e-6 px）。"""
    model = DistortionModel(model_value)
    sample_set = generate_mono_sample_set(BOARD, seed=7, view_count=12)
    objects, images = [], []
    for view in sample_set.views:
        detection = detect_board(view.image, BOARD)
        assert detection.ok, detection.message
        objects.append(detection.detection.object_points)
        images.append(detection.detection.image_points)
    output = calibrate_mono(objects, images, sample_set.frame_size, model)
    point = [40.0, 60.0, 0.0]
    trace = explain_mono.application_process(output.data, view_index=3, point=point)
    assert [item["id"] for item in trace["steps"]] == ["input", "rotate_translate", "normalize", "distort", "pixel"]
    pixel = np.asarray(trace["steps"][-1]["values"]["pixel"], np.float64)
    rvec = np.asarray(output.data["rvecs"][3], np.float64).reshape(3, 1)
    tvec = np.asarray(output.data["tvecs"][3], np.float64).reshape(3, 1)
    if model == DistortionModel.FISHEYE:
        expected, _ = cv2.fisheye.projectPoints(
            np.asarray([point], np.float64).reshape(-1, 1, 3), rvec, tvec,
            output.data["camera_matrix"],
            np.asarray(output.data["distortion_coefficients"], np.float64).reshape(-1, 1, 1),
        )
    else:
        expected, _ = cv2.projectPoints(
            np.asarray([point], np.float64), rvec, tvec,
            output.data["camera_matrix"], output.data["distortion_coefficients"],
        )
    assert pixel == pytest.approx(expected.ravel(), abs=1e-6)


def test_nine_point_processes_match_homography_solution() -> None:
    sample_set = generate_mono_sample_set(BOARD, seed=21, view_count=1)
    detection = detect_board(sample_set.views[0].image, BOARD)
    points = grid_points(detection.detection, BOARD)
    lattice = default_lattice(points)
    image_points = np.array([p.xy for p in lattice], np.float64)
    platform_points = np.array([[p.col * 20.0 + 120.0, p.row * 20.0 + 50.0] for p in lattice])
    output = calibrate_nine_point(image_points, platform_points)

    process = explain_nine_point.calibration_process(image_points, platform_points)
    assert [step["id"] for step in process["steps"]] == ["input", "linear_system", "homography", "residuals"]
    h = np.asarray(process["steps"][2]["matrices"][0]["values"])
    # 代数最小二乘与 OpenCV 的几何误差最小化在噪声下系数略有差异，比较的是“映射”而非系数。
    reference = np.asarray(output.data["homography"], np.float64)
    probes = np.array([[[640.0, 480.0]], [[500.0, 400.0]], [[800.0, 560.0]]], np.float64)
    assert cv2.perspectiveTransform(probes, h) == pytest.approx(cv2.perspectiveTransform(probes, reference), abs=0.01)
    # 原始图像点带镜头畸变，单应（针孔模型）拟合残差为亚毫米级；
    # 去畸变后再拟合，残差应降到 0.01 mm 以下——这正是九点标定可选内参的原因。
    assert max(process["steps"][3]["values"]["residuals"]) < 1.0
    truth = sample_set.truth
    undistorted_image = cv2.undistortPoints(
        image_points.reshape(-1, 1, 2), truth.camera_matrix, truth.distortion, P=truth.camera_matrix
    ).reshape(-1, 2)
    clean = explain_nine_point.calibration_process(undistorted_image, platform_points)
    assert max(clean["steps"][3]["values"]["residuals"]) < 0.01

    trace = explain_nine_point.application_process(
        {"homography": output.data["homography"], "undistorted": False}, pixel=[640.0, 480.0]
    )
    mapped = cv2.perspectiveTransform(np.asarray([[[640.0, 480.0]]], np.float64), np.asarray(output.data["homography"]))
    assert trace["steps"][-1]["values"]["platform"] == pytest.approx(mapped.ravel().tolist(), abs=1e-9)


def _stereo_calibrated():
    sample_set = generate_stereo_sample_set(BOARD, seed=5, pair_count=8, baseline_mm=60.0)
    objects, lefts, rights = [], [], []
    for pair in sample_set.pairs:
        left = detect_board(pair.left.image, BOARD)
        right = detect_board(pair.right.image, BOARD)
        objects.append(left.detection.object_points)
        lefts.append(left.detection.image_points)
        rights.append(right.detection.image_points)
    output = calibrate_stereo(objects, lefts, rights, sample_set.frame_size, DistortionModel.STANDARD_5)
    return lefts, rights, output


def test_stereo_calibration_process_recomputes_essential_and_fundamental() -> None:
    """双目标定计算过程：由 R、T 重新算出 E、F，必须与求解器结果一致；每对图的极线距离反映质量。"""
    lefts, rights, output = _stereo_calibrated()
    process = explain_stereo.calibration_process(lefts, rights, output.data)
    assert [step["id"] for step in process["steps"]] == [
        "input", "intrinsics", "extrinsics", "essential_fundamental", "epipolar_errors", "rectification"
    ]
    e = np.asarray(process["steps"][3]["matrices"][0]["values"])
    f = np.asarray(process["steps"][3]["matrices"][1]["values"])
    # 展示用 6 位有效数字，比较用相对容差。
    assert e.ravel() == pytest.approx(np.asarray(output.data["essential_matrix"]).ravel().tolist(), rel=1e-5)
    reference_f = np.asarray(output.data["fundamental_matrix"], np.float64)
    reference_f = reference_f / reference_f[2, 2]  # OpenCV 的 F 已按 F[2,2]=1 归一化
    assert f.ravel() == pytest.approx(reference_f.ravel().tolist(), rel=1e-5)
    errors = process["steps"][4]["values"]["epipolar_distance_px"]
    assert len(errors) == 8 and max(errors) < 0.1


def test_stereo_application_process_matches_triangulation() -> None:
    """应用计算过程：左图像素 + 视差 → Q 矩阵 → 三维点，必须与三角化一致。"""
    _lefts, _rights, output = _stereo_calibrated()
    trace = explain_stereo.application_process(output.data, pixel=[640.0, 480.0], disparity=120.0)
    assert [step["id"] for step in trace["steps"]] == ["input", "rectify", "epipolar", "disparity", "q_matrix"]
    point = np.asarray(trace["steps"][-1]["values"]["point_mm"])
    p1 = np.asarray(output.data["projection_left"])
    p2 = np.asarray(output.data["projection_right"])
    homogeneous = cv2.triangulatePoints(p1, p2, np.array([[640.0], [480.0]]), np.array([[520.0], [480.0]]))
    expected = (homogeneous[:3] / homogeneous[3]).ravel()
    assert point == pytest.approx(expected, abs=1e-4)
    assert point[2] == pytest.approx(-p1[0, 0] * output.data["translation"][0][0] / 120.0, rel=1e-6)


@pytest.mark.parametrize("eye", [HandEyeType.EYE_IN_HAND, HandEyeType.EYE_TO_HAND], ids=["in-hand", "to-hand"])
def test_hand_eye_calibration_process_reports_motion_residuals(eye: HandEyeType) -> None:
    """手眼计算过程：相邻位姿的 A、B 运动与 AX=XB 残差；示例数据的残差应接近 0。"""
    sample_set = generate_hand_eye_sample_set(eye, BOARD, seed=9, pose_count=8)
    truth = sample_set.truth
    rotations, translations = parse_pose_text(sample_set.pose_text, PoseInputConfig())
    objects, images = [], []
    for view in sample_set.views:
        detection = detect_board(view.image, BOARD).detection
        objects.append(detection.object_points)
        images.append(detection.image_points)
    rvecs, tvecs = solve_target_poses(objects, images, truth.camera_matrix, truth.distortion)
    output = calibrate_hand_eye(eye, "CALIB_HAND_EYE_TSAI", rotations, translations, rvecs, tvecs)
    process = explain_hand_eye.calibration_process(rotations, translations, rvecs, tvecs, output.data)
    assert [step["id"] for step in process["steps"]] == ["input", "motions", "solution", "residuals"]
    residuals = process["steps"][3]["values"]
    assert len(residuals["translation_error_mm"]) == 7
    assert max(residuals["translation_error_mm"]) < 0.5
    assert max(residuals["rotation_error_deg"]) < 0.2

    trace = explain_hand_eye.application_process(output.data, sample_set.pose_text.splitlines()[0], [1, 2, 3], eye)
    assert trace["steps"][-1]["id"] == "board_in_base"
