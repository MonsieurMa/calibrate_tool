import math

import pytest
import cv2
import numpy as np

from calibrate_tool.hand_eye import PoseInputConfig, parse_pose_text
from calibrate_tool.models import HandEyeType
from calibrate_tool.hand_eye import calibrate_hand_eye
from calibrate_tool.result_io import save_calibration
from calibrate_tool.calibration import CalibrationError, CalibrationOutput
from calibrate_tool.session import write_yaml_json


def test_pose_parser_quaternion() -> None:
    r_list, t_list = parse_pose_text("10 20 30 0 0 0 1", PoseInputConfig("quat_xyzw"))
    assert np.allclose(r_list[0], np.eye(3))
    assert np.allclose(t_list[0].ravel(), [10, 20, 30])


def test_pose_parser_rpy_degrees() -> None:
    rotations, _ = parse_pose_text("0 0 0 0 0 90", PoseInputConfig("rpy_deg_xyz"))
    assert np.allclose(rotations[0] @ np.asarray([0, 1, 0]), [-1, 0, 0], atol=1e-8)


def test_pose_parser_rpy_xyz_composes_intrinsic_rotations() -> None:
    rotations, _ = parse_pose_text("0 0 0 10 20 30", PoseInputConfig("rpy_deg_xyz"))
    rx = cv2.Rodrigues(np.asarray([np.deg2rad(10), 0.0, 0.0]))[0]
    ry = cv2.Rodrigues(np.asarray([0.0, np.deg2rad(20), 0.0]))[0]
    rz = cv2.Rodrigues(np.asarray([0.0, 0.0, np.deg2rad(30)]))[0]
    assert np.allclose(rotations[0], rz @ ry @ rx, atol=1e-8)


def _rt(rotation: np.ndarray, translation: np.ndarray) -> np.ndarray:
    matrix = np.eye(4)
    matrix[:3, :3] = rotation
    matrix[:3, 3] = np.asarray(translation).ravel()
    return matrix


def test_hand_eye_synthetic_eye_in_hand() -> None:
    known = _rt(cv2.Rodrigues(np.asarray([0.0, np.pi / 9, 0.0]))[0], [50.0, -30.0, 120.0])
    known_inverse = np.linalg.inv(known)
    base_to_target = _rt(cv2.Rodrigues(np.asarray([0.1, -0.2, 0.05]))[0], [500.0, 100.0, 20.0])
    robot_r = []
    robot_t = []
    target_r = []
    target_t = []
    axes = np.asarray(
        [[0.0, 1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0],
         [1.0, 1.0, 0.0], [0.0, 1.0, 1.0], [1.0, 0.0, 1.0]]
    )
    axes /= np.linalg.norm(axes, axis=1, keepdims=True)
    for index in range(12):
        angle = (index % 6) * np.pi / 15
        rotation = cv2.Rodrigues(axes[index % 6] * angle)[0]
        gripper = _rt(rotation,
                      [80.0 * math.sin(angle), 50.0 * math.cos(angle), 350.0 + 35.0 * index / 12])
        target_to_camera = known_inverse @ np.linalg.inv(gripper) @ base_to_target
        robot_r.append(gripper[:3, :3])
        robot_t.append(gripper[:3, 3:].copy())
        target_r.append(cv2.Rodrigues(target_to_camera[:3, :3])[0])
        target_t.append(target_to_camera[:3, 3:].copy())
    output = calibrate_hand_eye(
        HandEyeType.EYE_IN_HAND, "CALIB_HAND_EYE_TSAI", robot_r, robot_t, target_r, target_t
    )
    assert np.allclose(output.data["rotation"], known[:3, :3], atol=1e-5)
    assert np.allclose(output.data["translation"], known[:3, 3:], atol=1e-4)


