from __future__ import annotations

import time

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


def test_modules_are_discoverable(tmp_path) -> None:
    client, headers, _sid, _base = _client(tmp_path)
    modules = client.get("/api/modules", headers=headers).json()
    assert [item["id"] for item in modules] == ["mono", "nine_point", "stereo", "hand_eye"]
    assert modules[0]["title"] == "张氏标定"


def test_mono_module_calibrates_sample_data_end_to_end(tmp_path) -> None:
    """一键示例 → 后台标定 → 结果入库；估计内参逼近示例真值。"""
    client, headers, session_id, base = _client(tmp_path)
    created = client.post(f"{base}/mono/sample-data", json={"board_kind": "chessboard", "seed": 7}, headers=headers)
    assert created.status_code == 201, created.text
    samples = client.get(f"{base}/mono/samples", headers=headers).json()
    assert len(samples) == 12
    assert client.get("/api/sessions", headers=headers).json()[0]["is_sample"] is True

    final = _run(client, headers, "mono.calibrate", {"session_id": session_id})
    assert final["status"] == "done", final
    assert final["result"]["summary"]["rms"] < 0.5

    results = client.get(f"{base}/results?module=mono", headers=headers).json()
    assert [item["id"] for item in results] == [final["result"]["id"]]
    data = client.get(f"{base}/results/{final['result']['id']}", headers=headers).json()["data"]
    assert data["camera_matrix"][0][0] == pytest.approx(1216.0, rel=0.02)  # 示例真值 fx = 0.95 × 1280
    assert data["distortion_model"] == "standard_5"

    samples = client.get(f"{base}/mono/samples", headers=headers).json()
    assert all(item["reprojection_error_px"] is not None for item in samples)


def test_mono_module_registers_imported_images_and_rejects_too_few_samples(tmp_path) -> None:
    client, headers, session_id, base = _client(tmp_path)
    from calibrate_tool.acquisition import save_bmp_raw
    from calibrate_tool.models import BoardConfig, BoardKind
    from calibrate_tool.sample_data import generate_mono_sample_set

    sample_set = generate_mono_sample_set(BoardConfig(kind=BoardKind.CHESSBOARD, rows=6, cols=9), seed=1, view_count=3)
    image = tmp_path / "imports" / "board.bmp"
    image.parent.mkdir(parents=True, exist_ok=True)
    save_bmp_raw(image, sample_set.views[0].image)
    registered = client.post(f"{base}/mono/samples", json={"paths": [str(image)]}, headers=headers)
    assert registered.status_code == 201, registered.text
    assert registered.json()[0]["source"] == "import"
    assert registered.json()[0]["id"]

    final = _run(client, headers, "mono.calibrate", {"session_id": session_id})
    assert final["status"] == "failed"
    assert "至少需要 6 张" in final["error"]


def test_nine_point_module_from_sample_image_to_homography_with_optional_intrinsics(tmp_path) -> None:
    """九点：一键示例自动取 9 点并填平台坐标 → 解 H；引用张氏结果后走“去畸变 → H”。"""
    client, headers, session_id, base = _client(tmp_path)
    loaded = client.post(f"{base}/nine_point/sample-data", headers=headers)
    assert loaded.status_code == 201 and loaded.json()["ok"] is True
    points = client.get(f"{base}/nine_point/points", headers=headers).json()
    assert all(point is not None for point in points["image_points"])
    assert all(point is not None for point in points["platform_points"])
    preview = client.get(f"{base}/nine_point/preview", headers=headers)
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/jpeg"

    raw = _run(client, headers, "nine_point.calibrate", {"session_id": session_id})
    assert raw["status"] == "done", raw
    assert raw["result"]["summary"]["undistorted"] is False

    client.post(f"{base}/mono/sample-data", json={"seed": 21}, headers=headers)
    mono = _run(client, headers, "mono.calibrate", {"session_id": session_id})
    assert mono["status"] == "done", mono
    config = client.get(f"{base}/nine_point/config", headers=headers).json()
    updated = client.put(
        f"{base}/nine_point/config",
        json={"board": config["board"], "intrinsics_source": {"kind": "result", "result_id": mono["result"]["id"]}},
        headers=headers,
    )
    assert updated.status_code == 200
    undistorted = _run(client, headers, "nine_point.calibrate", {"session_id": session_id})
    assert undistorted["status"] == "done", undistorted
    assert undistorted["result"]["summary"]["undistorted"] is True
    data = client.get(f"{base}/results/{undistorted['result']['id']}", headers=headers).json()["data"]
    assert data["undistorted"] is True
    assert data["camera_matrix"][0][0] == pytest.approx(1216.0, rel=0.02)


