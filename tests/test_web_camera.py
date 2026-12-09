from __future__ import annotations

import json
import os
import numpy as np
import cv2
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from calibrate_tool.web.app import create_app
from calibrate_tool.models import BoardConfig, BoardKind
from calibrate_tool.simulator import render_board
from calibrate_tool.web.preview_protocol import decode_preview_message, encode_preview_message
from calibrate_tool.web.users import USER_ID_HEADER


class _FakeCamera:
    """硬件边界替身：实现 read/release 最小接口。"""

    def __init__(self, frame: np.ndarray | None = None) -> None:
        self.frame = frame if frame is not None else np.zeros((96, 128, 3), np.uint8)
        self.released = False

    def read(self):
        return not self.released, None if self.released else self.frame.copy()

    def release(self) -> None:
        self.released = True


def _user(client: TestClient, nickname: str | None = None) -> dict[str, str]:
    user = client.post("/api/users").json()
    headers = {USER_ID_HEADER: user["id"]}
    if nickname:
        client.patch("/api/users/me", json={"nickname": nickname}, headers=headers)
    return headers


def test_camera_lease_is_exclusive_and_reports_holder(tmp_path) -> None:
    """同一时刻只有一个用户能占用相机；其他人得到“相机被某某占用”并可重试。"""
    opened: list[object] = []

    def opener(device, board_config):
        camera = _FakeCamera()
        opened.append(camera)
        return camera

    client = TestClient(create_app(tmp_path, device_opener=opener))
    alice = _user(client, "灰狼")
    bob = _user(client, "白狐")

    assert client.post("/api/camera/lease", json={"kind": "opencv", "index": 0}, headers=alice).status_code == 200
    busy = client.post("/api/camera/lease", json={"kind": "opencv", "index": 0}, headers=bob)
    assert busy.status_code == 409
    assert busy.json() == {"detail": "相机被 灰狼 占用，请稍后重试", "occupied_by": "灰狼"}
    assert len(opened) == 1

    status = client.get("/api/camera", headers=bob).json()
    assert status["leased_by"] == "灰狼"

    assert client.delete("/api/camera/lease", headers=bob).status_code == 409
    assert client.delete("/api/camera/lease", headers=alice).status_code == 204
    assert opened[0].released
    assert client.post("/api/camera/lease", json={"kind": "opencv", "index": 0}, headers=bob).status_code == 200


def test_capture_writes_full_resolution_raw_bmp_into_holders_session(tmp_path) -> None:
    """拍照取的是全分辨率原始帧（不是预览帧），以 BMP 存入占用者自己的会话；非占用者不能拍。"""
    frame = np.full((120, 160, 3), 200, np.uint8)
    client = TestClient(create_app(tmp_path, device_opener=lambda device, board: _FakeCamera(frame)))
    alice = _user(client, "灰狼")
    bob = _user(client)
    session_id = client.post("/api/sessions", headers=alice).json()["id"]

    idle = client.post("/api/camera/capture", json={"session_id": session_id}, headers=alice)
    assert idle.status_code == 409
    assert "未占用相机" in idle.json()["detail"]

    client.post("/api/camera/lease", json={"kind": "opencv", "index": 0}, headers=alice)
    captured = client.post("/api/camera/capture", json={"session_id": session_id}, headers=alice)
    assert captured.status_code == 200, captured.text
    info = captured.json()
    raw_path = tmp_path / "sessions" / alice[USER_ID_HEADER] / session_id / info["path"]
    image = cv2.imread(str(raw_path), cv2.IMREAD_UNCHANGED)
    assert image.shape == (120, 160, 3)
    assert info["compression"] == "none"
    assert info["dtype"] == "uint8"
    assert info["detection"]["ok"] is False  # 纯灰图没有标定板，但帧本身可用

    bob_session = client.post("/api/sessions", headers=bob).json()["id"]
    forbidden = client.post("/api/camera/capture", json={"session_id": bob_session}, headers=bob)
    assert forbidden.status_code == 409
    assert "灰狼" in forbidden.json()["detail"]