def test_hand_eye_synthetic_eye_to_hand() -> None:
    camera_to_base = _rt(
        cv2.Rodrigues(np.asarray([0.0, np.pi / 12, 0.0]))[0],
        [-80.0, 40.0, 300.0],
    )
    base_to_target = _rt(
        cv2.Rodrigues(np.asarray([-0.1, 0.15, 0.0]))[0],
        [420.0, -60.0, 30.0],
    )
    robot_r = []
    robot_t = []
    target_r = []
    target_t = []
    axes = np.asarray(
        [[0.0, 1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0],
         [1.0, 1.0, 0.0], [0.0, 1.0, 1.0], [1.0, 0.0, 1.0]]
    )
    axes /= np.linalg.norm(axes, axis=1, keepdims=True)
    for index in range(10):
        angle = (index % 6) * np.pi / 15
        base_to_gripper = _rt(
            cv2.Rodrigues(axes[index % 6] * angle)[0],
            [60.0 * math.sin(angle), 30.0 * math.cos(angle), 280.0 + 30.0 * index / 10],
        )
        target_to_camera = (
            np.linalg.inv(camera_to_base) @ np.linalg.inv(base_to_gripper) @ base_to_target
        )
        flange_to_base = np.linalg.inv(base_to_gripper)
        robot_r.append(flange_to_base[:3, :3])
        robot_t.append(flange_to_base[:3, 3:].copy())
        target_r.append(cv2.Rodrigues(target_to_camera[:3, :3])[0])
        target_t.append(target_to_camera[:3, 3:].copy())
    output = calibrate_hand_eye(
        HandEyeType.EYE_TO_HAND, "CALIB_HAND_EYE_TSAI", robot_r, robot_t, target_r, target_t
    )
    assert np.allclose(output.data["rotation"], camera_to_base[:3, :3], atol=1e-5)
    assert np.allclose(output.data["translation"], camera_to_base[:3, 3:], atol=1e-4)


_AXES = np.asarray(
    [[0.0, 1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0],
     [1.0, 1.0, 0.0], [0.0, 1.0, 1.0], [1.0, 0.0, 1.0]]
)
_AXES /= np.linalg.norm(_AXES, axis=1, keepdims=True)


def _eye_in_hand_views(known: np.ndarray):
    """返回 flange_to_base 输入与期望的 camera_to_flange。"""
    known_inverse = np.linalg.inv(known)
    base_to_target = _rt(cv2.Rodrigues(np.asarray([0.1, -0.2, 0.05]))[0], [500.0, 100.0, 20.0])
    robot_r, robot_t, target_r, target_t = [], [], [], []
    for index in range(12):
        angle = (index % 6) * np.pi / 15
        rotation = cv2.Rodrigues(_AXES[index % 6] * angle)[0]
        gripper = _rt(rotation,
                      [80.0 * math.sin(angle), 50.0 * math.cos(angle), 350.0 + 35.0 * index / 12])
        target_to_camera = known_inverse @ np.linalg.inv(gripper) @ base_to_target
        robot_r.append(gripper[:3, :3])
        robot_t.append(gripper[:3, 3:].copy())
        target_r.append(cv2.Rodrigues(target_to_camera[:3, :3])[0])
        target_t.append(target_to_camera[:3, 3:].copy())
    return robot_r, robot_t, target_r, target_t


def _eye_to_hand_views(camera_to_base: np.ndarray):
    """返回 flange_to_base 输入与期望的 camera_to_base。"""
    base_to_target = _rt(cv2.Rodrigues(np.asarray([-0.1, 0.15, 0.0]))[0], [420.0, -60.0, 30.0])
    robot_r, robot_t, target_r, target_t = [], [], [], []
    for index in range(10):
        angle = (index % 6) * np.pi / 15
        base_to_gripper = _rt(
            cv2.Rodrigues(_AXES[index % 6] * angle)[0],
            [60.0 * math.sin(angle), 30.0 * math.cos(angle), 280.0 + 30.0 * index / 10],
        )
        target_to_camera = (
            np.linalg.inv(camera_to_base) @ np.linalg.inv(base_to_gripper) @ base_to_target
        )
        robot_r.append(base_to_gripper[:3, :3])
        robot_t.append(base_to_gripper[:3, 3:].copy())
        target_r.append(cv2.Rodrigues(target_to_camera[:3, :3])[0])
        target_t.append(target_to_camera[:3, 3:].copy())
    return robot_r, robot_t, target_r, target_t


