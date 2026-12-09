import numpy as np
import pytest
import cv2

from calibrate_tool.calibration import (
    CalibrationError,
    calibrate_mono,
    calibrate_nine_point,
    calibrate_stereo,
)
from calibrate_tool.boards import detect_board
from calibrate_tool.models import BoardConfig, BoardKind, DistortionModel
from calibrate_tool.sample_data import generate_stereo_sample_set


def test_nine_point_homography() -> None:
    points = np.mgrid[0:3, 0:3].T.reshape(-1, 2).astype(float)
    image = points + 17.0
    platform = points * 2.0 + np.asarray([100.0, 50.0])
    output = calibrate_nine_point(image, platform)
    assert output.rms < 1e-6
    projected = cv2.perspectiveTransform(platform.reshape(-1, 1, 2), output.data["inverse_homography"]).reshape(-1, 2)
    assert np.allclose(projected, image, atol=1e-6)


def test_nine_point_requires_exactly_nine_points() -> None:
    points = np.mgrid[0:3, 0:3].T.reshape(-1, 2).astype(float)
    image = points + 17.0
    platform = points * 2.0 + np.asarray([100.0, 50.0])
    with pytest.raises(CalibrationError, match="9"):
        calibrate_nine_point(image[:8], platform[:8])


def test_nine_point_reports_per_point_residuals() -> None:
    points = np.mgrid[0:3, 0:3].T.reshape(-1, 2).astype(float)
    image = points + 17.0
    platform = points * 2.0 + np.asarray([100.0, 50.0])
    output = calibrate_nine_point(image, platform)
    residuals = np.asarray(output.data["residuals"])
    assert residuals.shape == (9,)
    assert output.rms == pytest.approx(float(np.sqrt(np.mean(residuals**2))))


def _synthetic_chessboard_views():
    """生成 6 个已知位姿的合成棋盘视图，供多个标定测试复用。"""
    config = BoardConfig(kind=BoardKind.CHESSBOARD, rows=5, cols=8, square_size_mm=20.0)
    square_px = 100
    base = np.full((600, 900), 255, np.uint8)
    for row in range(6):
        for col in range(9):
            if (row + col) % 2 == 0:
                base[row*square_px:(row+1)*square_px, col*square_px:(col+1)*square_px] = 0
    camera = np.asarray([[800.0, 0, 400], [0, 800, 300], [0, 0, 1]])
    object_points = []
    image_points = []
    size = (1000, 800)
    for index, (angle, tx, ty) in enumerate(
        [(-6, -40, -30), (-3, -10, 10), (0, 20, 40), (3, 45, 10), (6, 0, -50), (-4, 30, -10)]
    ):
        rotation = cv2.Rodrigues(np.asarray([0.0, np.deg2rad(angle), np.deg2rad(angle/2)]))[0]
        translation = np.asarray([[tx], [ty], [1000.0]])
        # 平面 z=0：H = K [r1 r2 t]，把毫米坐标映射到图像。
        h = camera @ np.column_stack((rotation[:, 0], rotation[:, 1], translation.ravel()))
        pixels_per_mm = square_px / config.square_size_mm
        scale = np.asarray([[pixels_per_mm, 0, 0], [0, pixels_per_mm, 0], [0, 0, 1]], np.float64)
        warp = h @ np.linalg.inv(scale)
        frame = cv2.warpPerspective(
            base, warp, size, flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_CONSTANT, borderValue=255,
        )
        result = cv2.findChessboardCornersSB(frame, (config.cols, config.rows), flags=cv2.CALIB_CB_ACCURACY)
        assert result[0], f"合成棋盘 {index} 检测失败"
        points = result[1].reshape(-1, 2)
        xs = np.mgrid[0:config.cols, 0:config.rows].T.reshape(-1, 2) * config.square_size_mm
        object_points.append(np.column_stack([xs, np.zeros(len(xs))]).astype(np.float32))
        image_points.append(points)
    return object_points, image_points, size


def test_mono_synthetic_chessboard() -> None:
    object_points, image_points, size = _synthetic_chessboard_views()
    output = calibrate_mono(object_points, image_points, size, DistortionModel.STANDARD_5)
    assert output.rms < 0.3
    assert output.data["camera_matrix"].shape == (3, 3)
    assert np.isfinite(output.data["distortion_coefficients"]).all()


