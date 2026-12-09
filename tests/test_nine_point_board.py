from __future__ import annotations

import cv2
import numpy as np
import pytest

from calibrate_tool.models import BoardConfig, BoardKind, Detection
from calibrate_tool.nine_point import (
    default_lattice,
    draw_selected_points,
    grid_points,
    select_lattice,
)


def _detection(count: int) -> Detection:
    xy = np.arange(count * 2, dtype=np.float64).reshape(count, 2)
    return Detection(xy, np.zeros((count, 3), np.float32))


def test_grid_points_maps_chessboard_traversal_to_rows_and_cols() -> None:
    config = BoardConfig(kind=BoardKind.CHESSBOARD, rows=5, cols=8)
    points = grid_points(_detection(40), config)
    assert len(points) == 40
    assert (points[0].row, points[0].col) == (0, 0)
    assert (points[7].row, points[7].col) == (0, 7)
    assert (points[8].row, points[8].col) == (1, 0)


def test_grid_points_rejects_incomplete_grid() -> None:
    config = BoardConfig(kind=BoardKind.CHESSBOARD, rows=5, cols=8)
    with pytest.raises(ValueError, match="完整"):
        grid_points(_detection(39), config)


def test_grid_points_uses_charuco_ids_for_board_rows_and_cols() -> None:
    config = BoardConfig(kind=BoardKind.CHARUCO, rows=5, cols=7)
    detection = Detection(
        np.asarray([[10.0, 10.0], [20.0, 10.0], [10.0, 20.0]]),
        np.zeros((3, 3), np.float32),
        charuco_ids=np.asarray([[1], [0], [6]]),
    )
    points = grid_points(detection, config)
    # corners_x = cols - 1 = 6；id 0 -> (0,0)，id 1 -> (0,1)，id 6 -> (1,0)
    assert [(p.row, p.col) for p in points] == [(0, 0), (0, 1), (1, 0)]
    assert points[0].index == 0
    assert points[1].index == 1
    assert points[2].index == 6


def test_select_lattice_returns_three_by_three_in_row_major_order() -> None:
    config = BoardConfig(kind=BoardKind.CHESSBOARD, rows=5, cols=8)
    points = grid_points(_detection(40), config)
    selected = select_lattice(points, 3, 3, start_row=0, start_col=0, step_row=2, step_col=3)
    assert [(p.row, p.col) for p in selected] == [
        (0, 0), (0, 3), (0, 6),
        (2, 0), (2, 3), (2, 6),
        (4, 0), (4, 3), (4, 6),
    ]


def test_select_lattice_reports_missing_grid_point() -> None:
    config = BoardConfig(kind=BoardKind.CHESSBOARD, rows=4, cols=4)
    points = grid_points(_detection(16), config)
    with pytest.raises(ValueError, match="缺少"):
        select_lattice(points, 3, 3, start_row=0, start_col=0, step_row=3, step_col=3)


def test_default_lattice_spans_the_whole_board() -> None:
    config = BoardConfig(kind=BoardKind.CHESSBOARD, rows=5, cols=8)
    points = grid_points(_detection(40), config)
    selected = default_lattice(points)
    assert len(selected) == 9
    assert max(p.row for p in selected) == 4
    assert max(p.col for p in selected) == 6


def test_draw_selected_points_marks_numbers_without_mutating_input() -> None:
    frame = np.zeros((100, 100, 3), np.uint8)
    original = frame.copy()
    points = grid_points(_detection(16), BoardConfig(kind=BoardKind.CHESSBOARD, rows=4, cols=4))
    selected = select_lattice(points, 3, 3, 0, 0, 1, 1)
    overlay = draw_selected_points(frame, selected)
    assert overlay is not frame
    assert np.array_equal(frame, original)
    assert overlay.shape == frame.shape
    assert cv2.countNonZero(cv2.cvtColor(overlay, cv2.COLOR_BGR2GRAY)) > 0
