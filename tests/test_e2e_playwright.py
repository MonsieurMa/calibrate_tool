from __future__ import annotations

import cv2
import numpy as np
import socket
import threading
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _result_data(page, module: str) -> dict:
    """用页面当前用户/会话读取结果数据，作为 3D 投影的独立真值来源。"""
    ids = page.evaluate(
        "() => ({uid: localStorage.getItem('calibrate-tool.user-id'), "
        "sid: localStorage.getItem('calibrate-tool.last-session')})"
    )
    return page.evaluate(
        """async ({uid, sid, module}) => {
          const headers = {"X-User-Id": uid};
          const list = await (await fetch(`/api/sessions/${sid}/results?module=${module}`, {headers})).json();
          const id = list[0].id;
          const result = await (await fetch(`/api/sessions/${sid}/results/${id}`, {headers})).json();
          return result.data;
        }""",
        {"uid": ids["uid"], "sid": ids["sid"], "module": module},
    )


def _board_outer_corners(board: dict) -> np.ndarray:
    """与前端 boardCorners 一致：贴图外框四角（含棋盘格边距）。"""
    kind = board["kind"]
    rows = int(board["rows"])
    cols = int(board["cols"])
    square = float(board["square_size_mm"])
    if kind == "charuco":
        width, height, offset_x, offset_y = cols * square, rows * square, square, square
    elif kind == "circles":
        width, height, offset_x, offset_y = (cols + 1) * square, (rows + 1) * square, 0.5 * square, 0.5 * square
    else:
        width, height, offset_x, offset_y = (cols + 1) * square, (rows + 1) * square, square, square
    return np.asarray(
        [
            [-offset_x, -offset_y, 0.0],
            [width - offset_x, -offset_y, 0.0],
            [width - offset_x, height - offset_y, 0.0],
            [-offset_x, height - offset_y, 0.0],
        ],
        np.float64,
    )


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    uvicorn = pytest.importorskip("uvicorn")
    from calibrate_tool.web.app import create_app
    from calibrate_tool.web.static import install_static

    data_root = tmp_path_factory.mktemp("e2e-data")
    # 端到端测试不枚举现场 CTI：模拟相机由路由层自动加入设备列表。
    application = create_app(data_root, simulator_enabled=True, device_lister=lambda _dirs, _sim: [])
    install_static(application)
    port = _free_port()
    config = uvicorn.Config(
        application, host="127.0.0.1", port=port, log_level="warning",
        ws_ping_interval=None, ws_ping_timeout=None,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/docs", timeout=1) as response:
                if response.status == 200:
                    break
        except OSError:
            time.sleep(0.2)
    else:
        raise AssertionError("测试服务器未就绪")
    yield port
    server.should_exit = True
    thread.join(timeout=10)


def test_web_ui_calibrates_sample_data_and_renders_3d(live_server, tmp_path) -> None:
    """用户路径：打开页面 → 开始使用 → 加载示例 → 标定 → 3D → 九点示例 → 实时预览。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    expect = playwright_api.expect
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1680, "height": 950})
    page.set_default_timeout(30_000)
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        page.get_by_role("button", name="开始使用").click()
        page.get_by_text("机器视觉标定工具").first.wait_for()
        page.get_by_test_id("load-sample").wait_for()

        page.get_by_test_id("load-sample").click()
        rows = page.get_by_test_id("sample-table").locator("tbody tr")
        expect(rows).to_have_count(12, timeout=60_000)

        page.get_by_test_id("calibrate").click()
        expect(page.get_by_test_id("result-list").locator("li")).to_have_count(1, timeout=120_000)
        expect(page.get_by_test_id("result-values")).to_be_visible(timeout=30_000)
        assert "1216" in page.get_by_test_id("result-values").inner_text()
        page.get_by_test_id("copy-camera_matrix").click()
        clipboard = page.evaluate("navigator.clipboard.readText()")
        first_row = clipboard.splitlines()[0].split("\t")
        assert len(first_row) == 3
        assert abs(float(first_row[0]) - 1216.0) < 5.0  # 估计 fx 应在示例真值附近
        page.get_by_test_id("copy-all").click()
        clipboard_all = page.evaluate("navigator.clipboard.readText()")
        assert "camera_matrix" in clipboard_all and "distortion_coefficients" in clipboard_all
        page.get_by_test_id("scene3d").wait_for()
        assert page.get_by_test_id("scene3d-error").count() == 0

        # 本次结果：加载真实结果、板面贴图与真值虚线；再验证两套计算过程能渲染公式。
        page.get_by_role("tab", name="本次结果").click()
        page.get_by_text("示例数据：虚线为真值位姿").wait_for(timeout=60_000)
        assert page.get_by_test_id("scene3d-error").count() == 0
        rays = page.evaluate("window.__CALIBRATE_3D_SCENE__?.projectionRays ?? []")
        assert len(rays) == 4
        data = _result_data(page, "mono")
        corners = _board_outer_corners(data["board_config"])
        expected, _ = cv2.projectPoints(
            corners.reshape(-1, 1, 3),
            np.asarray(data["rvecs"][0], np.float64).reshape(3, 1),
            np.asarray(data["tvecs"][0], np.float64).reshape(3, 1),
            np.asarray(data["camera_matrix"], np.float64),
            np.asarray(data["distortion_coefficients"], np.float64).ravel(),
        )
        expected = expected.reshape(-1, 2)
        for ray, pixel in zip(rays, expected, strict=True):
            np.testing.assert_allclose(ray["pixel"], pixel, atol=1e-6)
        page.get_by_role("tab", name="标定计算过程").click()
        page.get_by_test_id("formula").first.wait_for(timeout=30_000)
        page.get_by_role("tab", name="应用计算过程").click()
        page.get_by_test_id("run-application").click()
        page.get_by_test_id("formula").first.wait_for(timeout=30_000)
        page.screenshot(path=str(tmp_path / "mono.png"), full_page=True)

        page.get_by_role("tab", name="九点标定").click()
        page.get_by_test_id("load-sample").click()
        nine_rows = page.get_by_test_id("nine-table").locator("tbody tr")
        expect(nine_rows).to_have_count(9, timeout=60_000)
        page.get_by_test_id("nine-preview").wait_for()
        page.screenshot(path=str(tmp_path / "nine.png"), full_page=True)

        page.get_by_test_id("start-stream").click()
        page.get_by_test_id("preview").locator("img").first.wait_for(timeout=60_000)
        page.screenshot(path=str(tmp_path / "preview.png"), full_page=True)
    finally:
        browser.close()
        playwright.stop()


def test_stereo_projection_rays_match_opencv(live_server) -> None:
    """双目 3D 中每个板角点在左右像平面上的落点必须与 OpenCV 投影一致。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1680, "height": 950})
    page.set_default_timeout(60_000)
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.get_by_role("tab", name="双目标定").click()
        page.get_by_test_id("load-sample").click()
        page.get_by_test_id("pair-table").locator("tbody tr").nth(9).wait_for(timeout=60_000)
        page.get_by_test_id("calibrate").click()
        page.get_by_test_id("result-list").locator("li").first.wait_for(timeout=120_000)
        page.get_by_role("tab", name="本次结果").click()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.module === 'stereo'", timeout=60_000)
        page.wait_for_function(
            "(window.__CALIBRATE_3D_SCENE__?.projectionRays?.length ?? 0) === 8",
            timeout=60_000,
        )
        rays = page.evaluate("window.__CALIBRATE_3D_SCENE__.projectionRays")
        data = _result_data(page, "stereo")
        corners = _board_outer_corners(data["board_config"])
        rvec = np.asarray(data["rvecs"][0], np.float64).reshape(3, 1)
        tvec = np.asarray(data["tvecs"][0], np.float64).reshape(3, 1)
        left_k = np.asarray(data["left_camera_matrix"], np.float64)
        right_k = np.asarray(data["right_camera_matrix"], np.float64)
        left_d = np.asarray(data["left_distortion"], np.float64).ravel()
        right_d = np.asarray(data["right_distortion"], np.float64).ravel()
        stereo_r = np.asarray(data["rotation"], np.float64).reshape(3, 3)
        stereo_t = np.asarray(data["translation"], np.float64).ravel()
        for index, corner in enumerate(corners):
            point_left = cv2.Rodrigues(rvec)[0] @ corner + tvec.ravel()
            left_pixel = cv2.projectPoints(
                point_left.reshape(1, 1, 3), np.zeros((3, 1)), np.zeros((3, 1), left_k.dtype), left_k, left_d
            )[0].ravel()
            point_right = stereo_r @ point_left + stereo_t
            right_pixel = cv2.projectPoints(
                point_right.reshape(1, 1, 3), np.zeros((3, 1)), np.zeros((3, 1), right_k.dtype), right_k, right_d
            )[0].ravel()
            np.testing.assert_allclose(rays[index * 2]["pixel"], left_pixel, atol=1e-6)
            np.testing.assert_allclose(rays[index * 2 + 1]["pixel"], right_pixel, atol=1e-6)
    finally:
        browser.close()
        playwright.stop()


