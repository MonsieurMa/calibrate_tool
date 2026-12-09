from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .models import BoardConfig, BoardKind, Detection


@dataclass(slots=True)
class GridPoint:
    """标定板上的一个可观测点。"""

    index: int
    row: int
    col: int
    xy: tuple[float, float]


def grid_points(detection: Detection, config: BoardConfig) -> list[GridPoint]:
    """把检测结果整理成带板内行列索引的点列表。

    OpenCV 的角点/圆心输出是行主序的网格遍历，但起始角可能是四个角中的任意一个
    （取决于标定板在图像中的朝向）。这里只保证行列关系与检测顺序一致，
    每个点的物理身份由界面上的编号标注来确认。
    """
    xy = np.asarray(detection.image_points, np.float64).reshape(-1, 2)
    if config.kind == BoardKind.CHARUCO:
        if detection.charuco_ids is None:
            raise ValueError("ChArUco 检测结果缺少角点 id")
        corners_x = max(1, config.cols - 1)
        entries: list[GridPoint] = []
        for point, marker_id in zip(xy, np.asarray(detection.charuco_ids).ravel(), strict=True):
            identifier = int(marker_id)
            entries.append(
                GridPoint(identifier, identifier // corners_x, identifier % corners_x, (float(point[0]), float(point[1])))
            )
        entries.sort(key=lambda item: (item.row, item.col))
        return entries
    expected = config.rows * config.cols
    if len(xy) != expected:
        raise ValueError(
            f"检测结果不是完整网格：期望 {expected} 点，实际 {len(xy)} 点；"
            "请让标定板完整入镜后再取点"
        )
    return [
        GridPoint(index, index // config.cols, index % config.cols, (float(point[0]), float(point[1])))
        for index, point in enumerate(xy)
    ]


def select_lattice(
    points: list[GridPoint],
    rows: int = 3,
    cols: int = 3,
    start_row: int = 0,
    start_col: int = 0,
    step_row: int = 1,
    step_col: int = 1,
) -> list[GridPoint]:
    """按行主序取出 rows×cols 的子格点。"""
    if rows < 1 or cols < 1:
        raise ValueError("取点行数/列数必须大于 0")
    lookup = {(point.row, point.col): point for point in points}
    selected: list[GridPoint] = []
    for row in range(rows):
        for col in range(cols):
            key = (start_row + row * step_row, start_col + col * step_col)
            if key not in lookup:
                raise ValueError(
                    f"网格中缺少点（行 {key[0]}，列 {key[1]}）；请调整起始行/列或步长"
                )
            selected.append(lookup[key])
    return selected


def default_lattice(points: list[GridPoint], rows: int = 3, cols: int = 3) -> list[GridPoint]:
    """默认取法：覆盖整块标定板的 rows×cols 均匀子格。"""
    max_row = max(point.row for point in points)
    max_col = max(point.col for point in points)
    step_row = max(1, max_row // (rows - 1)) if rows > 1 else 1
    step_col = max(1, max_col // (cols - 1)) if cols > 1 else 1
    return select_lattice(points, rows, cols, 0, 0, step_row, step_col)


def draw_selected_points(frame: np.ndarray, selected: list[GridPoint]) -> np.ndarray:
    """在图像副本上标出选中的点，编号从 1 开始，便于对照平台坐标。"""
    overlay = frame.copy()
    if overlay.ndim == 2:
        overlay = cv2.cvtColor(overlay, cv2.COLOR_GRAY2BGR)
    for order, point in enumerate(selected, start=1):
        center = (int(round(point.xy[0])), int(round(point.xy[1])))
        cv2.circle(overlay, center, 6, (0, 0, 255), -1, cv2.LINE_AA)
        cv2.circle(overlay, center, 12, (0, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(
            overlay,
            str(order),
            (center[0] + 14, center[1] - 10),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (0, 0, 255),
            2,
            cv2.LINE_AA,
        )
    return overlay
