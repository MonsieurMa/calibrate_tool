from __future__ import annotations

import cv2
import numpy as np

from ..models import DistortionModel
from . import matrix, step


def _vij(p: np.ndarray, q: np.ndarray) -> np.ndarray:
    return np.array(
        [p[0] * q[0], p[0] * q[1] + p[1] * q[0], p[1] * q[1], p[2] * q[0] + p[0] * q[2], p[2] * q[1] + p[1] * q[2], p[2] * q[2]]
    )


def zhang_intrinsics(homographies: list[np.ndarray]) -> np.ndarray | None:
    """张氏闭式解：h1、h2 与 K⁻ᵀK⁻¹ 的两个正交约束 → V b = 0 → B → K0。"""
    rows = []
    for homography in homographies:
        h = np.asarray(homography, np.float64)
        rows.append(_vij(h[:, 0], h[:, 1]))
        rows.append(_vij(h[:, 0], h[:, 0]) - _vij(h[:, 1], h[:, 1]))
    constraints = np.asarray(rows)
    # 列均衡化：h 的元素跨越 1e0–1e3 量级，不缩放时零空间会被数值噪声淹没。
    column_scale = np.linalg.norm(constraints, axis=0)
    if np.any(column_scale <= 0):
        return None
    _u, _s, vt = np.linalg.svd(constraints / column_scale)
    b = vt[-1] / column_scale
    if b[0] < 0:
        b = -b  # B 必须正定
    denominator = b[0] * b[2] - b[1] ** 2
    if abs(denominator) < 1e-12:
        return None
    v0 = (b[1] * b[3] - b[0] * b[4]) / denominator
    u0 = (b[1] * b[4] - b[2] * b[3]) / denominator
    lam = b[5] - (b[3] ** 2 + v0 * (b[1] * b[3] - b[0] * b[4])) / b[0]
    if lam <= 0 or b[0] <= 0:
        return None
    alpha = np.sqrt(lam / b[0])
    beta = np.sqrt(lam * b[0] / denominator)
    gamma = -b[1] * alpha**2 * beta / lam
    return np.array([[alpha, gamma, u0], [0.0, beta, v0], [0.0, 0.0, 1.0]])


def distort_normalized(x: float, y: float, distortion: np.ndarray) -> tuple[float, float, float]:
    """标准畸变模型：返回 (x_d, y_d, r²)。"""
    d = np.asarray(distortion, np.float64).ravel()
    k1, k2, p1, p2 = (list(d) + [0.0] * 5)[:4]
    k3 = d[4] if len(d) > 4 else 0.0
    r2 = x * x + y * y
    radial = 1.0 + k1 * r2 + k2 * r2**2 + k3 * r2**3
    x_d = x * radial + 2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x)
    y_d = y * radial + p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y
    return x_d, y_d, r2


def distort_normalized_rational(x: float, y: float, distortion: np.ndarray) -> tuple[float, float, float]:
    """有理畸变模型（OpenCV 8 值布局 k1 k2 p1 p2 k3 k4 k5 k6）：返回 (x_d, y_d, r²)。"""
    d = np.asarray(distortion, np.float64).ravel()
    k1, k2, p1, p2, k3, k4, k5, k6 = (list(d) + [0.0] * 8)[:8]
    r2 = x * x + y * y
    numerator = 1.0 + k1 * r2 + k2 * r2**2 + k3 * r2**3
    denominator = 1.0 + k4 * r2 + k5 * r2**2 + k6 * r2**3
    radial = numerator / denominator
    x_d = x * radial + 2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x)
    y_d = y * radial + p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y
    return x_d, y_d, r2


def distort_normalized_fisheye(x: float, y: float, distortion: np.ndarray) -> tuple[float, float, float]:
    """鱼眼 θ 多项式模型（k1..k4，OpenCV 约定 x' = θd/r·a）：返回 (x', y', r²)。"""
    d = np.asarray(distortion, np.float64).ravel()
    k1, k2, k3, k4 = (list(d) + [0.0] * 4)[:4]
    r2 = x * x + y * y
    r = float(np.sqrt(r2))
    theta = float(np.arctan(r))
    theta2 = theta * theta
    theta_d = theta * (1.0 + k1 * theta2 + k2 * theta2**2 + k3 * theta2**3 + k4 * theta2**4)
    scale = theta_d / r if r > 1e-12 else 1.0
    return x * scale, y * scale, r2