@pytest.mark.parametrize("model_value", ["rational_8", "fisheye"])
def test_mono_projection_rays_match_opencv_for_distortion_model(live_server, model_value: str) -> None:
    """rational_8 / fisheye 结果：张氏 3D 的投影光线落点必须与 OpenCV 投影一致（< 1e-6 px）。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1680, "height": 950})
    page.set_default_timeout(60_000)
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.evaluate(
            """async (model) => {
              const uid = localStorage.getItem('calibrate-tool.user-id');
              const sid = localStorage.getItem('calibrate-tool.last-session');
              await fetch(`/api/sessions/${sid}/mono/config`, {
                method: 'PUT',
                headers: {'X-User-Id': uid, 'Content-Type': 'application/json'},
                body: JSON.stringify({model}),
              });
            }""",
            model_value,
        )
        page.get_by_test_id("load-sample").click()
        page.get_by_test_id("sample-table").locator("tbody tr").nth(11).wait_for(timeout=60_000)
        page.get_by_test_id("calibrate").click()
        page.get_by_test_id("mono-message").filter(has_text="张氏标定完成").wait_for(timeout=120_000)
        page.get_by_role("tab", name="本次结果").click()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.module === 'mono'", timeout=60_000)
        page.wait_for_function(
            "(window.__CALIBRATE_3D_SCENE__?.projectionRays?.length ?? 0) === 4",
            timeout=60_000,
        )
        rays = page.evaluate("window.__CALIBRATE_3D_SCENE__.projectionRays")
        data = _result_data(page, "mono")
        assert data["distortion_model"] == model_value
        corners = _board_outer_corners(data["board_config"])
        rvec = np.asarray(data["rvecs"][0], np.float64).reshape(3, 1)
        tvec = np.asarray(data["tvecs"][0], np.float64).reshape(3, 1)
        k = np.asarray(data["camera_matrix"], np.float64)
        d = np.asarray(data["distortion_coefficients"], np.float64).ravel()
        rotation = cv2.Rodrigues(rvec)[0]
        for index, corner in enumerate(corners):
            point_left = rotation @ corner + tvec.ravel()
            if model_value == "fisheye":
                pixel = cv2.fisheye.projectPoints(
                    point_left.reshape(1, 1, 3), np.zeros((3, 1)), np.zeros((3, 1), k.dtype), k, d.reshape(-1, 1, 1)
                )[0].ravel()
            else:
                pixel = cv2.projectPoints(
                    point_left.reshape(1, 1, 3), np.zeros((3, 1)), np.zeros((3, 1), k.dtype), k, d
                )[0].ravel()
            np.testing.assert_allclose(rays[index]["pixel"], pixel, atol=1e-6)
    finally:
        browser.close()
        playwright.stop()


def test_3d_canvas_fits_container_on_hidpi(live_server) -> None:
    """devicePixelRatio=2 时画布 CSS 尺寸必须等于容器，3D 内容不再被放大偏移。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    context = browser.new_context(viewport={"width": 1680, "height": 950}, device_scale_factor=2)
    page = context.new_page()
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.get_by_test_id("scene3d").wait_for()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.module === 'mono'", timeout=30_000)
        size = page.evaluate(
            """() => {
              const canvas = document.querySelector('.scene3d__canvas canvas');
              const container = document.querySelector('.scene3d__canvas');
              const rect = canvas.getBoundingClientRect();
              return {w: rect.width, h: rect.height, cw: container.clientWidth, ch: container.clientHeight};
            }"""
        )
        assert abs(size["w"] - size["cw"]) < 1, f"画布宽 {size['w']} 应等于容器宽 {size['cw']}"
        assert abs(size["h"] - size["ch"]) < 1, f"画布高 {size['h']} 应等于容器高 {size['ch']}"
    finally:
        context.close()
        browser.close()
        playwright.stop()


