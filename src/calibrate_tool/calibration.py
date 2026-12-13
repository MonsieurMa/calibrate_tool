from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import cv2
import numpy as np

from .models import DistortionModel, HandEyeType


class CalibrationError(RuntimeError):
    pass


def _per_view_errors(
    object_points: list[np.ndarray],
    image_points: list[np.ndarray],
    rvecs: Iterable[np.ndarray],
    tvecs: Iterable[np.ndarray],
    camera_matrix: np.ndarray,
    distortion: np.ndarray,
) -> np.ndarray:
    errors = []
    for obj, img, rvec, tvec in zip(object_points, image_points, rvecs, tvecs, strict=True):
        projected, _ = cv2.projectPoints(obj, rvec, tvec, camera_matrix, distortion)
        errors.append(float(np.linalg.norm(projected.reshape(-1, 2) - img.reshape(-1, 2), axis=1).mean()))
    return np.asarray(errors)


@dataclass(slots=True)
class CalibrationOutput:
    calibration_type: str
    rms: float
    data: dict
    per_view_errors: np.ndarray | None = None
    yaml_path: Path | None = None
    json_path: Path | None = None


def calibrate_mono(
    object_points: list[np.ndarray],
    image_points: list[np.ndarray],
    frame_size: tuple[int, int],
    model: DistortionModel,
) -> CalibrationOutput:
    if len(object_points) < 3:
        raise CalibrationError("张氏标定至少需要 3 张有效样本，推荐 12–20 张")
    if model == DistortionModel.FISHEYE:
        obj = [p.reshape(-1, 1, 3).astype(np.float64) for p in object_points]
        img = [p.reshape(-1, 1, 2).astype(np.float64) for p in image_points]
        flags = cv2.fisheye.CALIB_RECOMPUTE_EXTRINSIC + cv2.fisheye.CALIB_FIX_SKEW
        criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 100, 1e-6)
        rms, camera_matrix, distortion, rvecs, tvecs = cv2.fisheye.calibrate(
            obj, img, frame_size, None, None, None, None, flags=flags, criteria=criteria
        )
        errors = []
        for obj_i, img_i, rvec, tvec in zip(obj, img, rvecs, tvecs, strict=True):
            projected, _ = cv2.fisheye.projectPoints(obj_i, rvec, tvec, camera_matrix, distortion)
            errors.append(float(np.linalg.norm(projected.reshape(-1, 2) - img_i.reshape(-1, 2), axis=1).mean()))
        new_camera_matrix = cv2.fisheye.estimateNewCameraMatrixForUndistortRectify(
            camera_matrix, distortion, frame_size, np.eye(3), balance=0.0
        )
        map1, map2 = cv2.fisheye.initUndistortRectifyMap(
            camera_matrix, distortion, np.eye(3), new_camera_matrix, frame_size, cv2.CV_32FC1
        )
        result = {
            "distortion_model": model.value,
            "camera_matrix": np.asarray(camera_matrix),
            "distortion_coefficients": np.asarray(distortion).ravel(),
            "new_camera_matrix": np.asarray(new_camera_matrix),
            "rectify_maps": {"map1": np.asarray(map1), "map2": np.asarray(map2)},
            "rvecs": np.asarray(rvecs),
            "tvecs": np.asarray(tvecs),
        }
        return CalibrationOutput("mono", float(rms), result, np.asarray(errors))

    flags = _standard_flags(model)
    rms, camera_matrix, distortion, rvecs, tvecs = cv2.calibrateCamera(
        object_points,
        image_points,
        frame_size,
        None,
        None,
        flags=flags,
    )
    errors = _per_view_errors(object_points, image_points, rvecs, tvecs, camera_matrix, distortion)
    new_camera_matrix, _roi = cv2.getOptimalNewCameraMatrix(
        camera_matrix, distortion, frame_size, alpha=0.0
    )
    map1, map2 = cv2.initUndistortRectifyMap(
        camera_matrix, distortion, np.eye(3), new_camera_matrix, frame_size, cv2.CV_32FC1
    )
    result = {
        "distortion_model": model.value,
        "camera_matrix": np.asarray(camera_matrix),
        "distortion_coefficients": _distortion_coefficients(distortion, model),
        "new_camera_matrix": np.asarray(new_camera_matrix),
        "rectify_maps": {"map1": np.asarray(map1), "map2": np.asarray(map2)},
        "rvecs": np.asarray(rvecs),
        "tvecs": np.asarray(tvecs),
    }
    return CalibrationOutput("mono", float(rms), result, errors)


