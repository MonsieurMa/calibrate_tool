from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import cv2
import numpy as np

from .calibration import CalibrationError, CalibrationOutput
from .models import DistortionModel, HandEyeType


ROTATION_FORMATS = {
    "quat_xyzw": 4,
    "quat_wxyz": 4,
    "rpy_deg_xyz": 3,
    "rpy_rad_xyz": 3,
}


@dataclass(slots=True)
class PoseInputConfig:
    rotation_format: str = "quat_xyzw"
    # 输入位姿的方向：flange_to_base（默认）或 base_to_flange。
    pose_convention: str = "flange_to_base"


POSE_CONVENTIONS = ("flange_to_base", "base_to_flange")


def _rotation_from_row(values: np.ndarray, config: PoseInputConfig) -> np.ndarray:
    if config.rotation_format in {"quat_xyzw", "quat_wxyz"}:
        if config.rotation_format == "quat_xyzw":
            x, y, z, w = values
        else:
            w, x, y, z = values
        quaternion = np.asarray([w, x, y, z], np.float64)
        quaternion /= np.linalg.norm(quaternion)
        w, x, y, z = quaternion
        vector = np.asarray([x, y, z], np.float64)
        skew = np.asarray(
            [[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]], np.float64
        )
        return (w*w - vector @ vector) * np.eye(3) + 2 * np.outer(vector, vector) + 2 * w * skew
    rx, ry, rz = values
    if config.rotation_format == "rpy_deg_xyz":
        rx, ry, rz = np.deg2rad([rx, ry, rz])
    rot_x = cv2.Rodrigues(np.asarray([rx, 0.0, 0.0], np.float64))[0]
    rot_y = cv2.Rodrigues(np.asarray([0.0, ry, 0.0], np.float64))[0]
    rot_z = cv2.Rodrigues(np.asarray([0.0, 0.0, rz], np.float64))[0]
    return rot_z @ rot_y @ rot_x


def parse_pose_text(
    text: str, config: PoseInputConfig
) -> tuple[list[np.ndarray], list[np.ndarray]]:
    """解析每行一个法兰位姿：x y z [rotation]。支持空格/逗号/Tab 分隔。"""
    rotations: list[np.ndarray] = []
    translations: list[np.ndarray] = []
    rotation_count = ROTATION_FORMATS.get(config.rotation_format)
    if rotation_count is None:
        raise CalibrationError(f"不支持的旋转格式：{config.rotation_format}")
    for line_number, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip().replace("#", " ").strip()
        if not line:
            continue
        parts = [item for item in line.replace(",", " ").split() if item]
        if len(parts) != 3 + rotation_count:
            raise CalibrationError(
                f"第 {line_number} 行应有 {3 + rotation_count} 个数值，实际 {len(parts)} 个"
            )
        try:
            values = np.asarray([float(item) for item in parts], np.float64)
        except ValueError as exc:
            raise CalibrationError(f"第 {line_number} 行包含非数值") from exc
        translations.append(values[:3].reshape(3, 1))
        rotations.append(_rotation_from_row(values[3:], config))
    return rotations, translations


