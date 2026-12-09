from __future__ import annotations

import time

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from calibrate_tool.web.app import create_app
from calibrate_tool.web.users import USER_ID_HEADER


def _client(tmp_path) -> tuple[TestClient, dict[str, str], dict[str, str]]:
    client = TestClient(create_app(tmp_path))
    return (
        client,
        {USER_ID_HEADER: client.post("/api/users").json()["id"]},
        {USER_ID_HEADER: client.post("/api/users").json()["id"]},
    )


def _drain(client: TestClient, job_id: str, uid: str) -> dict:
    with client.websocket_connect(f"/ws/jobs/{job_id}?uid={uid}") as ws:
        while True:
            snapshot = ws.receive_json()
            if snapshot["status"] in ("done", "failed"):
                return snapshot


def test_job_runs_in_background_and_streams_progress_to_its_owner(tmp_path) -> None:
    """标定计算不阻塞服务：提交后通过 WebSocket 收进度，完成后拿结果；他人不可见。"""

    def slow_echo(payload: str, progress) -> dict:
        progress(0.5, "一半")
        time.sleep(0.05)
        return {"echo": payload}

    client, headers, other = _client(tmp_path)
    client.app.state.jobs.register("echo", slow_echo)
    created = client.post("/api/jobs", json={"kind": "echo", "payload": "hi"}, headers=headers)
    assert created.status_code == 202
    job = created.json()
    assert job["status"] in ("queued", "running")

    final = _drain(client, job["id"], headers[USER_ID_HEADER])
    assert final["status"] == "done"
    assert final["progress"] == 1.0
    assert final["result"] == {"echo": "hi"}

    snapshot = client.get(f"/api/jobs/{job['id']}", headers=headers).json()
    assert snapshot["status"] == "done"
    assert [item["id"] for item in client.get("/api/jobs", headers=headers).json()] == [job["id"]]
    assert client.get(f"/api/jobs/{job['id']}", headers=other).status_code == 403


def test_job_failure_reports_user_facing_error(tmp_path) -> None:
    def boom(payload, progress) -> None:
        raise RuntimeError("棋盘格未完整入镜，请让标定板全部进入画面后重试")

    client, headers, _other = _client(tmp_path)
    client.app.state.jobs.register("boom", boom)
    job = client.post("/api/jobs", json={"kind": "boom"}, headers=headers).json()
    final = _drain(client, job["id"], headers[USER_ID_HEADER])
    assert final["status"] == "failed"
    assert "完整入镜" in final["error"]


def test_unknown_job_kind_is_rejected_up_front(tmp_path) -> None:
    client, headers, _other = _client(tmp_path)
    response = client.post("/api/jobs", json={"kind": "nope"}, headers=headers)
    assert response.status_code == 400
    assert "nope" in response.json()["detail"]
