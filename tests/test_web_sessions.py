from __future__ import annotations

from fastapi.testclient import TestClient

from calibrate_tool.web.app import create_app
from calibrate_tool.web.users import USER_ID_HEADER


def _user(client: TestClient) -> dict[str, str]:
    return {USER_ID_HEADER: client.post("/api/users").json()["id"]}


def test_create_session_creates_raw_directory_under_user(tmp_path) -> None:
    """标定会话归属用户：数据落在 sessions/<user_id>/<session_id>/，拍照存 raw/。"""
    client = TestClient(create_app(tmp_path))
    headers = _user(client)
    response = client.post("/api/sessions", json={"title": "棋盘格 张氏"}, headers=headers)
    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "棋盘格 张氏"
    session_dir = tmp_path / "sessions" / headers[USER_ID_HEADER] / body["id"]
    assert (session_dir / "raw").is_dir()


def test_list_sessions_only_returns_own_sessions(tmp_path) -> None:
    """历史会话列表只显示本用户的会话，别人的不可见。"""
    client = TestClient(create_app(tmp_path))
    alice = _user(client)
    bob = _user(client)
    mine = client.post("/api/sessions", json={"title": "A 的会话"}, headers=alice).json()["id"]
    client.post("/api/sessions", json={"title": "B 的会话"}, headers=bob)

    listed = client.get("/api/sessions", headers=alice)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [mine]

    restarted = TestClient(create_app(tmp_path))
    assert [item["id"] for item in restarted.get("/api/sessions", headers=alice).json()] == [mine]


def test_other_users_session_is_invisible(tmp_path) -> None:
    """非归属者打开、改名、删除别人的会话都得到同一文案，不泄露归属者。"""
    client = TestClient(create_app(tmp_path))
    alice = _user(client)
    bob = _user(client)
    alice_session = client.post("/api/sessions", headers=alice).json()["id"]
    hidden = "会话不存在或无权访问"

    assert client.get(f"/api/sessions/{alice_session}", headers=bob).status_code == 403
    assert client.get(f"/api/sessions/{alice_session}", headers=bob).json()["detail"] == hidden
    assert client.get("/api/sessions/NOPE", headers=bob).json()["detail"] == hidden
    assert (
        client.patch(f"/api/sessions/{alice_session}", json={"title": "x"}, headers=bob).status_code
        == 403
    )
    assert client.delete(f"/api/sessions/{alice_session}", headers=bob).status_code == 403


def test_owner_can_load_rename_and_delete_session(tmp_path) -> None:
    client = TestClient(create_app(tmp_path))
    alice = _user(client)
    session_id = client.post("/api/sessions", json={"title": "旧名"}, headers=alice).json()["id"]
    session_dir = tmp_path / "sessions" / alice[USER_ID_HEADER] / session_id

    assert client.get(f"/api/sessions/{session_id}", headers=alice).json()["title"] == "旧名"
    renamed = client.patch(f"/api/sessions/{session_id}", json={"title": "新名"}, headers=alice)
    assert renamed.json()["title"] == "新名"

    assert client.delete(f"/api/sessions/{session_id}", headers=alice).status_code == 204
    assert not session_dir.exists()
    assert client.get("/api/sessions", headers=alice).json() == []