def test_demo_image_plane_shows_projected_board(live_server) -> None:
    """演示模式图像面是按 K/畸变/位姿渲染的标定板成像：光线落点附近同时有深色与浅色像素。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1680, "height": 950})
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.get_by_test_id("scene3d").wait_for()
        page.wait_for_function(
            "window.__CALIBRATE_3D_SCENE__?.module === 'mono' "
            "&& !!window.__CALIBRATE_3D_SCENE__?.imageCanvas "
            "&& (window.__CALIBRATE_3D_SCENE__?.projectionRays?.length ?? 0) === 4",
            timeout=30_000,
        )
        samples = page.evaluate(
            """() => {
              const canvas = window.__CALIBRATE_3D_SCENE__.imageCanvas;
              const context = canvas.getContext('2d');
              const rays = window.__CALIBRATE_3D_SCENE__.projectionRays;
              const values = [];
              for (const ray of rays) {
                for (const [dx, dy] of [[-6, -6], [6, -6], [-6, 6], [6, 6]]) {
                  const x = Math.round(ray.pixel[0] + dx);
                  const y = Math.round(ray.pixel[1] + dy);
                  const data = context.getImageData(x, y, 1, 1).data;
                  values.push(0.299 * data[0] + 0.587 * data[1] + 0.114 * data[2]);
                }
              }
              return values;
            }"""
        )
        assert len(samples) == 16
        assert min(samples) < 100, f"光线落点附近应有深色像素（最小亮度 {min(samples):.0f}）"
        assert max(samples) > 200, f"光线落点附近应有浅色像素（最大亮度 {max(samples):.0f}）"
    finally:
        browser.close()
        playwright.stop()


def test_3d_labels_collect_on_demand_for_debug(live_server) -> None:
    """默认渲染循环不采集标签调试数据；开启调试开关后才按帧采集。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.get_by_test_id("scene3d").wait_for()
        page.get_by_role("tab", name="手眼标定").click()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.module === 'hand_eye'", timeout=30_000)
        page.wait_for_timeout(200)
        labels = page.evaluate("window.__CALIBRATE_3D_LABELS__ ?? []")
        assert labels == [], "默认渲染循环不应采集标签调试数据"
        page.evaluate("window.__CALIBRATE_3D_LABEL_DEBUG_REFERENCE__ = window.__CALIBRATE_3D_LABELS__")
        page.wait_for_timeout(100)
        assert page.evaluate(
            "window.__CALIBRATE_3D_LABEL_DEBUG_REFERENCE__ === window.__CALIBRATE_3D_LABELS__"
        ), "非 debug 分支不应每帧重建标签数组"

        page.evaluate("window.__CALIBRATE_3D_DEBUG__ = true")
        page.wait_for_function("window.__CALIBRATE_3D_LABELS__?.length > 0", timeout=30_000)
        assert len(page.evaluate("window.__CALIBRATE_3D_LABELS__")) > 0
    finally:
        browser.close()
        playwright.stop()


