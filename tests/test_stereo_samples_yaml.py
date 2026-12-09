from __future__ import annotations

import time

from fastapi.testclient import TestClient

from calibrate_tool.web.app import create_app
from calibrate_tool.web.users import USER_ID_HEADER


def _client(tmp_path):
    client = TestClient(create_app(tmp_path))
    headers = {USER_ID_HEADER: client.post("/api/users").json()["id"]}
    session_id = client.post("/api/sessions", headers=headers).json()["id"]
    return client, headers, session_id, f"/api/sessions/{session_id}"


def _run(client: TestClient, headers: dict, kind: str, payload: dict) -> dict:
    created = client.post("/api/jobs", json={"kind": kind, "payload": payload}, headers=headers)
    assert created.status_code == 202, created.text
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        snapshot = client.get(f"/api/jobs/{created.json()['id']}", headers=headers).json()
        if snapshot["status"] in ("done", "failed"):
            return snapshot
        time.sleep(0.05)
    raise AssertionError("任务超时")


def test_stereo_result_writes_samples_yaml_with_pairs_and_errors(tmp_path) -> None:
    """双目标定结果目录要有 samples.yaml：记录左右路径与每视图误差，与张氏一致可追溯。"""
    client, headers, session_id, base = _client(tmp_path)
    created = client.post(f"{base}/stereo/sample-data", json={"seed": 5, "pair_count": 4}, headers=headers)
    assert created.status_code == 201

    final = _run(client, headers, "stereo.calibrate", {"session_id": session_id})
    assert final["status"] == "done", final
    result_id = final["result"]["id"]

    samples_path = tmp_path / "sessions" / headers[USER_ID_HEADER] / session_id / "results" / result_id / "samples.yaml"
    assert samples_path.is_file()
    text = samples_path.read_text(encoding="utf-8")
    assert "left_0000.bmp" in text and "right_0000.bmp" in text
    assert "reprojection_error_px" in text
