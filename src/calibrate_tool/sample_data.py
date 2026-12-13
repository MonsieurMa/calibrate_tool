"""示例数据合成器：按真实相机模型（投影 + 畸变 + 噪声）渲染标定板视图，并记录真值。

与 ``simulator.py`` 的区别：模拟相机只做正面仿射抖动、没有透视和畸变，焦距在数学上不可观；
这里每个视图都有真实的旋转/平移和镜头畸变，走完检测 + 标定后能逼近真值，用于教学与回归。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .acquisition import save_bmp_raw
from .boards import detect_board
from .models import BoardConfig, BoardKind, HandEyeType
from .session import write_yaml_json
from .simulator import render_board

SQUARE_PX = 64  # 偶数：圆点板半格偏移不会取整出错
TEXTURE_SIZE = (1600, 1200)


@dataclass(slots=True, frozen=True)
class CameraTruth:
    camera_matrix: np.ndarray
    distortion: np.ndarray
    frame_size: tuple[int, int]


@dataclass(slots=True)
class SampleView:
    file_name: str
    image: np.ndarray
    rvec: np.ndarray
    tvec: np.ndarray


@dataclass(slots=True)
class MonoSampleSet:
    board: BoardConfig
    truth: CameraTruth
    views: list[SampleView]
    seed: int

    @property
    def frame_size(self) -> tuple[int, int]:
        return self.truth.frame_size


@dataclass(slots=True, frozen=True)
class SampleManifest:
    image_dir: Path
    ground_truth_path: Path
    image_paths: list[Path]


def default_camera_truth(frame_size: tuple[int, int] = (1280, 960)) -> CameraTruth:
    """典型工业镜头：≈48° 视场、轻微桶形畸变。"""
    width, height = frame_size
    camera_matrix = np.array(
        [[0.95 * width, 0.0, width / 2.0], [0.0, 0.95 * width, height / 2.0], [0.0, 0.0, 1.0]]
    )
    distortion = np.array([-0.25, 0.08, 0.0005, -0.0003, 0.0])
    return CameraTruth(camera_matrix, distortion, frame_size)


def texture_affine(board: BoardConfig, square_px: int = SQUARE_PX, texture_size=TEXTURE_SIZE) -> tuple[float, float, float]:
    """板面 mm → ``render_board`` 纹理像素的相似变换：``u = scale*X + u0``。"""
    scale = square_px / board.square_size_mm
    width, height = texture_size
    if board.kind == BoardKind.CHARUCO:
        board_width = board.cols * square_px
        board_height = board.rows * square_px
        origin = (square_px, square_px)  # 第一个棋盘角点 id=0 在第一格右下
    elif board.kind == BoardKind.CHESSBOARD:
        board_width = (board.cols + 1) * square_px
        board_height = (board.rows + 1) * square_px
        origin = (square_px, square_px)  # 第一个内角点在第一格右下
    else:
        board_width = (board.cols + 1) * square_px
        board_height = (board.rows + 1) * square_px
        origin = (0.5 * square_px, 0.5 * square_px)  # 第一个圆心：render_board 画在 (col+0.5)·square_px
    x0 = (width - board_width) // 2
    y0 = (height - board_height) // 2
    return scale, x0 + origin[0], y0 + origin[1]


def render_view(
    texture: np.ndarray,
    texture_to_mm: tuple[float, float, float],
    camera: CameraTruth,
    rvec: np.ndarray,
    tvec: np.ndarray,
    rng: np.random.Generator,
    noise_sigma: float = 1.5,
) -> np.ndarray:
    """先按针孔模型把板面贴进图像，再用 ``undistortPoints`` 的逆映射施加镜头畸变，最后加轻微模糊与噪声。"""
    width, height = camera.frame_size
    scale, u0, v0 = texture_to_mm
    rotation, _ = cv2.Rodrigues(np.asarray(rvec, np.float64).reshape(3, 1))
    translation = np.asarray(tvec, np.float64).reshape(3, 1)
    plane_to_image = camera.camera_matrix @ np.column_stack([rotation[:, 0], rotation[:, 1], translation.ravel()])
    mm_to_texture = np.array([[scale, 0.0, u0], [0.0, scale, v0], [0.0, 0.0, 1.0]])
    # warpPerspective 需要“纹理像素 → 图像像素”：先逆回毫米平面，再经针孔投影。
    texture_to_image = plane_to_image @ np.linalg.inv(mm_to_texture)
    pinhole = cv2.warpPerspective(
        texture, texture_to_image, (width, height),
        flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255),
    )
    xs, ys = np.meshgrid(np.arange(width, dtype=np.float64), np.arange(height, dtype=np.float64))
    pixels = np.stack([xs.ravel(), ys.ravel()], axis=1).reshape(-1, 1, 2)
    undistorted = cv2.undistortPoints(
        pixels, camera.camera_matrix, camera.distortion, P=camera.camera_matrix
    ).reshape(height, width, 2).astype(np.float32)
    distorted = cv2.remap(
        pinhole, undistorted[..., 0], undistorted[..., 1], cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255),
    )
    blurred = cv2.GaussianBlur(distorted, (3, 3), 0.5)
    noisy = blurred.astype(np.float64) + rng.normal(0.0, noise_sigma, blurred.shape)
    return np.clip(noisy, 0.0, 255.0).astype(np.uint8)


def _align_truth_to_detection(
    image: np.ndarray,
    board: BoardConfig,
    rvec: np.ndarray,
    tvec: np.ndarray,
    camera: CameraTruth,
) -> tuple[np.ndarray, np.ndarray]:
    """把真值位姿改写到 ``detect_board`` 返回的角点顺序。

    检测器返回的角点顺序可能与生成顺序相差板面内的对称变换（棋盘格 180° 对称最典型），
    标定估计按检测顺序解位姿，真值也必须写成同一约定，3D 里真值虚线才能与估计坐标系重合。
    做法：渲染后真实检测一次，检测点与已知投影点按最近邻配对，求出检测顺序相对生成顺序的
    板面内旋转和平移，复合进真值位姿。平均配对残差 > 2px 或变换不是纯板面内旋转时直接报错。
    """
    detection = detect_board(image, board)
    if not detection.ok or detection.detection is None:
        raise RuntimeError(f"示例数据自检失败，无法检测标定板：{detection.message}")
    object_points = np.asarray(detection.detection.object_points, np.float64).reshape(-1, 3)[:, :2]
    image_points = np.asarray(detection.detection.image_points, np.float64).reshape(-1, 2)
    projected, _ = cv2.projectPoints(
        np.asarray(detection.detection.object_points, np.float64),
        np.asarray(rvec, np.float64).reshape(3, 1),
        np.asarray(tvec, np.float64).reshape(3, 1),
        camera.camera_matrix,
        camera.distortion,
    )
    projected = projected.reshape(-1, 2)
    if len(image_points) != len(projected):
        raise RuntimeError("示例数据自检失败：检测点数量与物点数量不一致")
    distances = np.linalg.norm(image_points[:, None, :] - projected[None, :, :], axis=2)
    nearest = distances.argmin(axis=1)
    # 用平均残差衡量配对质量：正确配对的检测噪声均值约 0.6–1.2px（ChArUco 最高），
    # 错误配对（对称性/约定不一致）是几十像素量级，2px 阈值留足判别余量。
    pairing_error = float(distances[np.arange(len(nearest)), nearest].mean())
    if pairing_error > 2.0:
        raise RuntimeError(
            f"示例数据自检失败：检测点与投影点平均配对残差 {pairing_error:.2f}px 超过 2px"
        )
    # 检测点 j 是物方 canonical[k(j)]（nearest），检测器赋给它 canonical[j]。
    # 求板面内变换 M：检测器坐标 canonical[j] → 生成顺序坐标 canonical[k(j)]，
    # 真值改写为 P_detect = P_generator ∘ M（同一物理角点在同一像素成像）。
    detector_coords = object_points
    generator_coords = object_points[nearest]
    detector_center = detector_coords.mean(axis=0)
    generator_center = generator_coords.mean(axis=0)
    covariance = (detector_coords - detector_center).T @ (generator_coords - generator_center)
    u, _s, vt = np.linalg.svd(covariance)
    rotation_2d = vt.T @ np.diag([1.0, float(np.sign(np.linalg.det(vt @ u.T)))]) @ u.T
    translation_2d = generator_center - rotation_2d @ detector_center
    fit_residual = float(
        np.linalg.norm(detector_coords @ rotation_2d.T + translation_2d - generator_coords, axis=1).max()
    )
    if fit_residual > 1e-6 or abs(float(np.linalg.det(rotation_2d)) - 1.0) > 1e-9:
        raise RuntimeError("示例数据自检失败：检测顺序相对生成顺序的变换不是纯板面内旋转")
    transform = np.eye(4)
    transform[:2, :2] = rotation_2d
    transform[:2, 3] = translation_2d  # 平移在奇次矩阵第 4 列
    truth = np.eye(4)
    truth[:3, :3] = cv2.Rodrigues(np.asarray(rvec, np.float64).reshape(3, 1))[0]
    truth[:3, 3] = np.asarray(tvec, np.float64).ravel()
    aligned = truth @ transform
    return cv2.Rodrigues(aligned[:3, :3])[0].reshape(3), aligned[:3, 3]


def _pose_sequence(
    rng: np.random.Generator,
    count: int,
    board: BoardConfig,
    camera: CameraTruth,
    center_bias_px: tuple[float, float] = (0.0, 0.0),
) -> list[tuple[np.ndarray, np.ndarray]]:
    """多样化位姿：倾斜 ±32°、偏航 ±8°、距离让板占画面约 55%、位置抖动。"""
    width, _height = camera.frame_size
    board_width_mm = board.cols * board.square_size_mm
    distance = camera.camera_matrix[0, 0] * board_width_mm / (0.55 * width)
    poses = []
    for index in range(count):
        # 首视图接近正面，便于用户一眼看懂；其余视图明显倾斜。
        tilt = 0.0 if index == 0 else float(rng.uniform(0.35, 0.56))
        rx = tilt * float(rng.choice([-1.0, 1.0])) + float(rng.uniform(-0.08, 0.08))
        ry = tilt * float(rng.choice([-1.0, 1.0])) + float(rng.uniform(-0.08, 0.08))
        rz = float(rng.uniform(-0.15, 0.15))
        rmat = cv2.Rodrigues(np.array([rx, 0.0, 0.0]))[0] @ cv2.Rodrigues(np.array([0.0, ry, 0.0]))[0]
        rmat = rmat @ cv2.Rodrigues(np.array([0.0, 0.0, rz]))[0]
        rvec = cv2.Rodrigues(rmat)[0].reshape(3)
        center_mm = np.array([board.cols, board.rows]) * board.square_size_mm / 2.0
        jitter = rng.uniform(-0.08, 0.08, size=2) * width
        center_px = np.array(
            [width / 2.0 + jitter[0] + center_bias_px[0], camera.frame_size[1] / 2.0 + jitter[1] + center_bias_px[1]]
        )
        z = distance * float(rng.uniform(0.9, 1.15))
        center_cam = np.array(
            [
                (center_px[0] - camera.camera_matrix[0, 2]) / camera.camera_matrix[0, 0] * z,
                (center_px[1] - camera.camera_matrix[1, 2]) / camera.camera_matrix[1, 1] * z,
                z,
            ]
        )
        tvec = center_cam - rmat @ np.array([center_mm[0], center_mm[1], 0.0])
        poses.append((rvec.astype(np.float64), tvec.astype(np.float64)))
    return poses


def generate_mono_sample_set(
    board: BoardConfig,
    seed: int = 0,
    view_count: int = 12,
    camera: CameraTruth | None = None,
) -> MonoSampleSet:
    camera = camera or default_camera_truth()
    rng = np.random.default_rng(seed)
    texture = render_board(board, *TEXTURE_SIZE, SQUARE_PX)
    affine = texture_affine(board)
    views = []
    for index, (rvec, tvec) in enumerate(_pose_sequence(rng, view_count, board, camera)):
        image = render_view(texture, affine, camera, rvec, tvec, rng)
        truth_rvec, truth_tvec = _align_truth_to_detection(image, board, rvec, tvec, camera)
        views.append(
            SampleView(
                file_name=f"view_{index:02d}.bmp",
                image=image,
                rvec=truth_rvec,
                tvec=truth_tvec,
            )
        )
    return MonoSampleSet(board, camera, views, seed)


def truth_payload(sample_set: MonoSampleSet) -> dict:
    return {
        "seed": sample_set.seed,
        "board_config": sample_set.board.to_dict(),
        "frame_size": list(sample_set.frame_size),
        "camera_matrix": sample_set.truth.camera_matrix,
        "distortion_coefficients": sample_set.truth.distortion,
        "rvecs": [np.asarray(view.rvec).reshape(3, 1) for view in sample_set.views],
        "tvecs": [np.asarray(view.tvec).reshape(3, 1) for view in sample_set.views],
        "view_files": [view.file_name for view in sample_set.views],
    }


def write_sample_set(sample_set: MonoSampleSet, session_dir: Path, subdir: str = "mono") -> SampleManifest:
    """示例图按真实流程以 BMP 落盘；真值写 ``ground_truth.yaml/json`` 供“估计 vs 真值”对照。"""
    image_dir = session_dir / subdir
    paths = []
    for view in sample_set.views:
        info = save_bmp_raw(image_dir / view.file_name, view.image)
        paths.append(Path(info["path"]))
    yaml_path, _json_path = write_yaml_json(session_dir / "ground_truth", truth_payload(sample_set))
    return SampleManifest(image_dir, yaml_path, paths)


@dataclass(slots=True, frozen=True)
class StereoTruth:
    camera_matrix: np.ndarray
    distortion: np.ndarray
    frame_size: tuple[int, int]
    rotation: np.ndarray  # 左→右相机旋转
    translation: np.ndarray  # OpenCV 约定：P_right = R·P_left + T，即左相机原点在右相机坐标系下的位置（mm）


@dataclass(slots=True)
class StereoPair:
    left: SampleView
    right: SampleView


@dataclass(slots=True)
class StereoSampleSet:
    board: BoardConfig
    truth: StereoTruth
    pairs: list[StereoPair]
    seed: int

    @property
    def frame_size(self) -> tuple[int, int]:
        return self.truth.frame_size


def generate_stereo_sample_set(
    board: BoardConfig,
    seed: int = 0,
    pair_count: int = 10,
    baseline_mm: float = 60.0,
    camera: CameraTruth | None = None,
) -> StereoSampleSet:
    """右相机 = 左相机沿 +x 平移 ``baseline_mm``（光轴平行）；每对图共用同一个板位姿。"""
    camera = camera or default_camera_truth()
    rng = np.random.default_rng(seed)
    texture = render_board(board, *TEXTURE_SIZE, SQUARE_PX)
    affine = texture_affine(board)
    width, _height = camera.frame_size
    distance = camera.camera_matrix[0, 0] * (board.cols * board.square_size_mm) / (0.55 * width)
    parallax_px = baseline_mm / distance * camera.camera_matrix[0, 0]
    baseline = np.array([baseline_mm, 0.0, 0.0])
    poses = _pose_sequence(rng, pair_count, board, camera, center_bias_px=(parallax_px / 2.0, 0.0))
    pairs = []
    for index, (rvec, tvec) in enumerate(poses):
        right_tvec = tvec - baseline
        pairs.append(
            StereoPair(
                left=SampleView(
                    f"left_{index:04d}.bmp", render_view(texture, affine, camera, rvec, tvec, rng), rvec, tvec
                ),
                right=SampleView(
                    f"right_{index:04d}.bmp", render_view(texture, affine, camera, rvec, right_tvec, rng), rvec, right_tvec
                ),
            )
        )
    # 右相机在左相机 +x 方向 baseline 处 ⇒ 左相机原点在右相机坐标系中为 -baseline。
    truth = StereoTruth(camera.camera_matrix, camera.distortion, camera.frame_size, np.eye(3), -baseline)
    return StereoSampleSet(board, truth, pairs, seed)


@dataclass(slots=True, frozen=True)
class HandEyeTruth:
    hand_eye_type: HandEyeType
    camera_matrix: np.ndarray
    distortion: np.ndarray
    frame_size: tuple[int, int]
    rotation: np.ndarray  # X：眼在手 = camera_to_flange，眼在外 = camera_to_base
    translation: np.ndarray  # mm


@dataclass(slots=True)
class HandEyeSampleSet:
    hand_eye_type: HandEyeType
    board: BoardConfig
    truth: HandEyeTruth
    views: list[SampleView]
    pose_text: str  # 每行一个 flange_to_base：x y z qx qy qz qw
    seed: int

    @property
    def frame_size(self) -> tuple[int, int]:
        return self.truth.frame_size


def _random_transform(
    rng: np.random.Generator, translation: np.ndarray, max_angle_deg: float = 20.0
) -> tuple[np.ndarray, np.ndarray]:
    axis = rng.normal(size=3)
    axis /= np.linalg.norm(axis)
    angle = np.radians(rng.uniform(0.0, max_angle_deg))
    rotation = cv2.Rodrigues(axis * angle)[0]
    return rotation, translation.reshape(3, 1).astype(np.float64)


def _compose(r1, t1, r2, t2) -> tuple[np.ndarray, np.ndarray]:
    return r1 @ r2, (r1 @ t2 + t1).reshape(3, 1)


def _invert(rotation, translation) -> tuple[np.ndarray, np.ndarray]:
    r_inv = rotation.T
    return r_inv, (-r_inv @ translation.reshape(3, 1)).reshape(3, 1)


def stereo_truth_payload(sample_set: StereoSampleSet) -> dict:
    return {
        "seed": sample_set.seed,
        "board_config": sample_set.board.to_dict(),
        "frame_size": list(sample_set.frame_size),
        "camera_matrix": sample_set.truth.camera_matrix,
        "distortion_coefficients": sample_set.truth.distortion,
        "rotation": sample_set.truth.rotation,
        "translation": sample_set.truth.translation,
    }


def write_stereo_sample_set(sample_set: StereoSampleSet, session_dir: Path) -> SampleManifest:
    root = session_dir / "stereo" / "sample_data"
    paths = []
    for pair in sample_set.pairs:
        paths.append(Path(save_bmp_raw(root / pair.left.file_name, pair.left.image)["path"]))
        paths.append(Path(save_bmp_raw(root / pair.right.file_name, pair.right.image)["path"]))
    yaml_path, _json_path = write_yaml_json(session_dir / "ground_truth", stereo_truth_payload(sample_set))
    return SampleManifest(root, yaml_path, paths)


def _quaternion_xyzw(rotation: np.ndarray) -> np.ndarray:
    x, y, z = cv2.Rodrigues(rotation)[0].ravel()
    angle = float(np.linalg.norm([x, y, z]))
    axis = np.array([x, y, z]) / angle if angle > 1e-12 else np.array([0.0, 0.0, 1.0])
    half = angle / 2.0
    vector = axis * np.sin(half)
    return np.array([vector[0], vector[1], vector[2], np.cos(half)])


def generate_hand_eye_sample_set(
    hand_eye_type: HandEyeType,
    board: BoardConfig,
    seed: int = 0,
    pose_count: int = 8,
    camera: CameraTruth | None = None,
) -> HandEyeSampleSet:
    """按已知手眼矩阵 X 合成各法兰位姿下的标定板图像，并给出对应的 flange_to_base 位姿文本。

    眼在手：板固定在基座（板坐标系 = 基座坐标系），相机随法兰运动，C_i = F_i · X，P_i = C_i⁻¹。
    眼在外：相机固定在基座（X = camera_to_base），板固定在法兰（固定偏移 M），B_i = F_i · M，P_i = X⁻¹ · B_i。
    """
    camera = camera or default_camera_truth()
    rng = np.random.default_rng(seed)
    texture = render_board(board, *TEXTURE_SIZE, SQUARE_PX)
    affine = texture_affine(board)
    x_rotation, x_translation = _random_transform(
        rng, np.array([45.0, -30.0, 60.0]) + rng.uniform(-15, 15, 3)
    )
    board_on_flange = _random_transform(rng, np.array([0.0, 0.0, 80.0]) + rng.uniform(-10, 10, 3), 10.0)
    target_poses = _pose_sequence(rng, pose_count, board, camera)
    views: list[SampleView] = []
    flange_poses: list[tuple[np.ndarray, np.ndarray]] = []
    for index, (rvec, tvec) in enumerate(target_poses):
        p_rotation = cv2.Rodrigues(rvec)[0]
        p_translation = tvec.reshape(3, 1)
        if hand_eye_type == HandEyeType.EYE_IN_HAND:
            camera_in_base = _invert(p_rotation, p_translation)  # 板 = 基座
            flange = _compose(*camera_in_base, *_invert(x_rotation, x_translation))  # F = C · X⁻¹
        else:
            board_in_base = _compose(x_rotation, x_translation, p_rotation, p_translation)  # B = X · P
            flange = _compose(*board_in_base, *_invert(*board_on_flange))  # F = B · M⁻¹
        flange_poses.append(flange)
        views.append(
            SampleView(f"pose_{index:02d}.bmp", render_view(texture, affine, camera, rvec, tvec, rng), rvec, tvec)
        )
    lines = []
    for rotation, translation in flange_poses:
        quaternion = _quaternion_xyzw(rotation)
        values = [*translation.ravel(), *quaternion]
        lines.append(" ".join(f"{value:.6f}" for value in values))
    truth = HandEyeTruth(
        hand_eye_type, camera.camera_matrix, camera.distortion, camera.frame_size, x_rotation, x_translation.ravel()
    )
    return HandEyeSampleSet(hand_eye_type, board, truth, views, "\n".join(lines), seed)


def hand_eye_truth_payload(sample_set: HandEyeSampleSet) -> dict:
    return {
        "seed": sample_set.seed,
        "board_config": sample_set.board.to_dict(),
        "hand_eye_type": sample_set.hand_eye_type.value,
        "frame_size": list(sample_set.frame_size),
        "camera_matrix": sample_set.truth.camera_matrix,
        "distortion_coefficients": sample_set.truth.distortion,
        "hand_eye_rotation": sample_set.truth.rotation,
        "hand_eye_translation": sample_set.truth.translation,
    }


def write_hand_eye_sample_set(sample_set: HandEyeSampleSet, session_dir: Path) -> SampleManifest:
    root = session_dir / "hand_eye" / "sample_data"
    paths = [Path(save_bmp_raw(root / view.file_name, view.image)["path"]) for view in sample_set.views]
    yaml_path, _json_path = write_yaml_json(session_dir / "ground_truth", hand_eye_truth_payload(sample_set))
    return SampleManifest(root, yaml_path, paths)