def test_3d_labels_follow_their_anchors_while_orbiting(live_server) -> None:
    """标签是坐标系的注记：旋转时渲染位置必须跟随锚点，不能独立漂移。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        page.add_init_script("window.__CALIBRATE_3D_DEBUG__ = true")
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.wait_for_timeout(500)
        page.get_by_role("button", name="开始使用").click()
        page.get_by_test_id("scene3d").wait_for()
        page.get_by_role("tab", name="手眼标定").click()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.module === 'hand_eye'", timeout=30_000)

        canvas = page.get_by_test_id("scene3d").locator("canvas")
        box = canvas.bounding_box()
        assert box is not None
        center_x = box["x"] + box["width"] / 2
        center_y = box["y"] + box["height"] / 2
        page.mouse.move(center_x, center_y)
        page.mouse.down()
        drift_reports: list[dict[str, object]] = []
        for step in range(8):
            page.mouse.move(center_x - 180 + step * 44, center_y - 70 + step * 18, steps=4)
            page.wait_for_timeout(80)
            labels = page.evaluate("window.__CALIBRATE_3D_LABELS__ ?? []")
            for label in labels:
                drift = ((label["centerX"] - label["anchorX"]) ** 2 + (label["centerY"] - label["anchorY"]) ** 2) ** 0.5
                if drift > 32:
                    drift_reports.append({"step": step, "text": label["text"], "drift": round(drift, 1)})
        page.mouse.up()
        assert not drift_reports, f"旋转时标签脱离 3D 锚点：{drift_reports[:8]}"
    finally:
        browser.close()
        playwright.stop()


def test_scrolling_over_sample_table_scrolls_the_page(live_server) -> None:
    """用户在样本列表上向下滚轮时，页面必须继续向下；列表不应有独立的滚动条。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1366, "height": 768})
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.get_by_test_id("load-sample").wait_for()
        page.get_by_test_id("load-sample").click()
        page.locator(".mono__table-wrap tbody tr").nth(11).wait_for(timeout=30_000)
        page.wait_for_timeout(300)

        table = page.locator(".mono__table-wrap")
        table.hover()  # 先把列表滚入视口，再把指针放到列表上
        before = page.evaluate("document.querySelector('.split__left').scrollTop")
        page.mouse.wheel(0, 400)
        page.wait_for_timeout(250)
        after = page.evaluate("document.querySelector('.split__left').scrollTop")
        inner_scroll = page.evaluate(
            "(() => { const w = document.querySelector('.mono__table-wrap'); return w.scrollHeight - w.clientHeight; })()"
        )
        assert after > before, "在样本列表上向下滚轮时，页面没有继续向下滚动"
        assert inner_scroll < 2, "样本列表不应有独立滚动条（会造成滚动陷阱）"
    finally:
        browser.close()
        playwright.stop()


def test_principle_explains_coordinate_frames_for_every_module(live_server) -> None:
    """原理解析必须把每个方法涉及的坐标系讲清楚，并随模块切换更新。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1680, "height": 950})
    page.add_init_script("window.__CALIBRATE_3D_DEBUG__ = true")
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        mono_section = page.locator(".explainer__section").filter(has_text="坐标系：世界 / 标定板 → 相机 → 图像 → 像素")
        mono_section.wait_for()
        expect(mono_section.locator("p").filter(has_text="相机坐标系")).to_be_visible()
        expect(page.get_by_test_id("frames-diagram").locator("svg")).to_be_visible()

        page.get_by_role("tab", name="九点标定").click()
        nine_section = page.locator(".explainer__section").filter(has_text="坐标系：像素 → 平台")
        nine_section.wait_for()
        expect(nine_section.locator("p").filter(has_text="平台坐标系")).to_be_visible()
        expect(page.get_by_test_id("frames-diagram").locator("svg")).to_be_visible()

        page.get_by_role("tab", name="双目标定").click()
        expect(
            page.locator(".explainer__section").filter(has_text="坐标系：左相机 → 右相机 → 校正")
        ).to_be_visible()

        page.get_by_role("tab", name="手眼标定").click()
        hand_section = page.locator(".explainer__section").filter(has_text="坐标系：基座 → 法兰 → 相机 → 标定板")
        hand_section.wait_for()
        expect(hand_section.locator("p").filter(has_text="基座坐标系")).to_be_visible()
        expect(hand_section.locator("p").filter(has_text="法兰坐标系")).to_be_visible()
        expect(page.get_by_test_id("frames-diagram").locator("svg")).to_be_visible()

        assert page.get_by_text("红 = x").first.is_visible()  # 3D 坐标轴图例
    finally:
        browser.close()
        playwright.stop()


def test_principle_shows_coordinate_system_diagram_per_module(live_server) -> None:
    """每个模块的坐标系小节配一张示意图：链条与坐标轴画出来讲，而不是只靠文字。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1680, "height": 950})
    page.add_init_script("window.__CALIBRATE_3D_DEBUG__ = true")
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()

        diagram = page.get_by_test_id("frames-diagram")
        expect(diagram).to_be_visible()
        mono_diagram = diagram.inner_text()
        assert "像素坐标系" in mono_diagram
        assert "外参" in mono_diagram
        for notation in ("O_w", "O_c", "O-xy", "O-uv"):
            assert notation in mono_diagram, f"坐标系记号缺少 {notation}"
        assert "P_c = R P_w + t" in mono_diagram

        optics = page.get_by_test_id("camera-optics-diagram")
        expect(optics).to_be_visible()
        optics_text = optics.inner_text()
        for token in (
            "光轴 Z_c",
            "光心 O_c",
            "焦距 f",
            "前焦点",
            "后焦点",
            "像距 v",
            "工业相机感光传感器",
            "等效像平面",
            "主点",
            "图像中心",
            "主点偏移",
            "O_uv",
            "虚拟投影面",
            "物理清晰像面",
            "实体感光面位于镜后",
        ):
            assert token in optics_text, f"光学示意图缺少 {token}"

        page.get_by_role("tab", name="九点标定").click()
        assert "平台坐标" in page.get_by_test_id("frames-diagram").inner_text()
        assert "单应 H" in page.get_by_test_id("frames-diagram").inner_text()

        page.get_by_role("tab", name="手眼标定").click()
        hand_diagram = page.get_by_test_id("frames-diagram").inner_text()
        assert "基座" in hand_diagram and "法兰" in hand_diagram and "手眼 X" in hand_diagram

        page.get_by_role("tab", name="双目标定").click()
        stereo_diagram = page.get_by_test_id("frames-diagram").inner_text()
        assert "左相机" in stereo_diagram and "右相机" in stereo_diagram and "基线" in stereo_diagram
    finally:
        browser.close()
        playwright.stop()


