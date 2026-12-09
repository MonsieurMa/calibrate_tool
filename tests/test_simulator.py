from __future__ import annotations

from pathlib import Path

import pytest

from calibrate_tool.genicam_camera import GenICamCamera, list_genicam_devices
from calibrate_tool.boards import detect_board
from calibrate_tool.calibration import calibrate_mono
from calibrate_tool.models import DistortionModel
from calibrate_tool.models import BoardConfig, BoardKind
from calibrate_tool.simulator import SimulatedCamera


def test_simulated_camera_generates_detectable_board() -> None:
    camera = SimulatedCamera(
        BoardConfig(kind=BoardKind.CHESSBOARD, rows=5, cols=8, square_size_mm=20.0)
    )
    assert camera.isOpened()
    ok, frame = camera.read()
    assert ok
    assert frame is not None
    assert frame.shape[0] > 0 and frame.shape[1] > 0
    camera.release()


def test_viky_genicam_simulator_is_discoverable_and_readable() -> None:
    cti = Path(".venv/Lib/site-packages/genicam/viky.cti").resolve()
    if not cti.exists():
        pytest.skip("当前环境没有 genicam 自带的 viky.cti")
    devices = list_genicam_devices([cti])
    assert devices
    camera = GenICamCamera([cti], 0)
    try:
        assert camera.isOpened()
        ok, frame = camera.read()
        assert ok
        assert frame is not None
    finally:
        camera.release()


def test_simulated_camera_supports_mono_calibration() -> None:
    config = BoardConfig(kind=BoardKind.CHESSBOARD, rows=5, cols=8, square_size_mm=20.0)
    camera = SimulatedCamera(config)
    object_points = []
    image_points = []
    frame_size = None
    for _ in range(12):
        ok, frame = camera.read()
        assert ok and frame is not None
        frame_size = (frame.shape[1], frame.shape[0])
        result = detect_board(frame, config)
        assert result.ok and result.detection is not None
        object_points.append(result.detection.object_points)
        image_points.append(result.detection.image_points)
    output = calibrate_mono(object_points, image_points, frame_size, DistortionModel.STANDARD_5)
    assert output.rms < 1.0