def _distortion_coefficients(distortion: np.ndarray, model: DistortionModel) -> np.ndarray:
    """按畸变模型整理 OpenCV 返回的畸变向量。

    OpenCV 5 的 ``calibrateCamera`` 对有理模型返回 14 个元素
    （k1..k6, p1, p2, s1..s4, tau_x, tau_y），其中薄棱镜/倾斜项恒为 0。
    标准/受约束径向模型保持 5 值布局；受约束径向模型把未优化项明确置零。
    有理模型保留 8 项，避免下游误读 OpenCV 内部的 14 值布局。
    """
    values = np.asarray(distortion).ravel()
    if model == DistortionModel.RADIAL_2:
        result = np.zeros(5, np.float64)
        result[:2] = values[:2]
        return result
    if model == DistortionModel.RADIAL_3:
        result = np.zeros(5, np.float64)
        result[:3] = values[:3]
        return result
    if model == DistortionModel.RATIONAL_8:
        return values[:8]
    if model == DistortionModel.STANDARD_5:
        return values[:5]
    return values


def _standard_flags(model: DistortionModel) -> int:
    """标准针孔畸变族的 OpenCV 约束；不含内参初值/固定模式。"""
    if model == DistortionModel.RADIAL_2:
        return int(cv2.CALIB_ZERO_TANGENT_DIST | cv2.CALIB_FIX_K3)
    if model == DistortionModel.RADIAL_3:
        return int(cv2.CALIB_ZERO_TANGENT_DIST)
    if model == DistortionModel.RATIONAL_8:
        return int(cv2.CALIB_RATIONAL_MODEL)
    return 0


def calibrate_nine_point(
    image_points: np.ndarray,
    platform_points: np.ndarray,
    intrinsics: tuple[np.ndarray, np.ndarray] | tuple[np.ndarray, np.ndarray, str] | None = None,
) -> CalibrationOutput:
    """求解图像坐标 → 平台坐标的单应。

    给定 ``intrinsics=(camera_matrix, distortion)`` 或 ``(camera_matrix, distortion, 畸变模型)``
    时先把图像点去畸变再解 H（单应对无畸变针孔模型严格成立）；鱼眼模型用
    ``cv2.fisheye.undistortPoints``，其余按标准模型 ``cv2.undistortPoints``。
    结果记录 ``undistorted=True`` 与所用内参，下游使用链变为“去畸变 → H”。
    """
    image_points = np.asarray(image_points, np.float64).reshape(-1, 2)
    platform_points = np.asarray(platform_points, np.float64).reshape(-1, 2)
    if len(image_points) != 9 or len(platform_points) != 9:
        raise CalibrationError(
            f"九点标定需要正好 9 组图像点/平台点，当前图像点 {len(image_points)} 个、"
            f"平台点 {len(platform_points)} 个；请补全表格中的 9 行"
        )
    fit_points = image_points
    extra: dict = {}
    if intrinsics is not None:
        camera_matrix = np.asarray(intrinsics[0], np.float64)
        distortion = np.asarray(intrinsics[1], np.float64).ravel()
        model = intrinsics[2] if len(intrinsics) > 2 else DistortionModel.STANDARD_5.value
        if model == DistortionModel.FISHEYE.value:
            fit_points = cv2.fisheye.undistortPoints(
                image_points.reshape(-1, 1, 2), camera_matrix, distortion.reshape(-1, 1, 1), P=camera_matrix,
                criteria=(cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 100, 1e-12),
            ).reshape(-1, 2)
        else:
            fit_points = cv2.undistortPoints(
                image_points.reshape(-1, 1, 2), camera_matrix, distortion, P=camera_matrix
            ).reshape(-1, 2)
        extra = {
            "undistorted": True,
            "camera_matrix": camera_matrix,
            "distortion_coefficients": distortion,
        }
    h, _mask = cv2.findHomography(fit_points, platform_points, method=0)
    if h is None or not np.isfinite(h).all():
        raise CalibrationError("单应矩阵求解失败；请检查点序和坐标")
    h_inv = np.linalg.inv(h)
    projected = cv2.perspectiveTransform(fit_points.reshape(-1, 1, 2), h).reshape(-1, 2)
    errors = np.linalg.norm(projected - platform_points, axis=1)
    result = {
        "mapping": "undistorted_image_to_platform" if intrinsics is not None else "image_to_platform",
        "homography": np.asarray(h),
        "inverse_homography": np.asarray(h_inv),
        "unit": "mm",
        "image_points": image_points,
        "fit_image_points": fit_points,
        "platform_points": platform_points,
        "residuals": np.asarray(errors),
        **extra,
    }
    return CalibrationOutput("nine_point", float(np.sqrt(np.mean(errors**2))), result, errors)