def test_3d_result_labels_render_without_hiding(live_server) -> None:
    """3D 中所有固定文字标签都保持显示；用小号浅灰降低视觉干扰。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1680, "height": 950})
    page.add_init_script("window.__CALIBRATE_3D_DEBUG__ = true")
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.get_by_test_id("load-sample").wait_for()
        page.get_by_test_id("load-sample").click()
        page.get_by_test_id("calibrate").click()
        page.get_by_test_id("mono-message").filter(has_text="张氏标定完成").wait_for(timeout=120_000)
        page.get_by_role("tab", name="本次结果").click()
        page.wait_for_function("Array.isArray(window.__CALIBRATE_3D_LABELS__) && window.__CALIBRATE_3D_LABELS__.length > 0", timeout=30_000)
        page.wait_for_timeout(1000)
        boxes = page.evaluate("window.__CALIBRATE_3D_LABELS__")
        assert len(boxes) >= 4, "张氏 3D 结果至少应标出相机、像平面、标定板等关键对象"
        texts = [box["text"] for box in boxes]
        assert any("O_c" in text for text in texts), "3D 应标出相机坐标系 O_c"
        assert any("O-xy" in text for text in texts), "3D 应标出图像坐标系 O-xy"
        assert any("O-uv" in text for text in texts), "3D 应标出像素坐标系 O-uv"
        for index, box in enumerate(boxes):
            assert box["width"] > 0 and box["height"] > 0, f"第 {index} 个标签尺寸无效"
        # apply() 重建会先清空标签 DOM，新标签下一帧才挂回：在同一段 JS 里等非空再返回，避免读到清空态。
        label_styles = page.wait_for_function(
            """() => {
                const styles = Array.from(document.querySelectorAll('[data-label-text] > span')).map((item) => ({
                    text: item.parentElement?.dataset.labelText,
                    fontSize: Number.parseFloat(getComputedStyle(item).fontSize),
                    color: getComputedStyle(item).color,
                    opacity: Number.parseFloat(getComputedStyle(item).opacity),
                    visibility: getComputedStyle(item).visibility,
                }));
                return styles.length ? styles : null;
            }""",
            timeout=30_000,
        ).json_value()
        assert label_styles
        assert all(12 <= style["fontSize"] <= 15 for style in label_styles), "3D 标签字号应适中可读"
        assert all(
            style["color"]
            in (
                "rgb(154, 164, 181)",
                "rgb(78, 205, 196)",
                "rgb(255, 107, 107)",
                "rgb(169, 50, 50)",
                "rgb(46, 125, 50)",
                "rgb(31, 78, 140)",
            )
            for style in label_styles
        ), "普通 3D 标签应使用浅灰；真值、焦点和红/绿/蓝轴标签使用对应颜色"
        assert all(style["visibility"] != "hidden" for style in label_styles), "3D 标签不应隐藏"
        styles_by_text = {style["text"]: style for style in label_styles}
        expected_axis_labels = {
            "X_c": "rgb(169, 50, 50)",
            "Y_c": "rgb(46, 125, 50)",
            "Z_c": "rgb(31, 78, 140)",
            "x": "rgb(169, 50, 50)",
            "y": "rgb(46, 125, 50)",
            "u": "rgb(169, 50, 50)",
            "v": "rgb(46, 125, 50)",
        }
        for text, color in expected_axis_labels.items():
            assert text in styles_by_text, f"缺少坐标系轴标签：{text}"
            assert styles_by_text[text]["color"] == color, f"{text} 标签颜色应为 {color}，实际 {styles_by_text[text]['color']}"
    finally:
        browser.close()
        playwright.stop()


def test_3d_scene_preserves_view_across_rebuilds(live_server) -> None:
    """同一模块内重建场景时保留用户视角，切换模块时才重新拟合。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1680, "height": 950})
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.get_by_test_id("scene3d").wait_for()
        page.wait_for_function("window.__CALIBRATE_3D_VIEW__?.position?.length === 3", timeout=30_000)
        initial = page.evaluate("window.__CALIBRATE_3D_VIEW__")

        page.get_by_role("switch", name="相机本体").click()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.hasCameraBody === false", timeout=30_000)
        rebuilt = page.evaluate("window.__CALIBRATE_3D_VIEW__")
        assert rebuilt["position"] == pytest.approx(initial["position"], abs=1e-6)
        assert rebuilt["target"] == pytest.approx(initial["target"], abs=1e-6)

        page.get_by_role("switch", name="相机本体").click()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.hasCameraBody === true", timeout=30_000)
        restored = page.evaluate("window.__CALIBRATE_3D_VIEW__")
        assert restored["position"] == pytest.approx(initial["position"], abs=1e-6)
    finally:
        browser.close()
        playwright.stop()