def test_lease_expires_without_heartbeat(tmp_path) -> None:
    """占用方断线后不再心跳，超过 TTL 自动向其他人释放；持续心跳则一直持有。"""
    now = [1000.0]
    client = TestClient(create_app(tmp_path, device_opener=lambda d, b: _FakeCamera(), clock=lambda: now[0]))
    alice = _user(client, "灰狼")
    bob = _user(client, "白狐")
    lease = {"kind": "opencv", "index": 0}
    client.post("/api/camera/lease", json=lease, headers=alice)

    now[0] += 9.0
    assert client.post("/api/camera/heartbeat", headers=alice).status_code == 204
    now[0] += 2.0
    assert client.post("/api/camera/lease", json=lease, headers=bob).status_code == 409

    now[0] += 11.0  # 再无心跳
    assert client.post("/api/camera/lease", json=lease, headers=bob).status_code == 200
    assert client.get("/api/camera", headers=alice).json()["leased_by"] == "白狐"


def test_capture_reports_detected_board_at_full_resolution(tmp_path) -> None:
    """拍照结果携带原始分辨率坐标的标定板检测结果，九点标定据此自动取点。"""
    board = BoardConfig(kind=BoardKind.CHESSBOARD, rows=6, cols=9)
    frame = render_board(board, width=640, height=480, square_px=40)
    client = TestClient(create_app(tmp_path, device_opener=lambda d, b: _FakeCamera(frame)))
    alice = _user(client)
    session_id = client.post("/api/sessions", headers=alice).json()["id"]
    client.post("/api/camera/lease", json={"kind": "opencv", "index": 0}, headers=alice)

    detection = client.post("/api/camera/capture", json={"session_id": session_id}, headers=alice).json()[
        "detection"
    ]
    assert detection["ok"] is True
    assert len(detection["points"]) == 54
    xs = [point[0] for point in detection["points"]]
    assert min(xs) > 100 and max(xs) < 540  # 640 宽画布里的板，坐标没有被缩放


def test_preview_message_round_trips_json_and_jpeg_in_one_binary_frame() -> None:
    """一帧 = 一个二进制消息：[u32 JSON 长度][JSON][JPEG]，慢客户端也不会错位。"""
    payload = {"seq": 7, "w": 1280, "h": 960, "scale": 0.5, "overlay": {"ok": False, "points": []}}
    message = encode_preview_message(payload, b"\xff\xd8jpeg")
    header_json = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    assert message[:4] == len(header_json).to_bytes(4, "little")
    header, jpeg = decode_preview_message(message)
    assert header == payload
    assert jpeg == b"\xff\xd8jpeg"


def test_preview_websocket_streams_only_to_the_holder_and_releases_on_disconnect(tmp_path) -> None:
    board = BoardConfig(kind=BoardKind.CHESSBOARD, rows=6, cols=9)
    frame = render_board(board, width=640, height=480, square_px=40)
    client = TestClient(create_app(tmp_path, device_opener=lambda d, b: _FakeCamera(frame)))
    alice = _user(client, "灰狼")
    bob = _user(client)
    url = f"/ws/camera/preview?uid={alice[USER_ID_HEADER]}"

    with client.websocket_connect(url) as ws:  # 未占用：先 accept 再告知 409 并关闭
        assert ws.receive_json()["code"] == 409
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()

    client.post("/api/camera/lease", json={"kind": "opencv", "index": 0}, headers=alice)
    with client.websocket_connect(url) as ws:
        header, jpeg = decode_preview_message(ws.receive_bytes())
        assert header["seq"] >= 1
        assert header["overlay"]["ok"] is True
        assert len(header["overlay"]["points"]) == 54
        decoded = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        assert decoded.shape[:2] == (header["h"], header["w"])
        with client.websocket_connect(f"/ws/camera/preview?uid={bob[USER_ID_HEADER]}") as intruder:
            error = intruder.receive_json()
            assert error["code"] == 409
            assert "灰狼" in error["reason"]

    assert client.get("/api/camera", headers=alice).json()["leased_by"] is None  # 断开即释放