def _standard_single_camera(
    object_points: list[np.ndarray],
    image_points: list[np.ndarray],
    frame_size: tuple[int, int],
    model: DistortionModel,
) -> tuple[np.ndarray, np.ndarray]:
    flags = _standard_flags(model)
    _, k, d, _, _ = cv2.calibrateCamera(object_points, image_points, frame_size, None, None, flags=flags)
    return np.asarray(k), _distortion_coefficients(d, model)


def _fisheye_single_camera(
    object_points: list[np.ndarray], image_points: list[np.ndarray], frame_size: tuple[int, int]
):
    obj = [p.reshape(-1, 1, 3).astype(np.float64) for p in object_points]
    img = [p.reshape(-1, 1, 2).astype(np.float64) for p in image_points]
    flags = cv2.fisheye.CALIB_RECOMPUTE_EXTRINSIC + cv2.fisheye.CALIB_FIX_SKEW
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 100, 1e-6)
    _, k, d, _, _ = cv2.fisheye.calibrate(
        obj, img, frame_size, None, None, None, None, flags=flags, criteria=criteria
    )
    return np.asarray(k), np.asarray(d).reshape(-1, 1, 1).astype(np.float64)


def calibrate_stereo(
    object_points: list[np.ndarray],
    left_points: list[np.ndarray],
    right_points: list[np.ndarray],
    frame_size: tuple[int, int],
    model: DistortionModel,
    *,
    left_intrinsics: tuple[np.ndarray, np.ndarray] | None = None,
    right_intrinsics: tuple[np.ndarray, np.ndarray] | None = None,
    intrinsics_mode: str = "fix",
) -> CalibrationOutput:
    """双目标定。可选引用左右内参：``fix`` 固定只解外参，``guess`` 作为初值继续优化。

    引用的 K/d 是畸变模型参数，输入角点仍然是原始带畸变角点，不做去畸变。
    """
    if len(object_points) < 3:
        raise CalibrationError("双目标定至少需要 3 对样本；推荐 12–20 对")
    if intrinsics_mode not in ("fix", "guess"):
        raise CalibrationError(f"未知的内参模式：{intrinsics_mode}；可选 fix / guess")
    referenced = left_intrinsics is not None and right_intrinsics is not None
    use_guess = referenced and intrinsics_mode == "guess"
    if model == DistortionModel.FISHEYE:
        if referenced:
            left_k, left_d = _referenced_intrinsics(left_intrinsics, fisheye=True)
            right_k, right_d = _referenced_intrinsics(right_intrinsics, fisheye=True)
        else:
            left_k, left_d = _fisheye_single_camera(object_points, left_points, frame_size)
            right_k, right_d = _fisheye_single_camera(object_points, right_points, frame_size)
        obj = [p.reshape(-1, 1, 3).astype(np.float64) for p in object_points]
        li = [p.reshape(-1, 1, 2).astype(np.float64) for p in left_points]
        ri = [p.reshape(-1, 1, 2).astype(np.float64) for p in right_points]
        guess_flag = getattr(cv2.fisheye, "CALIB_USE_INTRINSIC_GUESS", None)
        flags = guess_flag if (use_guess and guess_flag is not None) else cv2.fisheye.CALIB_FIX_INTRINSIC
        criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 100, 1e-6)
        rms, k1, d1, k2, d2, r, t, rvecs, tvecs = cv2.fisheye.stereoCalibrate(
            obj, li, ri, left_k, left_d, right_k, right_d, frame_size, None, None,
            flags=flags, criteria=criteria,
        )
        t_flat = np.asarray(t).reshape(3, 1)
        e = np.asarray(
            [
                [0.0, -t_flat[2, 0], t_flat[1, 0]],
                [t_flat[2, 0], 0.0, -t_flat[0, 0]],
                [-t_flat[1, 0], t_flat[0, 0], 0.0],
            ]
        ) @ np.asarray(r)
        f = np.linalg.inv(np.asarray(k2)).T @ e @ np.linalg.inv(np.asarray(k1))
        r1, r2, p1, p2, q = cv2.fisheye.stereoRectify(
            k1, d1, k2, d2, frame_size, r, t, flags=cv2.fisheye.CALIB_ZERO_DISPARITY
        )
        m1_l, m2_l = cv2.fisheye.initUndistortRectifyMap(k1, d1, r1, p1, frame_size, cv2.CV_32FC1)
        m1_r, m2_r = cv2.fisheye.initUndistortRectifyMap(k2, d2, r2, p2, frame_size, cv2.CV_32FC1)
    else:
        if referenced:
            left_k, left_d = _referenced_intrinsics(left_intrinsics, model=model)
            right_k, right_d = _referenced_intrinsics(right_intrinsics, model=model)
        else:
            left_k, left_d = _standard_single_camera(object_points, left_points, frame_size, model)
            right_k, right_d = _standard_single_camera(object_points, right_points, frame_size, model)
        flags = (cv2.CALIB_USE_INTRINSIC_GUESS if use_guess else cv2.CALIB_FIX_INTRINSIC) | _standard_flags(model)
        criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 100, 1e-6)
        rms, k1, d1, k2, d2, r, t, e, f, rvecs, tvecs, _per_view = cv2.stereoCalibrateExtended(
            object_points, left_points, right_points,
            left_k, left_d, right_k, right_d, frame_size,
            None, None, None, None, None,  # R, T, rvecs, tvecs, perViewErrors 都是输出参数
            criteria=criteria, flags=flags,
        )
        d1 = _distortion_coefficients(d1, model).reshape(-1, 1)
        d2 = _distortion_coefficients(d2, model).reshape(-1, 1)
        r1, r2, p1, p2, q, _roi1, _roi2 = cv2.stereoRectify(
            k1, d1, k2, d2, frame_size, r, t, alpha=0.0, newImageSize=frame_size
        )
        m1_l, m2_l = cv2.initUndistortRectifyMap(k1, d1, r1, p1, frame_size, cv2.CV_32FC1)
        m1_r, m2_r = cv2.initUndistortRectifyMap(k2, d2, r2, p2, frame_size, cv2.CV_32FC1)
        e = np.asarray(e)
        f = np.asarray(f)
    rotation = np.asarray(r)
    translation = np.asarray(t).reshape(3, 1)
    per_view_errors = _stereo_per_view_errors(
        object_points, left_points, right_points, rvecs, tvecs, rotation, translation,
        np.asarray(k1), np.asarray(d1).ravel(), np.asarray(k2), np.asarray(d2).ravel(), model,
    )
    result = {
        "left_camera_matrix": np.asarray(k1),
        "left_distortion": np.asarray(d1).ravel(),
        "right_camera_matrix": np.asarray(k2),
        "right_distortion": np.asarray(d2).ravel(),
        "rotation": rotation,
        "translation": translation,
        "essential_matrix": e,
        "fundamental_matrix": f,
        "rvecs": np.asarray(rvecs).reshape(-1, 3, 1) if len(rvecs) else np.zeros((0, 3, 1)),
        "tvecs": np.asarray(tvecs).reshape(-1, 3, 1) if len(tvecs) else np.zeros((0, 3, 1)),
        "per_view_errors": per_view_errors,
        "rectification_left": np.asarray(r1),
        "rectification_right": np.asarray(r2),
        "projection_left": np.asarray(p1),
        "projection_right": np.asarray(p2),
        "q_matrix": np.asarray(q),
        "left_rectify_maps": {"map1": np.asarray(m1_l), "map2": np.asarray(m2_l)},
        "right_rectify_maps": {"map1": np.asarray(m1_r), "map2": np.asarray(m2_r)},
    }
    return CalibrationOutput("stereo", float(rms), result, per_view_errors)