def test_3d_scene_has_view_reset_and_presets(live_server) -> None:
    """重置视角回到拟合位；四个预设按钮可以改变相机方向。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1680, "height": 950})
    page.add_init_script("window.__CALIBRATE_3D_DEBUG__ = true")
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.get_by_test_id("scene3d").wait_for()
        page.get_by_role("tab", name="手眼标定").click()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.module === 'hand_eye'", timeout=30_000)
        page.wait_for_function("window.__CALIBRATE_3D_VIEW__?.position?.length === 3", timeout=30_000)
        initial = page.evaluate("window.__CALIBRATE_3D_VIEW__")

        canvas = page.get_by_test_id("scene3d").locator("canvas")
        box = canvas.bounding_box()
        assert box is not None
        center_x = box["x"] + box["width"] / 2
        center_y = box["y"] + box["height"] / 2
        page.mouse.move(center_x, center_y)
        page.mouse.down()
        page.mouse.move(center_x + 180, center_y + 70, steps=6)
        page.mouse.up()
        moved = page.evaluate("window.__CALIBRATE_3D_VIEW__")
        position_delta = sum(abs(a - b) for a, b in zip(moved["position"], initial["position"]))
        assert position_delta > 5, "拖动后相机位置应发生变化"

        page.get_by_test_id("scene3d-reset-view").click()
        page.wait_for_function(
            """(initial) => {
                const view = window.__CALIBRATE_3D_VIEW__;
                const position = Math.hypot(
                    view.position[0] - initial.position[0],
                    view.position[1] - initial.position[1],
                    view.position[2] - initial.position[2],
                );
                const target = Math.hypot(
                    view.target[0] - initial.target[0],
                    view.target[1] - initial.target[1],
                    view.target[2] - initial.target[2],
                );
                return position < 1e-6 && target < 1e-6;
            }""",
            arg=initial,
            timeout=30_000,
        )

        directions = [
            ("scene3d-view-side", "side"),
            ("scene3d-view-three-quarter", "three-quarter"),
            ("scene3d-view-top", "top"),
            ("scene3d-view-behind", "behind"),
        ]
        positions = []
        for test_id, _name in directions:
            page.get_by_test_id(test_id).click()
            page.wait_for_timeout(150)
            positions.append(page.evaluate("window.__CALIBRATE_3D_VIEW__.position"))
        for left, right in zip(positions, positions[1:], strict=False):
            assert sum(abs(a - b) for a, b in zip(left, right)) > 5
        page.get_by_test_id("scene3d-reset-view").click()
        page.wait_for_function("window.__CALIBRATE_3D_VIEW__?.position?.length === 3", timeout=30_000)
        fit_position = page.evaluate("window.__CALIBRATE_3D_VIEW__.position")
        page.get_by_test_id("scene3d-view-three-quarter").click()
        page.wait_for_function("window.__CALIBRATE_3D_VIEW__?.position?.length === 3", timeout=30_000)
        three_quarter_position = page.evaluate("window.__CALIBRATE_3D_VIEW__.position")
        fit_radius = sum(abs(a - b) for a, b in zip(fit_position, initial["target"]))
        preset_radius = sum(abs(a - b) for a, b in zip(three_quarter_position, initial["target"]))
        assert preset_radius == pytest.approx(fit_radius, rel=0.01), (
            f"3/4 预设距离应与 fit 相同：fit={fit_radius}，preset={preset_radius}"
        )
    finally:
        browser.close()
        playwright.stop()


def test_3d_camera_behind_preset_uses_scene_optical_axis(live_server) -> None:
    """“相机背后”必须以场景自身光轴为准：观察者位于光轴负方向。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1680, "height": 950})
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.get_by_test_id("scene3d").wait_for()

        tabs = {
            "mono": "张氏标定",
            "nine_point": "九点标定",
            "stereo": "双目标定",
            "hand_eye": "手眼标定",
        }
        for module, tab in tabs.items():
            page.get_by_role("tab", name=tab).click()
            page.wait_for_function(
                "(state) => window.__CALIBRATE_3D_SCENE__?.module === state.module "
                "&& !!window.__CALIBRATE_3D_SCENE__?.opticalAxis",
                arg={"module": module},
                timeout=30_000,
            )
            info = page.evaluate("window.__CALIBRATE_3D_SCENE__")
            page.get_by_test_id("scene3d-view-behind").click()
            page.wait_for_function("window.__CALIBRATE_3D_VIEW__?.position?.length === 3", timeout=30_000)
            view = page.evaluate("window.__CALIBRATE_3D_VIEW__")
            origin = info["opticalAxis"]["origin"]
            direction = info["opticalAxis"]["direction"]
            delta = [
                view["position"][0] - origin["x"],
                view["position"][1] - origin["y"],
                view["position"][2] - origin["z"],
            ]
            dot = delta[0] * direction["x"] + delta[1] * direction["y"] + delta[2] * direction["z"]
            assert dot < 0, f"{module} 相机背后预设应位于光轴负方向：dot={dot}"
    finally:
        browser.close()
        playwright.stop()