def calibration_process(
    objects: list[np.ndarray],
    images: list[np.ndarray],
    frame_size: tuple[int, int],
    model: DistortionModel,
    final: dict,
) -> dict:
    steps = [
        step(
            "input",
            "输入",
            r"\mathbf{P}_i=(X,Y,0),\ \mathbf{p}_i=(u,v)",
            f"{len(objects)} 个视图，每视图 {len(objects[0])} 个标定板点，图像 {frame_size[0]}×{frame_size[1]}，"
            f"畸变模型 {model.value}。物点坐标以板左上角为原点、单位 mm。",
            values={"views": len(objects), "points_per_view": len(objects[0])},
        )
    ]
    homographies = []
    for obj, img in zip(objects, images, strict=True):
        homography, _ = cv2.findHomography(
            np.asarray(obj, np.float64)[:, :2], np.asarray(img, np.float64).reshape(-1, 2), method=0
        )
        homographies.append(homography / homography[2, 2])
    steps.append(
        step(
            "homographies",
            "每视图单应 H_i",
            r"s\tilde{\mathbf{p}} = H\tilde{\mathbf{P}},\quad H = K[\mathbf{r}_1\ \mathbf{r}_2\ \mathbf{t}]",
            "平面板的单应把板面 mm 坐标直接映射到像素；H 的前两列是 K·r1、K·r2——内参就藏在这里。"
            "拟合残差（边缘可达几像素）正是镜头畸变：单应是针孔模型，所以最后一步必须联合优化畸变。",
            matrices=[matrix(f"H_{index}", h) for index, h in enumerate(homographies)],
        )
    )
    k0 = zhang_intrinsics(homographies)
    steps.append(
        step(
            "intrinsics_initial",
            "内参初值 K0（张氏闭式解）",
            r"\mathbf{h}_1^\top B \mathbf{h}_2 = 0,\ \mathbf{h}_1^\top B \mathbf{h}_1 = \mathbf{h}_2^\top B \mathbf{h}_2,\ B = K^{-\top}K^{-1}",
            "每张 H 给出两个关于 B 的线性方程，所有视图叠成 V b = 0，取最小奇异向量得到 B，再分解出焦距与主点。"
            if k0 is not None
            else "视图倾斜不足，B 矩阵退化，无法闭式求出内参初值（这说明标定板位姿需要更多倾斜）。",
            matrices=[matrix("K_0", k0)] if k0 is not None else [],
            values={"fx": k0[0, 0], "fy": k0[1, 1], "cx": k0[0, 2], "cy": k0[1, 2]} if k0 is not None else {},
        )
    )
    steps.append(
        step(
            "refined",
            "非线性优化后的 K 与畸变 d",
            r"\min_{K,d,\{r_i,t_i\}} \sum_i \sum_j \left\| \pi(K,d,R_i,t_i,\mathbf{P}_{ij}) - \mathbf{p}_{ij} \right\|^2",
            "以 K0 为起点，Levenberg–Marquardt 同时优化内参、畸变和每个视图的外参，最小化重投影误差。",
            matrices=[
                matrix("K", final["camera_matrix"]),
                matrix("d", np.asarray(final["distortion_coefficients"]).reshape(1, -1)),
            ],
        )
    )
    extrinsic_matrices = []
    per_view_errors = final.get("per_view_errors")
    per_view_errors = [] if per_view_errors is None else list(per_view_errors)
    for index, (rvec, tvec) in enumerate(zip(final["rvecs"], final["tvecs"], strict=True)):
        rotation = cv2.Rodrigues(np.asarray(rvec, np.float64))[0]
        translation = np.asarray(tvec, np.float64).ravel().round(3).tolist()
        extrinsic_matrices.append(matrix(f"R_{index}", rotation, f"t = {translation} mm"))
    steps.append(
        step(
            "extrinsics_and_errors",
            "每视图外参与重投影误差",
            r"R_i, t_i = \arg\min \sum_j \|\pi(K,d,R,t,\mathbf{P}_{ij}) - \mathbf{p}_{ij}\|^2",
            "固定 K、d 后每个视图单独解出板位姿；重投影误差（像素）衡量该视图贴合程度，"
            "某个视图误差明显偏大通常意味着角点检测受遮挡或反光影响。",
            matrices=extrinsic_matrices,
            values={"per_view_errors": [round(float(error), 4) for error in per_view_errors]},
        )
    )
    return {"module": "mono", "title": "张氏标定计算过程", "steps": steps}


