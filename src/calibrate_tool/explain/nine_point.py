from __future__ import annotations

import cv2
import numpy as np

from . import matrix, step


def calibration_process(image_points: np.ndarray, platform_points: np.ndarray) -> dict:
    image_points = np.asarray(image_points, np.float64).reshape(-1, 2)
    platform_points = np.asarray(platform_points, np.float64).reshape(-1, 2)
    rows, targets = [], []
    for (u, v), (x, y) in zip(image_points, platform_points, strict=True):
        rows.append([u, v, 1.0, 0.0, 0.0, 0.0, -x * u, -x * v])
        targets.append(x)
        rows.append([0.0, 0.0, 0.0, u, v, 1.0, -y * u, -y * v])
        targets.append(y)
    # 令 h33 = 1：9 点给出 18 个方程、8 个未知数，最小二乘求解。
    coefficients = np.asarray(rows)
    solution, *_ = np.linalg.lstsq(coefficients, np.asarray(targets), rcond=None)
    homography = np.append(solution, 1.0).reshape(3, 3)
    mapped = np.column_stack([image_points, np.ones(len(image_points))]) @ homography.T
    mapped = mapped[:, :2] / mapped[:, 2:3]
    residuals = np.linalg.norm(mapped - platform_points, axis=1)
    return {
        "module": "nine_point",
        "title": "九点标定计算过程",
        "steps": [
            step(
                "input",
                "输入",
                r"(u_i,v_i)\leftrightarrow(X_i,Y_i),\ i=1..9",
                "9 组图像坐标与平台坐标一一对应；坐标顺序必须与编号 1–9 一致。",
                values={
                    "image_points": image_points.round(3).tolist(),
                    "platform_points": platform_points.round(3).tolist(),
                },
            ),
            step(
                "linear_system",
                "线性方程组 A h = b",
                r"[u\ v\ 1\ 0\ 0\ 0\ -Xu\ -Xv]\,\mathbf{h} = X,\quad [0\ 0\ 0\ u\ v\ 1\ -Yu\ -Yv]\,\mathbf{h} = Y",
                "令 h33 = 1，每个点给出两个线性方程，共 18 个方程、8 个未知数，最小二乘求解。",
                matrices=[matrix("A", coefficients), matrix("h", solution.reshape(-1, 1))],
            ),
            step(
                "homography",
                "单应矩阵 H",
                r"s\begin{bmatrix}X\\Y\\1\end{bmatrix} = H\begin{bmatrix}u\\v\\1\end{bmatrix}",
                "H 把图像像素直接映射到平台 mm 坐标；求逆即得平台 → 图像。",
                matrices=[matrix("H", homography)],
            ),
            step(
                "residuals",
                "各点残差",
                r"e_i = \|H\tilde{\mathbf{p}}_i - \mathbf{P}_i\|",
                "残差为 mm；9 点恰好确定 H 时残差接近 0，多于 9 点时残差反映测量误差。",
                values={
                    "residuals": residuals.round(6).tolist(),
                    "rms": float(np.sqrt(np.mean(residuals**2))),
                },
            ),
        ],
    }


def application_process(result: dict, pixel: list[float]) -> dict:
    homography = np.asarray(result["homography"], np.float64)
    pixel = np.asarray(pixel, np.float64)
    steps = [step("input", "输入", r"(u,v)", "图像中检测到的一点（像素）。", values={"pixel": pixel.tolist()})]
    current = pixel
    if result.get("undistorted"):
        camera_matrix = np.asarray(result["camera_matrix"], np.float64)
        distortion = np.asarray(result["distortion_coefficients"], np.float64)
        undistorted = cv2.undistortPoints(pixel.reshape(1, 1, 2), camera_matrix, distortion, P=camera_matrix).ravel()
        steps.append(
            step(
                "undistort",
                "去畸变",
                r"(u',v') = \mathrm{undistort}(u,v;K,d)",
                "本次标定启用了内参：像素先去畸变，再套用单应。",
                matrices=[matrix("K", camera_matrix), matrix("d", distortion.reshape(1, -1))],
                values={"pixel_undistorted": undistorted.tolist()},
            )
        )
        current = undistorted
    mapped = homography @ np.array([current[0], current[1], 1.0])
    platform = mapped[:2] / mapped[2]
    steps.append(
        step(
            "homography",
            "单应映射到平台",
            r"s\begin{bmatrix}X\\Y\\1\end{bmatrix} = H\begin{bmatrix}u'\v'\1\end{bmatrix}",
            "乘以 H 并除以齐次因子，得到平台坐标（mm）。",
            matrices=[matrix("H", homography)],
            values={"homogeneous": mapped.round(6).tolist(), "platform": platform.tolist()},
        )
    )
    return {"module": "nine_point", "title": "九点标定应用计算过程", "steps": steps}
