from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Any

import numpy as np


class BoardKind(str, Enum):
    CHESSBOARD = "chessboard"
    CIRCLES = "circles"
    CHARUCO = "charuco"


class DistortionModel(str, Enum):
    RADIAL_2 = "radial_2"
    RADIAL_3 = "radial_3"
    STANDARD_5 = "standard_5"
    RATIONAL_8 = "rational_8"
    FISHEYE = "fisheye"


def as_distortion_model(value: DistortionModel | str) -> DistortionModel:
    """Qt 的 QVariant 会把 str 枚举降级成 str，这里统一还原成枚举。"""
    return value if isinstance(value, DistortionModel) else DistortionModel(value)


class HandEyeType(str, Enum):
    EYE_IN_HAND = "eye_in_hand"
    EYE_TO_HAND = "eye_to_hand"


@dataclass(slots=True)
class BoardConfig:
    kind: BoardKind = BoardKind.CHESSBOARD
    rows: int = 6
    cols: int = 9
    square_size_mm: float = 20.0
    marker_size_mm: float = 12.0
    dictionary: str = "DICT_5X5_250"
    asymmetric: bool = False
    charuco_min_markers: int = 6
    charuco_min_corners: int = 8
    charuco_min_marker_id: int = 0
    charuco_origin_black: bool = True
    circle_black: bool = True

    def __post_init__(self) -> None:
        # Qt 的 QVariant 会把 str 枚举降级成 str，统一在构造时还原。
        if not isinstance(self.kind, BoardKind):
            self.kind = BoardKind(self.kind)

    @classmethod
    def from_any(cls, value: dict[str, Any] | BoardConfig | None) -> BoardConfig:
        if value is None:
            return cls()
        if isinstance(value, cls):
            return value
        data = dict(value)
        data["kind"] = BoardKind(data.get("kind", BoardKind.CHESSBOARD.value))
        return cls(**data)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["kind"] = self.kind.value
        return data


@dataclass(slots=True)
class Detection:
    image_points: np.ndarray
    object_points: np.ndarray
    marker_ids: np.ndarray | None = None
    charuco_ids: np.ndarray | None = None
    complete_grid: bool = True

    @property
    def point_count(self) -> int:
        return int(len(self.image_points))

    def spread_ratio(self, frame_size: tuple[int, int]) -> float:
        if self.point_count < 2:
            return 0.0
        xs = self.image_points[:, 0]
        ys = self.image_points[:, 1]
        width, height = frame_size
        return float(((xs.max() - xs.min()) / width + (ys.max() - ys.min()) / height) / 2)


@dataclass(slots=True)
class Sample:
    sample_id: str
    image_path: str
    created_at: str
    sharpness: float
    area_ratio: float
    spread: float
    score: float
    accepted: bool = False
    rejection_reason: str | None = None
    board_config: BoardConfig = field(default_factory=BoardConfig)
    frame_size: list[int] = field(default_factory=list)
    dtype: str = ""
    backend: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def to_plain(value: Any) -> Any:
    """把 numpy/dataclass/Path/Enum 转换成 YAML/JSON 可写结构。"""
    if is_dataclass(value):
        return to_plain(asdict(value))
    if isinstance(value, dict):
        return {to_plain(key): to_plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_plain(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    return value