def _invert_rt(rotation: np.ndarray, translation: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    r_inv = rotation.T
    t_inv = -r_inv @ np.asarray(translation).reshape(3, 1)
    return r_inv, t_inv


def solve_target_poses(
    object_points: Iterable[np.ndarray],
    image_points: Iterable[np.ndarray],
    camera_matrix: np.ndarray,
    distortion: np.ndarray,
    distortion_model: str = DistortionModel.STANDARD_5.value,
) -> tuple[list[np.ndarray], list[np.ndarray]]:
    """逐张求解标定板位姿。鱼眼内参先用 ``cv2.fisheye.undistortPoints`` 去畸变再 PnP。"""
    rvecs: list[np.ndarray] = []
    tvecs: list[np.ndarray] = []
    fisheye = distortion_model == DistortionModel.FISHEYE.value
    for obj, img in zip(object_points, image_points, strict=True):
        if fisheye:
            points = cv2.fisheye.undistortPoints(
                img.reshape(-1, 1, 2).astype(np.float64),
                camera_matrix,
                np.asarray(distortion, np.float64).reshape(-1, 1, 1),
                P=camera_matrix,
                criteria=(cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 100, 1e-12),
            )
            coefficients = None
        else:
            points = img.reshape(-1, 1, 2).astype(np.float64)
            coefficients = np.asarray(distortion).ravel()
        ok, rvec, tvec = cv2.solvePnP(
            obj.reshape(-1, 1, 3).astype(np.float64),
            points,
            camera_matrix,
            coefficients,
            flags=cv2.SOLVEPNP_ITERATIVE,
        )
        if not ok:
            raise CalibrationError("标定板位姿求解失败；请检查内参和图像点")
        # solvePnP 的默认终止条件可能留下 ~1e-6 mm 级平移残差；LM 精修到机器精度。
        rvec, tvec = cv2.solvePnPRefineLM(
            obj.reshape(-1, 1, 3).astype(np.float64),
            points,
            camera_matrix,
            coefficients,
            rvec,
            tvec,
            (cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 200, 1e-12),
        )
        rvecs.append(rvec)
        tvecs.append(tvec)
    return rvecs, tvecs


def calibrate_hand_eye(
    hand_eye_type: HandEyeType,
    method_name: str,
    robot_rotations: Iterable[np.ndarray],
    robot_translations: Iterable[np.ndarray],
    target_rvecs: Iterable[np.ndarray],
    target_tvecs: Iterable[np.ndarray],
    pose_convention: str = "flange_to_base",
) -> CalibrationOutput:
    """标定手眼矩阵。

    输入位姿方向由 ``pose_convention`` 指定（``flange_to_base`` 或 ``base_to_flange``）。
    eye_in_hand 输出 camera_to_flange，eye_to_hand 输出 camera_to_base。
    """
    robot_r = [np.asarray(item, np.float64) for item in robot_rotations]
    robot_t = [np.asarray(item, np.float64) for item in robot_translations]
    target_r = [np.asarray(item, np.float64) for item in target_rvecs]
    target_t = [np.asarray(item, np.float64) for item in target_tvecs]
    if not (len(robot_r) == len(robot_t) == len(target_r) == len(target_t)):
        raise CalibrationError("机器人位姿数量与标定板图像位姿数量不一致")
    if len(robot_r) < 3:
        raise CalibrationError("手眼标定至少需要 3 个位姿；推荐 8–15 个")
    if pose_convention not in POSE_CONVENTIONS:
        raise CalibrationError(
            f"不支持的位姿方向：{pose_convention}；可选 {' / '.join(POSE_CONVENTIONS)}"
        )

    input_rotation = robot_r
    input_translation = robot_t
    if pose_convention == "base_to_flange":
        # 统一转换为 flange_to_base。
        input_rotation = []
        input_translation = []
        for rotation, translation in zip(robot_r, robot_t, strict=True):
            r_inv, t_inv = _invert_rt(rotation, translation)
            input_rotation.append(r_inv)
            input_translation.append(t_inv)
    if hand_eye_type == HandEyeType.EYE_TO_HAND:
        # OpenCV 要求 base_to_gripper；由 flange_to_base 求逆。
        base_to_gripper_rotation = []
        base_to_gripper_translation = []
        for rotation, translation in zip(input_rotation, input_translation, strict=True):
            r_inv, t_inv = _invert_rt(rotation, translation)
            base_to_gripper_rotation.append(r_inv)
            base_to_gripper_translation.append(t_inv)
        input_rotation = base_to_gripper_rotation
        input_translation = base_to_gripper_translation

    method = getattr(cv2, method_name, cv2.CALIB_HAND_EYE_TSAI)
    output_rotation, output_translation = cv2.calibrateHandEye(
        input_rotation,
        input_translation,
        target_r,
        target_t,
        method=method,
    )
    result = {
        "hand_eye_type": hand_eye_type.value if hasattr(hand_eye_type, "value") else str(hand_eye_type),
        "method": method_name,
        "rotation": np.asarray(output_rotation),
        "translation": np.asarray(output_translation).reshape(3, 1),
        "input_pose_convention": pose_convention,
    }
    inverse_r, inverse_t = _invert_rt(output_rotation, output_translation)
    result["inverse_rotation"] = inverse_r
    result["inverse_translation"] = inverse_t
    return CalibrationOutput("hand_eye", 0.0, result)


