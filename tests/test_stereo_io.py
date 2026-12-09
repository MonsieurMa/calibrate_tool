from __future__ import annotations

from pathlib import Path

import pytest

from calibrate_tool.stereo_io import paired_stereo_files


def _touch(root: Path, *names: str) -> None:
    for name in names:
        (root / name).write_bytes(b"img")


def test_paired_stereo_files_matches_numbers(tmp_path: Path) -> None:
    _touch(
        tmp_path,
        "left_0002.bmp",
        "left_0001.bmp",
        "right_0001.bmp",
        "right_0002.bmp",
        "left_notes.txt",
        "right_0001.bmp.bak",
    )
    left, right = paired_stereo_files(tmp_path)
    assert [path.name for path in left] == ["left_0001.bmp", "left_0002.bmp"]
    assert [path.name for path in right] == ["right_0001.bmp", "right_0002.bmp"]


def test_paired_stereo_files_rejects_mismatched_numbers(tmp_path: Path) -> None:
    _touch(tmp_path, "left_0001.bmp", "left_0002.bmp", "right_0001.bmp", "right_0003.bmp")
    with pytest.raises(RuntimeError, match="编号"):
        paired_stereo_files(tmp_path)


def test_paired_stereo_files_rejects_duplicate_numbers(tmp_path: Path) -> None:
    _touch(tmp_path, "left_0001.bmp", "left_0001.png", "right_0001.bmp")
    with pytest.raises(RuntimeError, match="重复"):
        paired_stereo_files(tmp_path)


def test_paired_stereo_files_rejects_empty_folder(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="为空"):
        paired_stereo_files(tmp_path)