def _stereo_per_view_errors(
    object_points: list[np.ndarray],
    left_points: list[np.ndarray],
    right_points: list[np.ndarray],
    rvecs,
    tvecs,
    rotation: np.ndarray,
    translation: np.ndarray,
    left_k: np.ndarray,
    left_d: np.ndarray,
    right_k: np.ndarray,
    right_d: np.ndarray,
    model: DistortionModel,
) -> np.ndarray:
    """每对图的平均重投影误差（左右各投一次取均值，像素）。"""
    errors = []
    for obj, left, right, rvec, tvec in zip(object_points, left_points, right_points, rvecs, tvecs, strict=True):
        obj64 = np.asarray(obj, np.float64).reshape(-1, 3)
        rvec64 = np.asarray(rvec, np.float64).reshape(3, 1)
        tvec64 = np.asarray(tvec, np.float64).reshape(3, 1)
        if model == DistortionModel.FISHEYE:
            left_projected = cv2.fisheye.projectPoints(obj64.reshape(-1, 1, 3), rvec64, tvec64, left_k, left_d.reshape(-1, 1, 1))[0]
            r_right = rotation @ cv2.Rodrigues(rvec64)[0]
            t_right = rotation @ tvec64 + translation
            rvec_right = cv2.Rodrigues(r_right)[0]
            right_projected = cv2.fisheye.projectPoints(obj64.reshape(-1, 1, 3), rvec_right, t_right, right_k, right_d.reshape(-1, 1, 1))[0]
        else:
            left_projected = cv2.projectPoints(obj64, rvec64, tvec64, left_k, left_d)[0]
            r_right = rotation @ cv2.Rodrigues(rvec64)[0]
            t_right = rotation @ tvec64 + translation
            rvec_right = cv2.Rodrigues(r_right)[0]
            right_projected = cv2.projectPoints(obj64, rvec_right, t_right, right_k, right_d)[0]
        left_error = float(np.linalg.norm(left_projected.reshape(-1, 2) - np.asarray(left, np.float64).reshape(-1, 2), axis=1).mean())
        right_error = float(np.linalg.norm(right_projected.reshape(-1, 2) - np.asarray(right, np.float64).reshape(-1, 2), axis=1).mean())
        errors.append((left_error + right_error) / 2.0)
    return np.asarray(errors)


def _referenced_intrinsics(
    reference: tuple[np.ndarray, np.ndarray],
    fisheye: bool = False,
    model: DistortionModel | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """引用结果或手动输入的 (K, d) → OpenCV 期望的形状。"""
    camera_matrix = np.asarray(reference[0], np.float64).reshape(3, 3)
    distortion = np.asarray(reference[1], np.float64).ravel()
    if fisheye:
        return camera_matrix, distortion.reshape(-1, 1, 1)
    if model in (DistortionModel.RADIAL_2, DistortionModel.RADIAL_3):
        normalized = np.zeros(5, np.float64)
        normalized[: 2 if model == DistortionModel.RADIAL_2 else 3] = distortion
        distortion = normalized
    return camera_matrix, distortion.reshape(-1, 1)