def test_nine_point_module_reports_incomplete_table(tmp_path) -> None:
    client, headers, session_id, base = _client(tmp_path)
    client.post(f"{base}/nine_point/sample-data", headers=headers)
    points = client.get(f"{base}/nine_point/points", headers=headers).json()
    points["platform_points"][4] = None
    assert client.put(f"{base}/nine_point/points", json={"platform_points": points["platform_points"]}, headers=headers).status_code == 200
    final = _run(client, headers, "nine_point.calibrate", {"session_id": session_id})
    assert final["status"] == "failed"
    assert "平台坐标缺第 [5] 行" in final["error"]


def test_nine_point_reimport_replaces_image_points_but_keeps_platform_points(tmp_path) -> None:
    """重新导入图像只覆盖图像坐标列；操作员已测好的平台坐标必须保留。"""
    client, headers, _session_id, base = _client(tmp_path)
    client.post(f"{base}/nine_point/sample-data", headers=headers)
    before = client.get(f"{base}/nine_point/points", headers=headers).json()
    measured = [[100.0 + index, 200.0 + index] for index in range(9)]
    assert client.put(f"{base}/nine_point/points", json={"platform_points": measured}, headers=headers).status_code == 200

    client.post(f"{base}/mono/sample-data", json={"seed": 31}, headers=headers)
    another_image = client.get(f"{base}/mono/samples", headers=headers).json()[0]["path"]
    imported = client.post(f"{base}/nine_point/image", json={"path": another_image}, headers=headers)
    assert imported.status_code == 200 and imported.json()["ok"] is True

    after = client.get(f"{base}/nine_point/points", headers=headers).json()
    assert after["platform_points"] == measured
    assert after["image_points"] != before["image_points"]
    assert all(point is not None for point in after["image_points"])


def test_stereo_module_calibrates_sample_pairs_and_can_fix_intrinsics_from_reference(tmp_path) -> None:
    client, headers, session_id, base = _client(tmp_path)
    # ADR-0027：引用内参默认作为初值（guess），固定只解外参需显式选择。
    assert client.get(f"{base}/stereo/config", headers=headers).json()["intrinsics_mode"] == "guess"
    created = client.post(f"{base}/stereo/sample-data", json={"seed": 5, "pair_count": 8}, headers=headers)
    assert created.status_code == 201 and len(created.json()["pairs"]) == 8
    internal = _run(client, headers, "stereo.calibrate", {"session_id": session_id})
    assert internal["status"] == "done", internal
    assert internal["result"]["summary"]["intrinsics_mode"] == "internal"
    data = client.get(f"{base}/results/{internal['result']['id']}", headers=headers).json()["data"]
    assert data["translation"][0][0] == pytest.approx(-60.0, abs=2.0)

    client.post(f"{base}/mono/sample-data", headers=headers)
    mono = _run(client, headers, "mono.calibrate", {"session_id": session_id})
    assert mono["status"] == "done"
    config = client.get(f"{base}/stereo/config", headers=headers).json()
    source = {"kind": "result", "result_id": mono["result"]["id"]}
    assert (
        client.put(
            f"{base}/stereo/config",
            json={
                "board": config["board"],
                "intrinsics_mode": "fix",
                "left_intrinsics_source": source,
                "right_intrinsics_source": source,
            },
            headers=headers,
        ).status_code
        == 200
    )
    fixed = _run(client, headers, "stereo.calibrate", {"session_id": session_id})
    assert fixed["status"] == "done", fixed
    assert fixed["result"]["summary"]["intrinsics_mode"] == "fix"
    mono_data = client.get(f"{base}/results/{mono['result']['id']}", headers=headers).json()["data"]
    fixed_data = client.get(f"{base}/results/{fixed['result']['id']}", headers=headers).json()["data"]
    assert fixed_data["left_camera_matrix"] == mono_data["camera_matrix"]


