from __future__ import annotations

from fastapi.testclient import TestClient

from calibrate_tool.calibration import CalibrationOutput
from calibrate_tool.web.app import create_app
from calibrate_tool.web.users import USER_ID_HEADER
from calibrate_tool.web.values import format_result_values


def test_format_values_renders_matrices_vectors_and_skips_metadata() -> None:
    payload = {
        "schema_version": 1,
        "created_at": "2026-12-02T10:00:00",
        "tool_version": "0.1.0",
        "camera_matrix": [[1216.0, 0.0, 640.0], [0.0, 1216.0, 480.0], [0.0, 0.0, 1.0]],
        "distortion_coefficients": [-0.25, 0.08, 0.0005, -0.0003, 0.0],
        "translation": [[-60.0], [0.0], [0.0]],
        "rvecs": [[[0.1], [0.2], [0.3]], [[0.4], [0.5], [0.6]]],
        "board_config": {"kind": "chessboard", "rows": 6},
        "hand_eye_type": "eye_in_hand",
    }
    entries = {entry["key"]: entry for entry in format_result_values(payload)}
    assert "schema_version" not in entries and "created_at" not in entries

    camera = entries["camera_matrix"]
    assert camera["kind"] == "matrix"
    assert camera["text"].splitlines()[0] == "1216\t0\t640"
    assert len(camera["text"].splitlines()) == 3

    distortion = entries["distortion_coefficients"]
    assert distortion["kind"] == "vector"
    assert distortion["text"] == "-0.25 0.08 0.0005 -0.0003 0"

    translation = entries["translation"]
    assert translation["kind"] == "matrix"
    assert translation["text"].splitlines() == ["-60", "0", "0"]

    rvecs = entries["rvecs"]
    assert rvecs["kind"] == "matrix"
    assert rvecs["text"].splitlines() == ["0.1\t0.2\t0.3", "0.4\t0.5\t0.6"]

    board = entries["board_config"]
    assert board["kind"] == "json"
    assert '"chessboard"' in board["text"]
    assert entries["hand_eye_type"]["text"] == "eye_in_hand"


def _client(tmp_path):
    client = TestClient(create_app(tmp_path))
    headers = {USER_ID_HEADER: client.post("/api/users").json()["id"]}
    other = {USER_ID_HEADER: client.post("/api/users").json()["id"]}
    session_id = client.post("/api/sessions", headers=headers).json()["id"]
    return client, headers, other, session_id


def test_values_endpoint_serves_every_module_result_as_copyable_text(tmp_path) -> None:
    """四类标定结果都能通过同一端点拿到可复制的数值文本；他人不可见。"""
    client, headers, other, session_id = _client(tmp_path)
    store = client.app.state.results
    user = client.app.state.user_store.get(headers[USER_ID_HEADER])
    payloads = {
        "mono": {
            "camera_matrix": [[1216.0, 0.0, 640.0], [0.0, 1216.0, 480.0], [0.0, 0.0, 1.0]],
            "distortion_coefficients": [-0.25, 0.08, 0.0005, -0.0003, 0.0],
        },
        "nine_point": {
            "homography": [[-0.25, 0.02, 343.7], [-0.03, -0.26, 259.8], [0.0, 0.0, 1.0]],
            "platform_points": [[120.0, 50.0], [200.0, 50.0]],
        },
        "stereo": {
            "rotation": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            "translation": [[-60.0], [0.0], [0.0]],
            "q_matrix": [[1.0, 0.0, 0.0, -640.0], [0.0, 1.0, 0.0, -480.0], [0.0, 0.0, 0.0, 1216.0], [0.0, 0.0, 1.0, 0.0]],
        },
        "hand_eye": {
            "rotation": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            "translation": [[45.0], [-30.0], [60.0]],
            "method": "CALIB_HAND_EYE_TSAI",
        },
    }
    result_ids = {}
    for module, data in payloads.items():
        output = CalibrationOutput(module, 0.1, data)
        meta = store.save(user, session_id, module=module, kind=module, output=output, title=f"{module} 结果")
        result_ids[module] = meta["id"]

    for module, result_id in result_ids.items():
        response = client.get(f"/api/sessions/{session_id}/results/{result_id}/values", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["meta"]["id"] == result_id
        keys = [entry["key"] for entry in body["entries"]]
        assert keys and "schema_version" not in keys
        assert all(entry["text"] for entry in body["entries"])
        if module == "mono":
            assert "1216\t0\t640" == body["entries"][keys.index("camera_matrix")]["text"].splitlines()[0]
        if module == "nine_point":
            assert "homography" in keys
        if module in ("stereo", "hand_eye"):
            assert "rotation" in keys and "translation" in keys

        forbidden = client.get(f"/api/sessions/{session_id}/results/{result_id}/values", headers=other)
        assert forbidden.status_code == 403
