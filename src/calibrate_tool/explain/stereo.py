from __future__ import annotations

import cv2
import numpy as np

from . import matrix, step


def _skew(vector: np.ndarray) -> np.ndarray:
    x, y, z = np.asarray(vector, np.float64).ravel()
    return np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])


def calibration_process(left_points, right_points, data: dict) -> dict:
    left_k = np.asarray(data["left_camera_matrix"], np.float64)
    right_k = np.asarray(data["right_camera_matrix"], np.float64)
    rotation = np.asarray(data["rotation"], np.float64)
    translation = np.asarray(data["translation"], np.float64).ravel()
    essential = _skew(translation) @ rotation
    fundamental = np.linalg.inv(right_k).T @ essential @ np.linalg.inv(left_k)
    if abs(fundamental[2, 2]) > 1e-12:
        fundamental = fundamental / fundamental[2, 2]  # 与 OpenCV 一致：F 差常数尺度不影响极线，按 F[2,2]=1 归一化
    left_distortion = np.asarray(data["left_distortion"], np.float64).ravel()
    right_distortion = np.asarray(data["right_distortion"], np.float64).ravel()
    epipolar = []
    for left, right in zip(left_points, right_points, strict=True):
        left_xy = cv2.undistortPoints(np.asarray(left, np.float64).reshape(-1, 1, 2), left_k, left_distortion, P=left_k).reshape(-1, 2)
        right_xy = cv2.undistortPoints(
            np.asarray(right, np.float64).reshape(-1, 1, 2), right_k, right_distortion, P=right_k
        ).reshape(-1, 2)
        ones = np.ones((len(left_xy), 1))
        lines = (fundamental @ np.column_stack([left_xy, ones]).T).T  # 右图极线 l = F x_l
        distances = np.abs(np.sum(lines * np.column_stack([right_xy, ones]), axis=1)) / np.hypot(lines[:, 0], lines[:, 1])
        epipolar.append(float(distances.mean()))
    return {
        "module": "stereo",
        "title": "双目标定计算过程",
        "steps": [
            step(
                "input",
                "输入",
                r"\{\mathbf{P}^{(k)}_j,\ \mathbf{p}^{L,(k)}_j,\ \mathbf{p}^{R,(k)}_j\}",
                f"{len(left_points)} 对左右图，每对检测同一块标定板；左右角点按同一板坐标配准。",
                values={"pairs": len(left_points)},
            ),
            step(
                "intrinsics",
                "左右相机内参与畸变",
                r"K_L,\ \mathbf{d}_L,\ K_R,\ \mathbf{d}_R",
                "来自引用（固定或初值）或各相机单独标定；双目阶段默认固定内参只解外参。",
                matrices=[
                    matrix("K_L", left_k),
                    matrix("d_L", np.asarray(data["left_distortion"]).reshape(1, -1)),
                    matrix("K_R", right_k),
                    matrix("d_R", np.asarray(data["right_distortion"]).reshape(1, -1)),
                ],
            ),
            step(
                "extrinsics",
                "左右相机相对位姿 R、T",
                r"\mathbf{P}_R = R\,\mathbf{P}_L + \mathbf{T}",
                "R、T 把左相机坐标系下的点变换到右相机坐标系；T 的模长就是基线长度。",
                matrices=[matrix("R", rotation), matrix("T", translation.reshape(3, 1))],
                values={"baseline_mm": float(np.linalg.norm(translation))},
            ),
            step(
                "essential_fundamental",
                "本质矩阵 E 与基础矩阵 F",
                r"E = [\mathbf{T}]_\times R,\qquad F = K_R^{-\top} E\, K_L^{-1}",
                "E 在相机坐标系表达极线几何，F 把它搬到像素坐标：右图极线 l_R = F·x_L。",
                matrices=[matrix("E", essential), matrix("F", fundamental)],
            ),
            step(
                "epipolar_errors",
                "每对图的极线距离",
                r"d = \dfrac{|\mathbf{x}_R^\top F\,\mathbf{x}_L|}{\sqrt{(F\mathbf{x}_L)_1^2 + (F\mathbf{x}_L)_2^2}}",
                "角点先去畸变（极线约束只对针孔坐标成立），再算右图角点到其对应极线的平均距离（像素），越小说明 R、T 与角点越自洽。",
                values={"epipolar_distance_px": [round(value, 4) for value in epipolar]},
            ),
            step(
                "rectification",
                "校正旋转与 Q 矩阵",
                r"X \sim Q\,[u_L,\ v,\ d,\ 1]^\top",
                "R1、R2 把两幅图旋转到同一像平面（行对齐），P1、P2 是校正后投影矩阵，Q 把 (u, v, 视差) 变成三维点。",
                matrices=[
                    matrix("R_1", data["rectification_left"]),
                    matrix("R_2", data["rectification_right"]),
                    matrix("P_1", data["projection_left"]),
                    matrix("P_2", data["projection_right"]),
                    matrix("Q", data["q_matrix"]),
                ],
            ),
        ],
    }


def application_process(data: dict, pixel: list[float], disparity: float) -> dict:
    projection_left = np.asarray(data["projection_left"], np.float64)
    q_matrix = np.asarray(data["q_matrix"], np.float64)
    u, v = float(pixel[0]), float(pixel[1])
    homogeneous = q_matrix @ np.array([u, v, float(disparity), 1.0])
    point = homogeneous[:3] / homogeneous[3]
    baseline = -float(np.asarray(data["translation"], np.float64).ravel()[0])
    return {
        "module": "stereo",
        "title": "双目标定应用计算过程",
        "steps": [
            step(
                "input",
                "输入",
                r"(u_L, v),\ d",
                "校正后左图上的一点与它的视差（像素）。",
                values={"pixel": [u, v], "disparity": disparity},
            ),
            step(
                "rectify",
                "左图已在校正坐标系",
                r"\mathbf{x}_{rect} \sim P_1 X",
                "校正图上的像素直接满足 P1 的投影关系；原始图上的点需先用 R1 校正。",
                matrices=[matrix("P_1", projection_left)],
            ),
            step(
                "epipolar",
                "右图对应点在同一行",
                r"v_R = v_L,\quad u_R = u_L - d",
                "行对齐后，右图的匹配点只能在同一行上搜索，相差一个视差。",
                values={"right_pixel": [u - disparity, v]},
            ),
            step(
                "disparity",
                "深度由视差决定",
                r"Z = \dfrac{f_x\, b}{d}",
                "视差越小点越远；b 是基线长度（mm）。",
                values={"baseline_mm": baseline, "fx": float(projection_left[0, 0])},
            ),
            step(
                "q_matrix",
                "Q 矩阵 → 三维点",
                r"\begin{bmatrix}X\\Y\\Z\\W\end{bmatrix} = Q\begin{bmatrix}u_L\\v\\d\\1\end{bmatrix}",
                "一次矩阵乘法并除以 W，得到左相机坐标系下的三维坐标（mm）。",
                matrices=[matrix("Q", q_matrix)],
                values={"homogeneous": homogeneous.round(6).tolist(), "point_mm": point.tolist()},
            ),
        ],
    }
