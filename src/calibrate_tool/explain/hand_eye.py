from __future__ import annotations

import cv2
import numpy as np

from ..models import HandEyeType
from . import matrix, step


def _pose(rotation, translation) -> tuple[np.ndarray, np.ndarray]:
    return np.asarray(rotation, np.float64), np.asarray(translation, np.float64).reshape(3, 1)


def _compose(r1, t1, r2, t2):
    return r1 @ r2, r1 @ t2 + t1


def _invert(rotation, translation):
    return rotation.T, -rotation.T @ translation


def _angle(rotation: np.ndarray) -> float:
    return float(np.degrees(np.arccos(np.clip((np.trace(rotation) - 1.0) / 2.0, -1.0, 1.0))))


def _quaternion_xyzw_to_matrix(x: float, y: float, z: float, w: float) -> np.ndarray:
    norm = float(np.sqrt(x * x + y * y + z * z + w * w))
    x, y, z, w = x / norm, y / norm, z / norm, w / norm
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def _homogeneous(rotation, translation) -> np.ndarray:
    return np.block([[rotation, translation], [np.zeros((1, 3)), np.ones((1, 1))]])


def ax_xb_residuals(
    robot_rotations,
    robot_translations,
    target_rvecs,
    target_tvecs,
    hand_eye_type: str | HandEyeType,
    x_rotation,
    x_translation,
) -> dict[str, list]:
    """计算每组相邻运动下 AX=XB 的旋转 / 平移残差，供结果与计算过程复用。"""
    gripper = [_pose(r, t) for r, t in zip(robot_rotations, robot_translations, strict=True)]
    camera = [
        _pose(cv2.Rodrigues(np.asarray(rvec, np.float64))[0], tvec)
        for rvec, tvec in zip(target_rvecs, target_tvecs, strict=True)
    ]
    motions = []
    rotation_errors, translation_errors = [], []
    in_hand = hand_eye_type in (None, HandEyeType.EYE_IN_HAND.value, HandEyeType.EYE_IN_HAND)
    for index in range(len(gripper) - 1):
        if in_hand:
            a = _compose(*_invert(*gripper[index + 1]), *gripper[index])  # G_j⁻¹·G_i
        else:
            a = _compose(*gripper[index + 1], *_invert(*gripper[index]))  # 眼在外：G_j·G_i⁻¹
        b = _compose(*camera[index + 1], *_invert(*camera[index]))  # 相机运动
        motions.append((a, b))
        left = _compose(*a, x_rotation, x_translation)  # A·X
        right = _compose(x_rotation, x_translation, *b)  # X·B
        rotation_errors.append(_angle(left[0].T @ right[0]))
        translation_errors.append(float(np.linalg.norm(left[1] - right[1])))
    return {
        "rotation_error_deg": rotation_errors,
        "translation_error_mm": translation_errors,
        "motions": motions,
    }


def calibration_process(robot_rotations, robot_translations, target_rvecs, target_tvecs, data: dict) -> dict:
    x_rotation, x_translation = _pose(data["rotation"], data["translation"])
    residuals = ax_xb_residuals(
        robot_rotations,
        robot_translations,
        target_rvecs,
        target_tvecs,
        data.get("hand_eye_type"),
        x_rotation,
        x_translation,
    )
    rotation_errors = residuals["rotation_error_deg"]
    translation_errors = residuals["translation_error_mm"]
    motions = residuals["motions"]
    matrices = []
    if motions:
        matrices = [matrix("A_0", _homogeneous(*motions[0][0])), matrix("B_0", _homogeneous(*motions[0][1]))]
    return {
        "module": "hand_eye",
        "title": "手眼标定计算过程",
        "steps": [
            step(
                "input",
                "输入",
                r"\{(R^g_i, \mathbf{t}^g_i),\ (R^c_i, \mathbf{t}^c_i)\}",
                f"{len(robot_rotations)} 组位姿：每组一个法兰位姿（机器人给出）和一个标定板相对相机的位姿（PnP 求得）。",
                values={"poses": len(robot_rotations), "hand_eye_type": data.get("hand_eye_type")},
            ),
            step(
                "motions",
                "相邻位姿的运动 A_i、B_i",
                r"A_i = G_{i+1} G_i^{-1},\quad B_i = C_{i+1} C_i^{-1}",
                "A 是法兰坐标系下的运动（G_j⁻¹·G_i；眼在外时 OpenCV 收到的是 G⁻¹，等价于 G_j·G_i⁻¹），"
                "B 是相机看到的标定板运动；它们之间隔着一个未知的手眼矩阵 X。",
                matrices=matrices,
                values={"pairs": len(motions)},
            ),
            step(
                "solution",
                "手眼矩阵 X",
                r"A_i X = X B_i",
                "X 同时满足所有运动对；TSAI 等方法先用旋转部分解出 R_X，再线性解出 t_X。",
                matrices=[matrix("X", _homogeneous(x_rotation, x_translation))],
            ),
            step(
                "residuals",
                "每对运动的残差",
                r"\|A_i X - X B_i\|",
                "旋转残差（度）与平移残差（mm）衡量 AX=XB 的满足程度；偏大说明对应位姿的角点或机器人读数有问题。",
                values={
                    "rotation_error_deg": [round(value, 4) for value in rotation_errors],
                    "translation_error_mm": [round(value, 4) for value in translation_errors],
                },
            ),
        ],
    }


def application_process(data: dict, pose_line: str, point: list[float], hand_eye_type: HandEyeType) -> dict:
    """应用计算过程：一个新的法兰位姿 + 相机坐标系下的点 → 基座坐标系下的点。"""
    values = [float(item) for item in pose_line.replace(",", " ").split()]
    flange_rotation = _quaternion_xyzw_to_matrix(*values[3:7])
    flange_translation = np.asarray(values[:3], np.float64).reshape(3, 1)
    x_rotation, x_translation = _pose(data["rotation"], data["translation"])
    steps = [
        step(
            "input",
            "输入",
            r"F = (R^g_b,\ \mathbf{t}^g_b),\ \mathbf{p}_c",
            "机器人当前法兰位姿（flange_to_base，四元数 xyzw）与相机坐标系下的一个点（mm）。",
            matrices=[matrix("F", _homogeneous(flange_rotation, flange_translation))],
            values={"point_camera": list(point)},
        )
    ]
    if hand_eye_type == HandEyeType.EYE_IN_HAND:
        camera_rotation, camera_translation = _compose(flange_rotation, flange_translation, x_rotation, x_translation)
        formula, text = r"C_b = F\,X", "眼在手：相机随法兰运动，相机在基座下的位姿 = 法兰位姿 · 手眼矩阵 X。"
    else:
        camera_rotation, camera_translation = x_rotation, x_translation
        formula, text = r"C_b = X", "眼在外：相机固定在基座，X 本身就是相机在基座下的位姿。"
    steps.append(
        step(
            "camera_pose",
            "相机在基座下的位姿",
            formula,
            text,
            matrices=[matrix("C_b", _homogeneous(camera_rotation, camera_translation))],
        )
    )
    point_camera = np.asarray(point, np.float64).reshape(3, 1)
    point_base = camera_rotation @ point_camera + camera_translation
    steps.append(
        step(
            "board_in_base",
            "点变换到基座坐标系",
            r"\mathbf{p}_b = R_{cb}\,\mathbf{p}_c + \mathbf{t}_{cb}",
            "机器人拿到基座坐标即可规划运动。",
            values={"point_base": point_base.ravel().tolist()},
        )
    )
    return {"module": "hand_eye", "title": "手眼标定应用计算过程", "steps": steps}