def test_3d_camera_model_has_body_sensor_and_pins(live_server) -> None:
    """四个模块的相机本体都包含前置凸透镜、机身、芯片、感光面和四周引脚。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1680, "height": 950})
    page.add_init_script("window.__CALIBRATE_3D_DEBUG__ = true")
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.get_by_test_id("scene3d").wait_for()

        tabs = {
            "mono": "张氏标定",
            "nine_point": "九点标定",
            "stereo": "双目标定",
            "hand_eye": "手眼标定",
        }
        for module, tab in tabs.items():
            page.get_by_role("tab", name=tab).click()
            page.wait_for_function(
                "(state) => window.__CALIBRATE_3D_SCENE__?.module === state.module "
                "&& !!window.__CALIBRATE_3D_SCENE__?.cameraModel",
                arg={"module": module},
                timeout=30_000,
            )
            model = page.evaluate("window.__CALIBRATE_3D_SCENE__.cameraModel")
            assert model["lens"]["radius"] > 0
            assert model["hasCameraBody"] is True
            assert model["body"]["zFront"] <= model["lens"]["z"] - model["lens"]["halfThickness"] + model["scale"] * 0.05
            assert model["body"]["width"] > 2 * model["lens"]["radius"]
            assert model["body"]["height"] > 2 * model["lens"]["radius"]
            assert model["body"]["zBack"] < model["sensor"]["z"] - model["sensor"]["thickness"] / 2
            assert model["body"]["zFront"] > model["sensor"]["z"] + model["sensor"]["thickness"] / 2
            assert model["body"]["zFront"] < model["imagePlaneZ"]
            assert model["body"]["width"] > model["sensor"]["width"] + 2 * model["sensor"]["pinLength"]
            assert model["body"]["height"] > model["sensor"]["height"] + 2 * model["sensor"]["pinLength"]
            assert 0 < model["sensor"]["gap"] <= model["sensor"]["thickness"]
            assert all(count >= 3 for count in model["pinCount"].values())
            # 镜头座圆柱与机身同截面；透镜整体在圆柱内；机身前端接圆柱后端。
            assert model["mount"]["radius"] * 2 == pytest.approx(model["body"]["width"], abs=1e-9)
            assert model["mount"]["radius"] * 2 == pytest.approx(model["body"]["height"], abs=1e-9)
            assert model["lens"]["radius"] < model["mount"]["radius"]
            assert model["lens"]["z"] - model["lens"]["halfThickness"] >= model["mount"]["zBack"]
            assert model["lens"]["z"] + model["lens"]["halfThickness"] <= model["mount"]["zFront"]
            assert model["body"]["zFront"] == pytest.approx(model["mount"]["zBack"], abs=1e-9)
            # 感光面与等效像平面关于光心对称；焦点按薄透镜公式落在机身之外。
            assert model["sensor"]["z"] == pytest.approx(-model["imagePlaneZ"], abs=1e-9)
            assert 0 < model["focalLength"] < model["imagePlaneZ"]
            assert model["body"]["zBack"] < -model["focalLength"]
            assert model["mount"]["zFront"] - model["body"]["zBack"] < 1.3 * model["imagePlaneZ"] + 0.3 * model["scale"]

        # 前/后焦点带规范记号标签（F 与 F′），跟随相机本体显示。
        page.wait_for_function(
            "Array.isArray(window.__CALIBRATE_3D_LABELS__) && window.__CALIBRATE_3D_LABELS__.length > 0",
            timeout=30_000,
        )
        texts = page.evaluate("window.__CALIBRATE_3D_LABELS__.map((label) => label.text)")
        assert any("F（前焦点）" in text for text in texts), "3D 应标出前焦点 F"
        assert any("F′（后焦点）" in text for text in texts), "3D 应标出后焦点 F′"

        # 焦点标签与所有标签一样受「标签」图层开关管理：关闭后消失，打开后恢复。
        page.get_by_role("switch", name="标签").click()
        page.wait_for_function("window.__CALIBRATE_3D_LABELS__?.length === 0", timeout=30_000)
        page.get_by_role("switch", name="标签").click()
        page.wait_for_function("window.__CALIBRATE_3D_LABELS__?.length > 0", timeout=30_000)

        page.get_by_role("switch", name="相机本体").click()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.hasCameraBody === false", timeout=30_000)
        page.get_by_role("switch", name="相机本体").click()
        page.wait_for_function(
            "window.__CALIBRATE_3D_SCENE__?.hasCameraBody === true "
            "&& !!window.__CALIBRATE_3D_SCENE__?.cameraModel",
            timeout=30_000,
        )
    finally:
        browser.close()
        playwright.stop()


def test_3d_scene_has_complete_frames_camera_layers_and_trace(live_server) -> None:
    """3D 必须画完整坐标系与相机本体，支持图层开关和点追踪计算过程。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1680, "height": 950})
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.get_by_test_id("scene3d").wait_for()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.frameNames?.length > 0", timeout=30_000)
        page.get_by_test_id("scene-layers").wait_for()
        page.get_by_test_id("display-scale-note").wait_for()

        for module, labels in {
            "mono": ["相机坐标系", "标定板坐标系", "像素坐标系"],
            "nine_point": ["相机坐标系", "像素坐标系", "平台坐标系"],
            "stereo": ["左相机坐标系", "右相机坐标系", "左像素坐标系", "右像素坐标系", "标定板坐标系", "校正坐标系"],
            "hand_eye": ["基座坐标系", "法兰坐标系", "相机坐标系", "标定板坐标系", "像素坐标系"],
        }.items():
            page.get_by_role("tab", name={"mono": "张氏标定", "nine_point": "九点标定", "stereo": "双目标定", "hand_eye": "手眼标定"}[module]).click()
            page.wait_for_function(
                "(state) => window.__CALIBRATE_3D_SCENE__?.module === state.module && state.labels.every(name => window.__CALIBRATE_3D_SCENE__.frameNames.includes(name))",
                arg={"module": module, "labels": labels},
                timeout=30_000,
            )
            info = page.evaluate("window.__CALIBRATE_3D_SCENE__")
            assert info["hasCameraBody"], f"{module} 必须显示相机本体"
            if module == "stereo":
                stereo_texts = page.wait_for_function(
                    """() => {
                        const texts = Array.from(document.querySelectorAll('[data-label-text]'))
                            .map((item) => item.dataset.labelText);
                        return texts.length ? texts : null;
                    }""",
                    timeout=30_000,
                ).json_value()
                assert "X_cL" in stereo_texts, "双目 3D 缺少左相机轴标签 X_cL"
                assert "X_cR" in stereo_texts, "双目 3D 缺少右相机轴标签 X_cR"
            if module == "hand_eye":
                hand_eye_texts = page.wait_for_function(
                    """() => {
                        const texts = Array.from(document.querySelectorAll('[data-label-text]'))
                            .map((item) => item.dataset.labelText);
                        return texts.length ? texts : null;
                    }""",
                    timeout=30_000,
                ).json_value()
                assert "X_B" in hand_eye_texts, "手眼 3D 缺少基座轴标签 X_B"
                assert "X_F" in hand_eye_texts, "手眼 3D 缺少法兰轴标签 X_F"
                assert "X_b" in hand_eye_texts, "手眼 3D 缺少标定板轴标签 X_b"

        page.get_by_role("switch", name="相机本体").click()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.hasCameraBody === false")
        page.get_by_role("switch", name="相机本体").click()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.hasCameraBody === true")

        page.get_by_role("tab", name="张氏标定").click()
        page.get_by_test_id("load-sample").click()
        page.get_by_test_id("calibrate").click()
        page.get_by_test_id("mono-message").filter(has_text="张氏标定完成").wait_for(timeout=120_000)
        page.get_by_test_id("run-trace").click()
        trace = page.get_by_test_id("trace-process")
        trace.wait_for()
        assert "板点" in trace.inner_text()
        assert "camera_point" in trace.inner_text()
    finally:
        browser.close()
        playwright.stop()


