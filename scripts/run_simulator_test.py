#!/usr/bin/env python3
"""运行无硬件模拟器：生成标定板、检测、张氏标定并保存结果。"""

from __future__ import annotations

import argparse
from pathlib import Path

from calibrate_tool.boards import detect_board
from calibrate_tool.calibration import calibrate_mono
from calibrate_tool.config import default_config
from calibrate_tool.models import BoardConfig, BoardKind, DistortionModel
from calibrate_tool.result_io import save_calibration
from calibrate_tool.session import create_session
from calibrate_tool.simulator import SimulatedCamera


def main() -> int:
    parser = argparse.ArgumentParser(description="运行标定工具模拟器测试")
    parser.add_argument(
        "--board",
        choices=[item.value for item in BoardKind],
        default=BoardKind.CHESSBOARD.value,
    )
    parser.add_argument("--frames", type=int, default=12)
    parser.add_argument("--output", help="会话输出目录；默认使用 calibrate_tool_data/sessions")
    args = parser.parse_args()

    if args.board == BoardKind.CHARUCO.value:
        config = BoardConfig(
            kind=BoardKind.CHARUCO,
            rows=5,
            cols=7,
            square_size_mm=20.0,
            marker_size_mm=12.0,
        )
    elif args.board == BoardKind.CIRCLES.value:
        config = BoardConfig(
            kind=BoardKind.CIRCLES,
            rows=4,
            cols=11,
            square_size_mm=20.0,
        )
    else:
        config = BoardConfig(
            kind=BoardKind.CHESSBOARD,
            rows=5,
            cols=8,
            square_size_mm=20.0,
        )

    camera = SimulatedCamera(config)
    object_points = []
    image_points = []
    frame_size = None
    for index in range(args.frames):
        ok, frame = camera.read()
        if not ok or frame is None:
            raise RuntimeError(f"模拟相机第 {index} 帧读取失败")
        frame_size = (frame.shape[1], frame.shape[0])
        result = detect_board(frame, config)
        if not result.ok or result.detection is None:
            raise RuntimeError(f"模拟相机第 {index} 帧未检测到标定板：{result.message}")
        object_points.append(result.detection.object_points)
        image_points.append(result.detection.image_points)

    output = calibrate_mono(
        object_points,
        image_points,
        frame_size,
        DistortionModel.STANDARD_5,
    )
    output_root = Path(args.output) if args.output else default_config().sessions_dir
    session = create_session(output_root, f"simulator-{args.board}")
    save_calibration(output, session, {"board_config": config.to_dict()})
    print(f"board={args.board}")
    print(f"frames={args.frames}")
    print(f"rms={output.rms:.6f}")
    print(f"yaml={output.yaml_path}")
    print(f"json={output.json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