def test_stereo_module_rejects_unpaired_directory_with_clear_message(tmp_path) -> None:
    client, headers, _session_id, base = _client(tmp_path)
    folder = tmp_path / "shoot"
    folder.mkdir()
    (folder / "left_0001.bmp").write_bytes(b"BM")
    response = client.post(f"{base}/stereo/pairs", json={"directory": str(folder)}, headers=headers)
    assert response.status_code == 400
    assert "left_/right_ 前缀" in response.json()["detail"]


def test_stereo_module_pairs_uploaded_directory_relative_to_session(tmp_path) -> None:
    """浏览器上传的目录落在会话 uploads/ 下，配对时相对路径必须按会话目录解析。"""
    client, headers, _session_id, base = _client(tmp_path)
    files = [
        ("files", ("left_0001.bmp", b"BM-left", "image/bmp")),
        ("files", ("right_0001.bmp", b"BM-right", "image/bmp")),
    ]
    uploaded = client.post(f"{base}/uploads", files=files, headers=headers)
    assert uploaded.status_code == 201

    paired = client.post(f"{base}/stereo/pairs", json={"directory": "uploads"}, headers=headers)
    assert paired.status_code == 200, paired.text
    assert paired.json()["directory"] == "uploads"
    assert [(pair["left"], pair["right"]) for pair in paired.json()["pairs"]] == [
        ("uploads/left_0001.bmp", "uploads/right_0001.bmp")
    ]


@pytest.mark.parametrize("eye", ["eye_in_hand", "eye_to_hand"])
def test_hand_eye_module_recovers_sample_truth_with_manual_intrinsics(tmp_path, eye) -> None:
    client, headers, session_id, base = _client(tmp_path)
    created = client.post(f"{base}/hand_eye/sample-data", json={"hand_eye_type": eye, "seed": 9}, headers=headers)
    assert created.status_code == 201 and created.json()["pose_count"] == 8

    missing = _run(client, headers, "hand_eye.calibrate", {"session_id": session_id})
    assert missing["status"] == "failed" and "必须提供内参" in missing["error"]

    manual = "1216 0 640 0 1216 480 0 0 1 -0.25 0.08 0.0005 -0.0003 0"
    config = client.get(f"{base}/hand_eye/config", headers=headers).json()
    assert (
        client.put(
            f"{base}/hand_eye/config",
            json={"board": config["board"], "intrinsics_source": {"kind": "manual", "text": manual}},
            headers=headers,
        ).status_code
        == 200
    )
    final = _run(client, headers, "hand_eye.calibrate", {"session_id": session_id})
    assert final["status"] == "done", final
    data = client.get(f"{base}/results/{final['result']['id']}", headers=headers).json()["data"]

    storage = cv2.FileStorage(str(tmp_path / "sessions" / headers[USER_ID_HEADER] / session_id / "ground_truth.yaml"), 0)
    truth_rotation = storage.getNode("hand_eye_rotation").mat()
    truth_translation = storage.getNode("hand_eye_translation").mat().ravel()
    storage.release()
    assert np.asarray(data["translation"]).ravel() == pytest.approx(truth_translation.tolist(), abs=1.5)
    relative = np.asarray(data["rotation"]).T @ truth_rotation
    angle = np.degrees(np.arccos(np.clip((np.trace(relative) - 1) / 2, -1, 1)))
    assert angle < 0.5

    # 结果本身要记录 AX=XB 残差（否则 JSON 里 reprojection_error=0.0 会误导下游）。
    assert data["rotation_error_deg_max"] < 0.5
    assert data["translation_error_mm_max"] < 2.0
    values = client.get(f"{base}/results/{final['result']['id']}/values", headers=headers).json()
    value_keys = [entry["key"] for entry in values["entries"]]
    assert "rotation_error_deg_max" in value_keys and "translation_error_mm_max" in value_keys