def test_preview_websocket_rejects_unknown_user(tmp_path) -> None:
    client = TestClient(create_app(tmp_path, device_opener=lambda d, b: _FakeCamera()))
    with client.websocket_connect("/ws/camera/preview?uid=NOPE") as ws:
        assert ws.receive_json()["code"] == 401


def test_camera_status_tells_whether_the_caller_holds_the_lease(tmp_path) -> None:
    client = TestClient(create_app(tmp_path, device_opener=lambda d, b: _FakeCamera()))
    alice = _user(client, "灰狼")
    bob = _user(client)
    assert client.get("/api/camera", headers=alice).json()["mine"] is False
    client.post("/api/camera/lease", json={"kind": "opencv", "index": 0}, headers=alice)
    assert client.get("/api/camera", headers=alice).json()["mine"] is True
    assert client.get("/api/camera", headers=bob).json()["mine"] is False


def test_device_enumeration_and_cti_directory_are_shared_settings(tmp_path) -> None:
    listed: list[dict] = []

    def lister(cti_dirs, simulator_enabled: bool) -> list[dict]:
        listed.append({"simulator": simulator_enabled})
        return [{"kind": "genicam", "index": 0, "backend": "", "label": "MV-CS200-10GC"}]

    client = TestClient(
        create_app(tmp_path, device_opener=lambda d, b: _FakeCamera(), device_lister=lister, simulator_enabled=True)
    )
    headers = _user(client)
    devices = client.post("/api/camera/devices", headers=headers).json()
    assert [device["label"] for device in devices["devices"]] == ["MV-CS200-10GC", "模拟相机（调试）"]
    assert listed == [{"simulator": True}]

    assert client.get("/api/camera/cti", headers=headers).json() == {"dirs": [str(path) for path in client.app.state.cti_dirs]}
    updated = client.put("/api/camera/cti", json={"dirs": "C:/cti-a; D:/cti-b"}, headers=headers)
    assert updated.status_code == 200
    expected = {"dirs": [os.path.normpath("C:/cti-a"), os.path.normpath("D:/cti-b")]}
    assert updated.json() == expected
    assert [str(path) for path in client.app.state.cti_dirs] == expected["dirs"]

    client.post("/api/camera/lease", json={"kind": "opencv", "index": 0}, headers=headers)
    assert client.put("/api/camera/cti", json={"dirs": "E:/x"}, headers=headers).status_code == 409


def test_camera_board_config_drives_live_overlay_detection(tmp_path) -> None:
    """切换标定板配置后，预览叠加层的检测必须立即使用新配置。"""
    board = BoardConfig(kind=BoardKind.CHESSBOARD, rows=6, cols=9)
    frame = render_board(board, width=640, height=480, square_px=40)
    client = TestClient(create_app(tmp_path, device_opener=lambda d, b: _FakeCamera(frame)))
    alice = _user(client)
    url = f"/ws/camera/preview?uid={alice[USER_ID_HEADER]}"
    client.post("/api/camera/lease", json={"kind": "opencv", "index": 0}, headers=alice)
    with client.websocket_connect(url) as ws:
        header, _jpeg = decode_preview_message(ws.receive_bytes())
        assert header["overlay"]["ok"] is True
        assert len(header["overlay"]["points"]) == 54

        # 预览连接保持期间改配置（关闭连接会按 ADR-0026 释放占用）。
        changed = client.put(
            "/api/camera/board",
            json={"kind": "circles", "rows": 5, "cols": 8, "square_size_mm": 20.0},
            headers=alice,
        )
        assert changed.status_code == 204
        for _attempt in range(200):
            header, _jpeg = decode_preview_message(ws.receive_bytes())
            if "圆点" in header["overlay"]["message"]:
                break
        else:
            raise AssertionError("叠加层没有采用新的圆点板配置")
        assert header["overlay"]["ok"] is False