def application_process(result: dict, view_index: int, point: list[float]) -> dict:
    """应用计算过程：板点 (X,Y,0) → 相机坐标 → 归一化 → 加畸变 → 像素。"""
    camera_matrix = np.asarray(result["camera_matrix"], np.float64)
    distortion = np.asarray(result["distortion_coefficients"], np.float64)
    rotation = cv2.Rodrigues(np.asarray(result["rvecs"][view_index], np.float64))[0]
    translation = np.asarray(result["tvecs"][view_index], np.float64).ravel()
    point_mm = np.asarray(point, np.float64)
    steps = [
        step(
            "input",
            "输入",
            r"\mathbf{P}=(X,Y,Z),\ R_k,\ t_k",
            f"取第 {view_index} 个视图的外参，板点 {point_mm.tolist()}（mm）。",
            matrices=[matrix("R", rotation), matrix("t", translation.reshape(3, 1))],
            values={"point": point_mm.tolist(), "view_index": view_index},
        )
    ]
    camera_point = rotation @ point_mm + translation
    steps.append(
        step(
            "rotate_translate",
            "板坐标 → 相机坐标",
            r"\mathbf{P}_c = R\mathbf{P} + t",
            "把板上的点变换到相机坐标系：Z_c 就是该点到相机的距离（mm）。",
            values={"camera_point": camera_point.round(6).tolist()},
        )
    )
    x, y = camera_point[0] / camera_point[2], camera_point[1] / camera_point[2]
    steps.append(
        step(
            "normalize",
            "透视归一化",
            r"x = X_c/Z_c,\quad y = Y_c/Z_c",
            "除以深度得到归一化像平面坐标（无单位）。",
            values={"x": x, "y": y, "depth": camera_point[2]},
        )
    )
    model = str(result.get("distortion_model", DistortionModel.STANDARD_5.value))
    if model == DistortionModel.FISHEYE.value:
        x_d, y_d, r2 = distort_normalized_fisheye(x, y, distortion)
        theta = float(np.arctan(np.sqrt(r2)))
        theta2 = theta * theta
        k1, k2, k3, k4 = (list(distortion.ravel()) + [0.0] * 4)[:4]
        theta_d = theta * (1.0 + k1 * theta2 + k2 * theta2**2 + k3 * theta2**3 + k4 * theta2**4)
        steps.append(
            step(
                "distort",
                "施加镜头畸变（鱼眼模型）",
                r"\theta=\arctan r,\ \theta_d=\theta(1+k_1\theta^2+k_2\theta^4+k_3\theta^6+k_4\theta^8),\ x'=\tfrac{\theta_d}{r}a",
                "鱼眼模型用入射角 θ 的多项式描述投影：归一化坐标按 θ_d/r 缩放（r 是针孔归一化半径）；不含切向项。",
                matrices=[matrix("d", distortion.reshape(1, -1))],
                values={"r2": r2, "theta": theta, "theta_d": theta_d, "x_distorted": x_d, "y_distorted": y_d},
            )
        )
    elif model == DistortionModel.RATIONAL_8.value:
        x_d, y_d, r2 = distort_normalized_rational(x, y, distortion)
        steps.append(
            step(
                "distort",
                "施加镜头畸变（有理模型）",
                r"x_d = x\,\frac{1+k_1r^2+k_2r^4+k_3r^6}{1+k_4r^2+k_5r^4+k_6r^6} + 2p_1xy + p_2(r^2+2x^2)",
                "有理模型在分子、分母各放一组径向多项式，适配强畸变镜头；切向项与标准模型相同。",
                matrices=[matrix("d", distortion.reshape(1, -1))],
                values={"r2": r2, "x_distorted": x_d, "y_distorted": y_d},
            )
        )
    else:
        x_d, y_d, r2 = distort_normalized(x, y, distortion)
        steps.append(
            step(
                "distort",
                "施加镜头畸变",
                r"x_d = x(1+k_1r^2+k_2r^4+k_3r^6) + 2p_1xy + p_2(r^2+2x^2)",
                "径向畸变随 r² 增大，切向畸变来自镜头与传感器不平行。",
                matrices=[matrix("d", distortion.reshape(1, -1))],
                values={"r2": r2, "x_distorted": x_d, "y_distorted": y_d},
            )
        )
    pixel = [
        camera_matrix[0, 0] * x_d + camera_matrix[0, 1] * y_d + camera_matrix[0, 2],
        camera_matrix[1, 1] * y_d + camera_matrix[1, 2],
    ]
    steps.append(
        step(
            "pixel",
            "归一化 → 像素",
            r"u = f_x x_d + c_x,\quad v = f_y y_d + c_y",
            "乘焦距加主点，得到该点在图像中的像素坐标。",
            matrices=[matrix("K", camera_matrix)],
            values={"pixel": [float(pixel[0]), float(pixel[1])]},
        )
    )
    return {"module": "mono", "title": "张氏标定应用计算过程", "steps": steps}
