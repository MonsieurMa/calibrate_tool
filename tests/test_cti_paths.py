from __future__ import annotations

import sys
from pathlib import Path

import pytest

from calibrate_tool.config import (
    default_cti_dir,
    find_cti_files,
    collect_cti_files,
    parse_cti_dirs,
)


def test_find_cti_files_returns_sorted_producers(tmp_path: Path) -> None:
    (tmp_path / "b.cti").write_bytes(b"")
    (tmp_path / "a.cti").write_bytes(b"")
    (tmp_path / "readme.txt").write_text("x", encoding="utf-8")
    assert [path.name for path in find_cti_files(tmp_path)] == ["a.cti", "b.cti"]


def test_find_cti_files_tolerates_missing_directory(tmp_path: Path) -> None:
    assert find_cti_files(tmp_path / "missing") == []


def test_collect_cti_files_deduplicates_overlapping_directories(tmp_path: Path) -> None:
    producer = tmp_path / "vendor.cti"
    producer.write_bytes(b"")
    assert collect_cti_files([tmp_path, tmp_path]) == [producer]


def test_parse_cti_dirs_accepts_semicolon_separated_paths(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert parse_cti_dirs(f"{tmp_path / 'a'};{tmp_path / 'b'}") == [
        tmp_path / "a",
        tmp_path / "b",
    ]


def test_default_cti_dir_honours_environment_override(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "vendor.cti").write_bytes(b"")
    monkeypatch.setenv("CALIBRATE_TOOL_CTI_DIR", str(tmp_path))
    assert default_cti_dir() == tmp_path


def _freeze_into(tmp_path: Path, monkeypatch) -> Path:
    """模拟 PyInstaller one-dir 布局：exe 目录 + _internal/cti。"""
    app_dir = tmp_path / "dist" / "CalibrateTool"
    internal = app_dir / "_internal"
    (internal / "cti").mkdir(parents=True)
    (internal / "cti" / "producer.cti").write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(app_dir / "CalibrateTool.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(internal), raising=False)
    monkeypatch.delenv("CALIBRATE_TOOL_CTI_DIR", raising=False)
    return app_dir


def test_default_cti_dir_finds_cti_bundled_in_executable_directory(tmp_path: Path, monkeypatch) -> None:
    app_dir = _freeze_into(tmp_path, monkeypatch)
    assert default_cti_dir() == app_dir / "_internal" / "cti"
    assert find_cti_files(default_cti_dir())


def test_default_cti_dir_prefers_user_managed_cti_next_to_exe(tmp_path: Path, monkeypatch) -> None:
    app_dir = _freeze_into(tmp_path, monkeypatch)
    (app_dir / "cti").mkdir()
    (app_dir / "cti" / "other-vendor.cti").write_bytes(b"")
    assert default_cti_dir() == app_dir / "cti"


def test_default_cti_dir_falls_back_to_first_candidate(tmp_path: Path, monkeypatch) -> None:
    app_dir = _freeze_into(tmp_path, monkeypatch)
    for cti in (app_dir / "_internal" / "cti").glob("*.cti"):
        cti.unlink()
    assert default_cti_dir() == app_dir / "cti"
    assert find_cti_files(default_cti_dir()) == []
