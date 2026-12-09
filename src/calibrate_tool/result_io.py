from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__
from .calibration import CalibrationOutput
from .session import write_yaml_json

# 校正映射表可达几十 MB，且可由内参/畸变重新计算，不写入结果文件。
TRANSIENT_RESULT_KEYS = frozenset(
    {"rectify_maps", "left_rectify_maps", "right_rectify_maps"}
)


def calibration_payload(output: CalibrationOutput, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": 1,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "tool_version": __version__,
        "calibration_type": output.calibration_type,
        "reprojection_error": output.rms,
    }
    if extra:
        data.update(extra)
    data.update(
        {key: value for key, value in output.data.items() if key not in TRANSIENT_RESULT_KEYS}
    )
    if TRANSIENT_RESULT_KEYS & output.data.keys():
        data["rectify_maps_persisted"] = False
    return data


def save_calibration(
    output: CalibrationOutput,
    session_dir: Path,
    extra: dict[str, Any] | None = None,
) -> CalibrationOutput:
    payload = calibration_payload(output, extra)
    base = session_dir / output.calibration_type
    yaml_path, json_path = write_yaml_json(base, payload)
    output.yaml_path = yaml_path
    output.json_path = json_path
    output.data = {**output.data, **{k: v for k, v in payload.items() if k not in output.data}}
    return output