def test_3d_labels_clip_outside_canvas_without_hiding(live_server) -> None:
    """旋转时标签跟随锚点；超出画布由容器裁剪，不主动隐藏。"""
    playwright_api = pytest.importorskip("playwright.sync_api")
    try:
        playwright = playwright_api.sync_playwright().start()
        browser = playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - 本机无浏览器时跳过
        pytest.skip(f"未安装 Playwright Chromium：{exc}")
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        page.goto(f"http://127.0.0.1:{live_server}/")
        page.get_by_role("button", name="开始使用").click()
        page.get_by_test_id("scene3d").wait_for()
        page.get_by_role("tab", name="手眼标定").click()
        page.wait_for_function("window.__CALIBRATE_3D_SCENE__?.module === 'hand_eye'", timeout=30_000)

        canvas = page.get_by_test_id("scene3d").locator("canvas")
        box = canvas.bounding_box()
        assert box is not None
        center_x = box["x"] + box["width"] / 2
        center_y = box["y"] + box["height"] / 2
        page.mouse.move(center_x, center_y)
        page.mouse.down()
        for step in range(8):
            page.mouse.move(center_x - 180 + step * 44, center_y - 70 + step * 18, steps=4)
            page.wait_for_timeout(80)
        page.mouse.up()
        hidden = page.evaluate(
            """Array.from(document.querySelectorAll('[data-label-text]'))
                .filter((item) => getComputedStyle(item).visibility === 'hidden')
                .map((item) => item.dataset.labelText)"""
        )
        assert not hidden, f"旋转时 3D 标签被隐藏：{hidden[:8]}"
    finally:
        browser.close()
        playwright.stop()