def test_hand_eye_reports_pose_and_image_count_mismatch(tmp_path) -> None:
    """位姿与图像必须一一对应：少一张图时要同时报出两边数量，而不是继续算。"""
    client, headers, session_id, base = _client(tmp_path)
    client.post(f"{base}/hand_eye/sample-data", json={"seed": 9}, headers=headers)
    config = client.get(f"{base}/hand_eye/config", headers=headers).json()
    client.put(
        f"{base}/hand_eye/config",
        json={"intrinsics_source": {"kind": "manual", "text": "1216 0 640 0 1216 480 0 0 1 -0.25 0.08 0.0005 -0.0003 0"}},
        headers=headers,
    )
    assert config["hand_eye_type"] == "eye_in_hand"
    samples = client.get(f"{base}/hand_eye/samples", headers=headers).json()
    assert client.delete(f"{base}/hand_eye/samples/{samples[0]['id']}", headers=headers).status_code == 204

    final = _run(client, headers, "hand_eye.calibrate", {"session_id": session_id})
    assert final["status"] == "failed"
    assert "8" in final["error"] and "7" in final["error"]
    assert "不一致" in final["error"]


def test_referencing_wrong_or_deleted_results_reports_actionable_errors(tmp_path) -> None:
    """结果引用是模块间唯一的耦合：引用错类型或已删除的结果，必须说清楚原因。"""
    client, headers, session_id, base = _client(tmp_path)
    client.post(f"{base}/stereo/sample-data", json={"seed": 5, "pair_count": 4}, headers=headers)
    stereo = _run(client, headers, "stereo.calibrate", {"session_id": session_id})
    assert stereo["status"] == "done", stereo

    client.post(f"{base}/nine_point/sample-data", headers=headers)
    client.put(
        f"{base}/nine_point/config",
        json={"intrinsics_source": {"kind": "result", "result_id": stereo["result"]["id"]}},
        headers=headers,
    )
    wrong_type = _run(client, headers, "nine_point.calibrate", {"session_id": session_id})
    assert wrong_type["status"] == "failed"
    assert "不包含相机内参" in wrong_type["error"]

    client.post(f"{base}/mono/sample-data", headers=headers)
    mono = _run(client, headers, "mono.calibrate", {"session_id": session_id})
    assert mono["status"] == "done", mono
    assert client.delete(f"{base}/results/{mono['result']['id']}", headers=headers).status_code == 204
    client.put(
        f"{base}/nine_point/config",
        json={"intrinsics_source": {"kind": "result", "result_id": mono["result"]["id"]}},
        headers=headers,
    )
    deleted = _run(client, headers, "nine_point.calibrate", {"session_id": session_id})
    assert deleted["status"] == "failed"
    assert "不存在或已被删除" in deleted["error"]


