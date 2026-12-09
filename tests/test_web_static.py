from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from calibrate_tool.web.app import create_app
from calibrate_tool.web.static import install_static


def _app_with_dist(tmp_path: Path):
    dist = tmp_path / "web_dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>app-shell</body></html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('shell')", encoding="utf-8")
    app = create_app(tmp_path / "data")
    install_static(app, dist)
    return TestClient(app)


def test_static_hosting_serves_spa_fallback_and_json_404_for_api(tmp_path) -> None:
    """前端路由回退到 index.html；未知 /api/* 仍是 JSON 404，不能被前端吞掉。"""
    client = _app_with_dist(tmp_path)
    assert "app-shell" in client.get("/").text
    assert "app-shell" in client.get("/some/deep/route").text
    assert client.get("/assets/app.js").text == "console.log('shell')"

    missing_api = client.get("/api/definitely-not-a-route")
    assert missing_api.status_code == 404
    assert missing_api.headers["content-type"].startswith("application/json")
    assert missing_api.json() == {"detail": "Not Found"}


def test_static_hosting_explains_when_frontend_is_not_built(tmp_path) -> None:
    app = create_app(tmp_path / "data")
    install_static(app, tmp_path / "missing-web-dist")
    body = TestClient(app).get("/").text
    assert "前端尚未构建" in body
    assert "/api/docs" in body
