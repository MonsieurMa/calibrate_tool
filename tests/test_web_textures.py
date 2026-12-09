from __future__ import annotations

import cv2
import numpy as np
import pytest

from fastapi.testclient import TestClient

from calibrate_tool.web.app import create_app
from calibrate_tool.web.users import USER_ID_HEADER


def _client(tmp_path):
    client = TestClient(create_app(tmp_path))
    headers = {USER_ID_HEADER: client.post("/api/users").json()["id"]}
    session_id = client.post("/api/sessions", headers=headers).json()["id"]
    return client, headers, session_id, f"/api/sessions/{session_id}"


def test_board_texture_is_rectified_top_down_view_of_the_photographed_board(tmp_path) -> None:
    """3D 贴图：把照片中的标定板区域按检测角点做透视校正，输出 mm→px 固定比例的俯视图。"""
    client, headers, _sid, base = _client(tmp_path)
    created = client.post(f"{base}/mono/sample-data", json={"seed": 3, "view_count": 4}, headers=headers)
    path = created.json()[0]["path"]
    board = client.get(f"{base}/mono/config", headers=headers).json()["board"]

    response = client.post(f"{base}/board-texture", json={"path": path, "board": board}, headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/jpeg"
    texture = cv2.imdecode(np.frombuffer(response.content, np.uint8), cv2.IMREAD_COLOR)
    # 9×6 内角点的棋盘格 = 10×7 格，每格 20 mm，4 px/mm → 800×560
    assert texture.shape[:2] == (560, 800)
    gray = cv2.cvtColor(texture, cv2.COLOR_BGR2GRAY)
    assert gray.std() > 30  # 有黑白格，不是纯色
    # 棋盘格 180° 对称：检测器起点可能在任一角，校正图只保证“是俯视的整块板”，不保证朝向。


def test_image_preview_downscales_to_preview_frame(tmp_path) -> None:
    client, headers, _sid, base = _client(tmp_path)
    created = client.post(f"{base}/mono/sample-data", json={"seed": 3, "view_count": 2}, headers=headers)
    path = created.json()[0]["path"]
    response = client.post(f"{base}/image/preview", json={"path": path, "max_side": 640}, headers=headers)
    assert response.status_code == 200
    image = cv2.imdecode(np.frombuffer(response.content, np.uint8), cv2.IMREAD_COLOR)
    assert max(image.shape[:2]) == 640
    assert client.post(f"{base}/image/preview", json={"path": "nope.bmp"}, headers=headers).status_code == 404


def test_ground_truth_round_trips_opencv_matrices_as_nested_lists(tmp_path) -> None:
    """示例真值经 OpenCV FileStorage 往返后必须是普通嵌套列表，前端才能直接消费。"""
    client, headers, _sid, base = _client(tmp_path)
    assert client.get(f"{base}/ground-truth", headers=headers).status_code == 404

    client.post(f"{base}/mono/sample-data", headers=headers)
    truth = client.get(f"{base}/ground-truth", headers=headers).json()
    assert truth["frame_size"] == [1280, 960]
    assert len(truth["camera_matrix"]) == 3 and len(truth["camera_matrix"][0]) == 3
    assert truth["camera_matrix"][0][0] == pytest.approx(1216.0)
    assert len(truth["rvecs"]) == 12 and len(truth["rvecs"][0]) == 3
    assert len(truth["tvecs"]) == 12
