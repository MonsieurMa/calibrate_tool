from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


CTI_DIR_ENV = "CALIBRATE_TOOL_CTI_DIR"


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def portable_data_root() -> Path:
    """exe/脚本目录优先；权限不足时回退到标准应用数据目录。"""
    if _is_frozen():
        base = Path(sys.executable).resolve().parent
    else:
        source = Path(__file__).resolve()
        project_marker = source.parents[2] / "pyproject.toml"
        base = source.parents[2] if project_marker.exists() else Path.cwd()
    candidates = [base / "calibrate_tool_data"]
    if not _is_frozen():
        candidates.append(Path.cwd() / "calibrate_tool_data")
    candidate = candidates[0]
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        probe = candidate / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return candidate
    except OSError:
        pass
    if sys.platform == "win32":
        root = Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming"))
        return root / "calibrate-tool"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "calibrate-tool"


def cti_search_dirs() -> list[Path]:
    """CTI producer 的搜索目录，按优先级排列。

    - 环境变量 ``CALIBRATE_TOOL_CTI_DIR``（部署时统一覆盖）
    - exe 同目录 ``cti/``（现场替换厂商 CTI，无需重新打包）
    - PyInstaller 打包进去的 ``_internal/cti/``
    - 源码运行时的项目 ``cti/`` 与当前工作目录 ``cti/``
    """
    directories: list[Path] = []
    override = os.environ.get(CTI_DIR_ENV)
    if override:
        directories.append(Path(override))
    if _is_frozen():
        directories.append(Path(sys.executable).resolve().parent / "cti")
        bundle_root = getattr(sys, "_MEIPASS", None)
        if bundle_root:
            directories.append(Path(bundle_root) / "cti")
    else:
        project_root = Path(__file__).resolve().parents[2]
        if (project_root / "pyproject.toml").exists():
            directories.append(project_root / "cti")
        directories.append(Path.cwd() / "cti")
    return directories


def find_cti_files(directory: Path | str | None) -> list[Path]:
    """返回目录下的 GenTL producer（``*.cti``），目录不存在时返回空列表。"""
    if directory is None:
        return []
    root = Path(directory)
    if not root.is_dir():
        return []
    return sorted(root.glob("*.cti"))


def default_cti_dir() -> Path:
    """第一个包含 CTI 的搜索目录；都没有时返回首选目录，便于界面提示。"""
    candidates = cti_search_dirs()
    for directory in candidates:
        if find_cti_files(directory):
            return directory
    return candidates[0]


def parse_cti_dirs(text: str) -> list[Path]:
    """解析界面输入的 CTI 目录：支持 ``;`` 分隔多个厂商目录。"""
    directories: list[Path] = []
    for item in text.replace("\n", ";").split(";"):
        stripped = item.strip().strip('"')
        if stripped:
            directories.append(Path(stripped))
    return directories


def collect_cti_files(directories: Iterable[Path | str]) -> list[Path]:
    """收集多个目录下的 CTI，并按绝对路径去重。"""
    collected: list[Path] = []
    seen: set[str] = set()
    for directory in directories:
        for path in find_cti_files(directory):
            key = str(path.resolve()).lower()
            if key not in seen:
                seen.add(key)
                collected.append(path)
    return collected


@dataclass(slots=True)
class AppConfig:
    data_root: Path
    max_mono_samples: int = 30
    min_mono_samples: int = 6
    rms_warning_px: float = 0.5
    min_board_area_ratio: float = 0.08

    @property
    def sessions_dir(self) -> Path:
        return self.data_root / "sessions"

    @property
    def logs_dir(self) -> Path:
        return self.data_root / "logs"

    @property
    def config_dir(self) -> Path:
        return self.data_root / "config"


def default_config(data_root: Path | None = None) -> AppConfig:
    return AppConfig(data_root=data_root or portable_data_root())
