from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from calibrate_tool.web.app import create_app
from calibrate_tool.web.users import USER_ID_HEADER


def test_upload_keeps_relative_paths_and_original_bytes(tmp_path: Path) -> None:
    """浏览器上传目录时保留相对路径，字节原样落到会话 uploads/，双目配对规则照常可用。"""
    client = TestClient(create_app(tmp_path / "data"))
    headers = {USER_ID_HEADER: client.post("/api/users").json()["id"]}
    other = {USER_ID_HEADER: client.post("/api/users").json()["id"]}
    session_id = client.post("/api/sessions", headers=headers).json()["id"]
    files = [
        ("files", ("left/left_0001.bmp", b"BM-left", "image/bmp")),
        ("files", ("right/right_0001.bmp", b"BM-right", "image/bmp")),
    ]

    response = client.post(f"/api/sessions/{session_id}/uploads", files=files, headers=headers)
    assert response.status_code == 201, response.text
    assert sorted(item["path"] for item in response.json()) == [
        "uploads/left/left_0001.bmp",
        "uploads/right/right_0001.bmp",
    ]
    session_dir = tmp_path / "data" / "sessions" / headers[USER_ID_HEADER] / session_id
    assert (session_dir / "uploads/left/left_0001.bmp").read_bytes() == b"BM-left"
    assert (session_dir / "uploads/right/right_0001.bmp").read_bytes() == b"BM-right"
    assert response.json()[0]["size"] == 7

    forbidden = client.post(f"/api/sessions/{session_id}/uploads", files=files, headers=other)
    assert forbidden.status_code == 403


def test_upload_rejects_path_traversal_without_writing_anything(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "data"))
    headers = {USER_ID_HEADER: client.post("/api/users").json()["id"]}
    session_id = client.post("/api/sessions", headers=headers).json()["id"]
    files = [
        ("files", ("ok.bmp", b"BM", "image/bmp")),
        ("files", ("../../evil.bmp", b"BM", "image/bmp")),
    ]

    response = client.post(f"/api/sessions/{session_id}/uploads", files=files, headers=headers)
    assert response.status_code == 400
    assert "evil.bmp" in response.json()["detail"]
    session_dir = tmp_path / "data" / "sessions" / headers[USER_ID_HEADER] / session_id
    assert not (session_dir / "uploads/ok.bmp").exists()  # 整批拒绝，不写一半
    assert not (tmp_path / "data" / "sessions" / headers[USER_ID_HEADER] / "evil.bmp").exists()
