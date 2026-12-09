from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

from calibrate_tool.web.app import create_app
from calibrate_tool.web.users import USER_ID_HEADER


def _client(tmp_path: Path) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(create_app(tmp_path / "data"))
    return client, {USER_ID_HEADER: client.post("/api/users").json()["id"]}


def test_roots_depend_on_platform(tmp_path: Path) -> None:
    """Windows 列出存在的盘符，Linux 只有根目录。"""
    client, headers = _client(tmp_path)
    roots = client.get("/api/paths/roots", headers=headers).json()["roots"]
    if sys.platform == "win32":
        assert "C:\\" in roots
    else:
        assert roots == ["/"]


def test_list_directory_puts_subdirectories_first_and_flags_images(tmp_path: Path) -> None:
    target = tmp_path / "shoot"
    (target / "left").mkdir(parents=True)
    (target / "notes.txt").write_text("x", encoding="utf-8")
    (target / "frame_0001.bmp").write_bytes(b"BM")
    client, headers = _client(tmp_path)

    body = client.get("/api/paths/list", params={"path": str(target)}, headers=headers).json()
    assert body["path"] == str(target)
    assert body["parent"] == str(target.parent)
    assert [entry["name"] for entry in body["entries"]] == ["left", "frame_0001.bmp", "notes.txt"]
    left, frame, _notes = body["entries"]
    assert left["is_dir"] is True and left["is_image"] is False
    assert frame["is_dir"] is False and frame["is_image"] is True

    inside = client.get("/api/paths/list", params={"path": str(target / "left")}, headers=headers).json()
    assert inside["parent"] == str(target)


def test_list_directory_rejects_relative_or_missing_path(tmp_path: Path) -> None:
    client, headers = _client(tmp_path)
    assert client.get("/api/paths/list", params={"path": "relative/dir"}, headers=headers).status_code == 400
    missing = client.get("/api/paths/list", params={"path": str(tmp_path / "nope")}, headers=headers)
    assert missing.status_code == 404