@pytest.mark.parametrize(
    "model, expected_name, coefficient_count",
    [
        (DistortionModel.STANDARD_5, "standard_5", 5),
        (DistortionModel.RADIAL_2, "radial_2", 5),
        (DistortionModel.RADIAL_3, "radial_3", 5),
        (DistortionModel.RATIONAL_8, "rational_8", 8),
        (DistortionModel.FISHEYE, "fisheye", 4),
    ],
)
def test_mono_records_selected_distortion_model(model, expected_name, coefficient_count) -> None:
    object_points, image_points, size = _synthetic_chessboard_views()
    output = calibrate_mono(object_points, image_points, size, model)
    assert output.data["distortion_model"] == expected_name
    assert output.data["distortion_coefficients"].shape == (coefficient_count,)
    assert output.per_view_errors is not None
    assert output.per_view_errors.shape == (len(object_points),)


@pytest.mark.parametrize("model", [DistortionModel.RADIAL_2, DistortionModel.RADIAL_3])
def test_mono_radial_models_output_five_coefficients_with_fixed_terms_zero(model) -> None:
    """MATLAB 式受约束径向模型：内部只优化允许项，对外保持 OpenCV 5 参数布局。"""
    object_points, image_points, size = _synthetic_chessboard_views()
    output = calibrate_mono(object_points, image_points, size, model)
    distortion = output.data["distortion_coefficients"]
    assert output.rms < 0.3
    assert distortion.shape == (5,)
    assert np.isfinite(distortion).all()
    assert distortion[2] == 0.0
    assert distortion[3] == 0.0
    if model == DistortionModel.RADIAL_2:
        assert distortion[4] == 0.0


def test_stereo_radial_model_output_five_coefficients_with_fixed_terms_zero() -> None:
    """双目受约束径向模型同样输出 OpenCV 兼容 5 参数。"""
    board = BoardConfig(kind=BoardKind.CHESSBOARD, rows=6, cols=9, square_size_mm=20.0)
    sample_set = generate_stereo_sample_set(
        board,
        seed=5,
        pair_count=6,
        baseline_mm=60.0,
    )
    objects, lefts, rights = [], [], []
    for pair in sample_set.pairs:
        left = detect_board(pair.left.image, board)
        right = detect_board(pair.right.image, board)
        assert left.ok and right.ok
        objects.append(left.detection.object_points)
        lefts.append(left.detection.image_points)
        rights.append(right.detection.image_points)
    output = calibrate_stereo(objects, lefts, rights, sample_set.frame_size, DistortionModel.RADIAL_2)
    assert output.data["left_distortion"].shape == (5,)
    assert output.data["right_distortion"].shape == (5,)
    for distortion in (output.data["left_distortion"], output.data["right_distortion"]):
        assert distortion[2] == 0.0
        assert distortion[3] == 0.0
        assert distortion[4] == 0.0


def test_fisheye_stereo_calibrates_and_returns_essential_matrix() -> None:
    object_points = []
    left_points = []
    right_points = []
    camera_matrix = np.asarray([[300.0, 0, 160], [0, 300, 120], [0, 0, 1]])
    distortion = np.zeros((4, 1), np.float64)
    stereo_rotation = cv2.Rodrigues(np.asarray([0.0, 0.02, 0.0]))[0]
    stereo_translation = np.asarray([[-30.0], [0.0], [0.0]])
    for index in range(5):
        rvec = np.asarray([0.05 * index, 0.03 * index, 0.02 * index])
        tvec = np.asarray([[0.0], [0.0], [400.0 + 10.0 * index]])
        points = np.zeros((20, 1, 3), np.float64)
        points[:, 0, 0] = np.arange(20) % 5 * 20.0
        points[:, 0, 1] = np.arange(20) // 5 * 20.0
        left, _ = cv2.fisheye.projectPoints(points, rvec, tvec, camera_matrix, distortion)
        right_rvec = cv2.Rodrigues(stereo_rotation @ cv2.Rodrigues(rvec)[0])[0]
        right_tvec = stereo_rotation @ tvec + stereo_translation
        right, _ = cv2.fisheye.projectPoints(points, right_rvec, right_tvec, camera_matrix, distortion)
        object_points.append(points)
        left_points.append(left.reshape(-1, 2))
        right_points.append(right.reshape(-1, 2))
    output = calibrate_stereo(
        object_points,
        left_points,
        right_points,
        (320, 240),
        DistortionModel.FISHEYE,
    )
    assert output.data["essential_matrix"].shape == (3, 3)
    assert output.data["fundamental_matrix"].shape == (3, 3)
