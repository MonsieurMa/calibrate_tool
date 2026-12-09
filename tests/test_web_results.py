from __future__ import annotations

import time

from fastapi.testclient import TestClient

from calibrate_tool.calibration import CalibrationOutput
from calibrate_tool.web.app import create_app
from calibrate_tool.web.users import USER_ID_HEADER


def _wait_job(client: TestClient, headers: dict, job_id: str) -> dict:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        snapshot = client.get(f"/api/jobs/{job_id}", headers=headers).json()
        if snapshot["status"] in ("done", "failed"):
            return snapshot
        time.sleep(0.05)
    raise AssertionError("任务超时")


def _client(tmp_path):
    client = TestClient(create_app(tmp_path))
    headers = {USER_ID_HEADER: client.post("/api/users").json()["id"]}
    other = {USER_ID_HEADER: client.post("/api/users").json()["id"]}
    session_id = client.post("/api/sessions", headers=headers).json()["id"]
    return client, headers, other, session_id


def test_result_store_saves_lists_loads_and_isolates_by_session_owner(tmp_path) -> None:
    """结果库是“结果引用”的唯一通道：按会话隔离、他人不可见、可按模块过滤、能读回数据。"""
    client, headers, other, session_id = _client(tmp_path)
    store = client.app.state.results
    user = client.app.state.user_store.get(headers[USER_ID_HEADER])
    output = CalibrationOutput(
        "mono", 0.21, {"camera_matrix": [[800.0, 0, 640], [0, 800.0, 480], [0, 0, 1]], "distortion_coefficients": [-0.2, 0.1, 0, 0, 0]}
    )

    meta = store.save(user, session_id, module="mono", kind="mono", output=output, extra={"distortion_model": "standard_5"}, title="棋盘格 #1")
    assert meta["module"] == "mono" and meta["summary"]["rms"] == 0.21

    listed = client.get(f"/api/sessions/{session_id}/results", headers=headers).json()
    assert [item["id"] for item in listed] == [meta["id"]]
    assert client.get(f"/api/sessions/{session_id}/results?module=stereo", headers=headers).json() == []

    loaded = client.get(f"/api/sessions/{session_id}/results/{meta['id']}", headers=headers).json()
    assert loaded["meta"]["title"] == "棋盘格 #1"
    assert loaded["data"]["camera_matrix"][0][0] == 800.0
    assert loaded["data"]["distortion_model"] == "standard_5"
    assert client.get(f"/api/sessions/{session_id}/results/{meta['id']}", headers=other).status_code == 403

    intrinsics = client.app.state.results.read_intrinsics(loaded["data"])
    assert intrinsics[0][0][0] == 800.0 and intrinsics[1][0] == -0.2

    assert client.delete(f"/api/sessions/{session_id}/results/{meta['id']}", headers=headers).status_code == 204
    assert client.get(f"/api/sessions/{session_id}/results", headers=headers).json() == []
