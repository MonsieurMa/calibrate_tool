from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import yaml

from calibrate_tool.session import write_samples, write_yaml_json


def test_yaml_is_readable_by_opencv_filestorage(tmp_path: Path) -> None:
    base = tmp_path / "result"
    write_yaml_json(
        base,
        {
            "matrix": np.eye(3),
            "name": "张氏标定",
            "nested": {"values": np.asarray([1.0, 2.0])},
            "count": 3,
        },
    )
    storage = cv2.FileStorage(str(base.with_suffix(".yaml")), cv2.FILE_STORAGE_READ)
    try:
        assert storage.isOpened()
        assert np.allclose(storage.getNode("matrix").mat(), np.eye(3))
        assert storage.getNode("name").string() == "张氏标定"
        assert np.allclose(storage.getNode("nested").getNode("values").mat().ravel(), [1.0, 2.0])
        assert int(storage.getNode("count").real()) == 3
    finally:
        storage.release()


def test_yaml_json_stay_in_sync(tmp_path: Path) -> None:
    base = tmp_path / "result"
    write_yaml_json(base, {"matrix": np.eye(2), "name": "标定"})
    json_text = base.with_suffix(".json").read_text(encoding="utf-8")
    assert '"name": "标定"' in json_text


def test_write_samples_records_sample_metadata(tmp_path: Path) -> None:
    session = tmp_path / "session"
    session.mkdir()
    path = write_samples(
        session,
        [
            {
                "sample_id": "s1",
                "image_path": "raw/s1.bmp",
                "score": 0.5,
                "reprojection_error_px": 0.25,
            }
        ],
    )
    assert path == session / "samples.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data[0]["sample_id"] == "s1"
    assert data[0]["reprojection_error_px"] == 0.25
