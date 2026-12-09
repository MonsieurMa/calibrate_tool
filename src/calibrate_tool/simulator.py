from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from .models import BoardConfig, BoardKind


def render_board(
    config: BoardConfig,
    width: int = 1280,
    height: int = 960,
    square_px: int = 72,
) -> np.ndarray:
    """生成一张用于模拟器和测试的标定板图像。"""
    frame = np.full((height, width, 3), 255, np.uint8)
    if config.kind == BoardKind.CHARUCO:
        dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, config.dictionary))
        marker_px = max(8, int(square_px * config.marker_size_mm / config.square_size_mm))
        board = cv2.aruco.CharucoBoard(
            (config.cols, config.rows),
            float(square_px),
            float(marker_px),
            dictionary,
        )
        board_width = max(1, int(config.cols * square_px))
        board_height = max(1, int(config.rows * square_px))
        board_image = board.generateImage((board_width, board_height))
        x0 = (width - board_width) // 2
        y0 = (height - board_height) // 2
        frame[y0:y0 + board_height, x0:x0 + board_width] = cv2.cvtColor(
            board_image, cv2.COLOR_GRAY2BGR
        )
        return frame

    board_width = int((config.cols + 1) * square_px)
    board_height = int((config.rows + 1) * square_px)
    x0 = (width - board_width) // 2
    y0 = (height - board_height) // 2
    if config.kind == BoardKind.CHESSBOARD:
        for row in range(config.rows + 1):
            for col in range(config.cols + 1):
                if (row + col) % 2 == 0:
                    x = x0 + col * square_px
                    y = y0 + row * square_px
                    cv2.rectangle(
                        frame,
                        (x, y),
                        (x + square_px - 1, y + square_px - 1),
                        (0, 0, 0),
                        cv2.FILLED,
                    )
        return frame

    # 圆点标定板：以行/列网格中心作为圆心。
    radius = max(4, int(square_px * 0.28))
    for row in range(config.rows):
        for col in range(config.cols):
            x = x0 + int((col + 0.5) * square_px)
            y = y0 + int((row + 0.5) * square_px)
            if config.asymmetric and row % 2:
                x += square_px // 2
            cv2.circle(frame, (x, y), radius, (0, 0, 0), -1, cv2.LINE_AA)
    return frame


@dataclass(slots=True)
class SimulatedCamera:
    """应用层模拟相机。

    它实现与 GenICamCamera 相同的 ``isOpened/read/release`` 最小接口，
    用于无真实硬件时验证预览、检测、采样和标定流程；不替代 GenTL 协议测试。
    """

    board_config: BoardConfig
    width: int = 1280
    height: int = 960
    square_px: int = 72
    frame_index: int = 0
    _open: bool = True

    def isOpened(self) -> bool:
        return self._open

    def read(self) -> tuple[bool, np.ndarray | None]:
        if not self._open:
            return False, None
        base = render_board(self.board_config, self.width, self.height, self.square_px)
        angle = math.sin(self.frame_index * 0.7) * 2.5
        scale = 0.92 + 0.06 * (0.5 + 0.5 * math.cos(self.frame_index * 0.9))
        tx = math.sin(self.frame_index * 1.3) * 28
        ty = math.cos(self.frame_index * 1.1) * 22
        matrix = cv2.getRotationMatrix2D(
            (self.width / 2.0, self.height / 2.0), angle, scale
        )
        matrix[0, 2] += tx
        matrix[1, 2] += ty
        frame = cv2.warpAffine(
            base,
            matrix,
            (self.width, self.height),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(255, 255, 255),
        )
        self.frame_index += 1
        return True, frame

    def release(self) -> None:
        self._open = False