def test_hand_eye_eye_in_hand_accepts_base_to_flange_input() -> None:
    known = _rt(cv2.Rodrigues(np.asarray([0.0, np.pi / 9, 0.0]))[0], [50.0, -30.0, 120.0])
    robot_r, robot_t, target_r, target_t = _eye_in_hand_views(known)
    # 同一组位姿改用 base_to_flange 方向输入。
    base_to_flange_r = [rotation.T for rotation in robot_r]
    base_to_flange_t = [-rotation.T @ translation for rotation, translation in zip(robot_r, robot_t, strict=True)]
    output = calibrate_hand_eye(
        HandEyeType.EYE_IN_HAND, "CALIB_HAND_EYE_TSAI",
        base_to_flange_r, base_to_flange_t, target_r, target_t,
        pose_convention="base_to_flange",
    )
    assert np.allclose(output.data["rotation"], known[:3, :3], atol=1e-5)
    assert np.allclose(output.data["translation"], known[:3, 3:], atol=1e-4)
    assert output.data["input_pose_convention"] == "base_to_flange"


def test_hand_eye_eye_to_hand_accepts_base_to_flange_input() -> None:
    camera_to_base = _rt(
        cv2.Rodrigues(np.asarray([0.0, np.pi / 12, 0.0]))[0],
        [-80.0, 40.0, 300.0],
    )
    robot_r, robot_t, target_r, target_t = _eye_to_hand_views(camera_to_base)
    output = calibrate_hand_eye(
        HandEyeType.EYE_TO_HAND, "CALIB_HAND_EYE_TSAI",
        robot_r, robot_t, target_r, target_t,
        pose_convention="base_to_flange",
    )
    assert np.allclose(output.data["rotation"], camera_to_base[:3, :3], atol=1e-5)
    assert np.allclose(output.data["translation"], camera_to_base[:3, 3:], atol=1e-4)
    assert output.data["input_pose_convention"] == "base_to_flange"


def test_hand_eye_rejects_unknown_pose_convention() -> None:
    known = _rt(np.eye(3), [0.0, 0.0, 0.0])
    robot_r, robot_t, target_r, target_t = _eye_in_hand_views(known)
    with pytest.raises(CalibrationError, match="位姿方向"):
        calibrate_hand_eye(
            HandEyeType.EYE_IN_HAND, "CALIB_HAND_EYE_TSAI",
            robot_r, robot_t, target_r, target_t,
            pose_convention="tool_to_user",
        )


def test_yaml_json_roundtrip(tmp_path) -> None:
    base = tmp_path / "result"
    write_yaml_json(base, {"matrix": np.eye(2), "name": "标定"})
    assert (base.with_suffix(".yaml")).exists()
    assert (base.with_suffix(".json")).exists()


def test_save_calibration(tmp_path) -> None:
    output = CalibrationOutput("nine_point", 0.0, {"homography": np.eye(3)})
    saved = save_calibration(output, tmp_path, {"unit": "mm"})
    assert saved.yaml_path is not None and saved.json_path is not None
    assert saved.yaml_path.exists() and saved.json_path.exists()


def test_save_calibration_omits_large_rectify_maps(tmp_path) -> None:
    """校正映射可由内参重算，不该把几十 MB 的映射表写进结果文件。"""
    output = CalibrationOutput(
        "mono",
        0.1,
        {
            "camera_matrix": np.eye(3),
            "rectify_maps": {"map1": np.zeros((4, 4)), "map2": np.zeros((4, 4))},
        },
    )
    saved = save_calibration(output, tmp_path, {})
    text = saved.yaml_path.read_text(encoding="utf-8")
    assert "map1" not in text
    assert "rectify_maps" in saved.data  # 内存结果仍保留，供去畸变预览使用
