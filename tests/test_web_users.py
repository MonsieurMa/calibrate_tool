from __future__ import annotations

import re

from fastapi.testclient import TestClient

from calibrate_tool.web.app import create_app
from calibrate_tool.web.users import USER_ID_HEADER, format_user_id

USER_ID_PATTERN = re.compile(r"[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{8}")


def test_register_user_returns_readable_id_and_default_nickname(tmp_path) -> None:
    """用户首次访问自动注册：得到 8 位易读 ID（去掉 0/O/1/I）和默认昵称。"""
    client = TestClient(create_app(tmp_path))
    response = client.post("/api/users")
    assert response.status_code == 201
    body = response.json()
    assert USER_ID_PATTERN.fullmatch(body["id"])
    assert body["nickname"]


def test_me_requires_known_user_id(tmp_path) -> None:
    """没带用户 ID 或 ID 不存在都不能进入用户上下文。"""
    client = TestClient(create_app(tmp_path))
    assert client.get("/api/users/me").status_code == 401
    assert client.get("/api/users/me", headers={USER_ID_HEADER: "ZZZZZZZZ"}).status_code == 401


def test_me_returns_registered_user(tmp_path) -> None:
    client = TestClient(create_app(tmp_path))
    user = client.post("/api/users").json()
    response = client.get("/api/users/me", headers={USER_ID_HEADER: user["id"]})
    assert response.status_code == 200
    assert response.json() == user


def test_rename_nickname_persists_across_app_restart(tmp_path) -> None:
    """昵称首次可改，且服务重启后仍在——用户 ID 是跨设备找回会话的凭证。"""
    client = TestClient(create_app(tmp_path))
    user = client.post("/api/users").json()
    headers = {USER_ID_HEADER: user["id"]}
    renamed = client.patch("/api/users/me", json={"nickname": "灰狼"}, headers=headers)
    assert renamed.status_code == 200
    assert renamed.json()["nickname"] == "灰狼"

    restarted = TestClient(create_app(tmp_path))
    assert restarted.get("/api/users/me", headers=headers).json()["nickname"] == "灰狼"


def test_format_user_id_groups_for_display() -> None:
    assert format_user_id("7QK2X9MF") == "7QK2-X9MF"