def test_each_module_exposes_calibration_and_application_processes(tmp_path) -> None:
    """每个模块：标定后能读回“标定计算过程”；“应用计算过程”按需计算且数值与 OpenCV 独立实现一致。"""
    client, headers, session_id, base = _client(tmp_path)

    client.post(f"{base}/mono/sample-data", headers=headers)
    mono = _run(client, headers, "mono.calibrate", {"session_id": session_id})["result"]
    process = client.get(f"{base}/mono/results/{mono['id']}/explain", headers=headers)
    assert process.status_code == 200
    assert [step["id"] for step in process.json()["steps"]] == [
        "input", "homographies", "intrinsics_initial", "refined", "extrinsics_and_errors"
    ]
    mono_data = client.get(f"{base}/results/{mono['id']}", headers=headers).json()["data"]
    trace = client.post(
        f"{base}/mono/explain/application",
        json={"result_id": mono["id"], "view_index": 2, "point": [40.0, 60.0, 0.0]},
        headers=headers,
    ).json()
    pixel = trace["steps"][-1]["values"]["pixel"]
    expected, _ = cv2.projectPoints(
        np.asarray([[40.0, 60.0, 0.0]]), np.asarray(mono_data["rvecs"][2]), np.asarray(mono_data["tvecs"][2]),
        np.asarray(mono_data["camera_matrix"]), np.asarray(mono_data["distortion_coefficients"]),
    )
    assert pixel == pytest.approx(expected.ravel().tolist(), abs=1e-4)

    client.post(f"{base}/nine_point/sample-data", headers=headers)
    nine = _run(client, headers, "nine_point.calibrate", {"session_id": session_id})["result"]
    assert client.get(f"{base}/nine_point/results/{nine['id']}/explain", headers=headers).status_code == 200
    trace = client.post(
        f"{base}/nine_point/explain/application", json={"result_id": nine["id"], "pixel": [640.0, 480.0]}, headers=headers
    ).json()
    nine_data = client.get(f"{base}/results/{nine['id']}", headers=headers).json()["data"]
    mapped = cv2.perspectiveTransform(np.asarray([[[640.0, 480.0]]], np.float64), np.asarray(nine_data["homography"]))
    assert trace["steps"][-1]["values"]["platform"] == pytest.approx(mapped.ravel().tolist(), abs=1e-4)

    client.post(f"{base}/stereo/sample-data", json={"seed": 5, "pair_count": 8}, headers=headers)
    stereo = _run(client, headers, "stereo.calibrate", {"session_id": session_id})["result"]
    assert client.get(f"{base}/stereo/results/{stereo['id']}/explain", headers=headers).status_code == 200
    trace = client.post(
        f"{base}/stereo/explain/application",
        json={"result_id": stereo["id"], "pixel": [640.0, 480.0], "disparity": 120.0},
        headers=headers,
    ).json()
    stereo_data = client.get(f"{base}/results/{stereo['id']}", headers=headers).json()["data"]
    homogeneous = cv2.triangulatePoints(
        np.asarray(stereo_data["projection_left"]), np.asarray(stereo_data["projection_right"]),
        np.array([[640.0], [480.0]]), np.array([[520.0], [480.0]]),
    )
    assert trace["steps"][-1]["values"]["point_mm"] == pytest.approx((homogeneous[:3] / homogeneous[3]).ravel().tolist(), abs=1e-3)

    created = client.post(f"{base}/hand_eye/sample-data", json={"seed": 9}, headers=headers).json()
    config = client.get(f"{base}/hand_eye/config", headers=headers).json()
    client.put(
        f"{base}/hand_eye/config",
        json={"intrinsics_source": {"kind": "manual", "text": "1216 0 640 0 1216 480 0 0 1 -0.25 0.08 0.0005 -0.0003 0"}},
        headers=headers,
    )
    hand_eye = _run(client, headers, "hand_eye.calibrate", {"session_id": session_id})["result"]
    assert client.get(f"{base}/hand_eye/results/{hand_eye['id']}/explain", headers=headers).status_code == 200
    trace = client.post(
        f"{base}/hand_eye/explain/application",
        json={"result_id": hand_eye["id"], "pose_line": created["pose_text"].splitlines()[0], "point": [1.0, 2.0, 3.0]},
        headers=headers,
    ).json()
    assert trace["steps"][-1]["id"] == "board_in_base"
    assert len(trace["steps"][-1]["values"]["point_base"]) == 3
    assert config["hand_eye_type"] == "eye_in_hand"
