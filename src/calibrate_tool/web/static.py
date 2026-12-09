from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

PLACEHOLDER = """<!doctype html>
<html lang="zh"><head><meta charset="utf-8"><title>calibrate-tool</title>
<style>body{font-family:system-ui,sans-serif;max-width:640px;margin:80px auto;color:#3d4451}</style></head>
<body><h1>标定工具服务已启动</h1>
<p>前端尚未构建（缺少 <code>web_dist/index.html</code>）。在项目目录执行 <code>npm --prefix web run build</code> 生成前端。</p>
<p>接口文档：<a href="/api/docs">/api/docs</a></p></body></html>"""


def web_dist_dir() -> Path:
    """源码运行：项目根目录 ``web_dist/``；PyInstaller：``_internal/web_dist/``。"""
    bundle_root = None
    if getattr(sys, "frozen", False):
        bundle_root = getattr(sys, "_MEIPASS", None)  # PyInstaller one-dir：数据文件在 _internal/ 下
    if bundle_root:
        return Path(bundle_root) / "web_dist"
    return Path(__file__).resolve().parents[3] / "web_dist"


def install_static(app: FastAPI, web_dist: Path | None = None) -> None:
    dist = web_dist or web_dist_dir()
    index = dist / "index.html"

    if not index.is_file():
        @app.get("/", include_in_schema=False)
        def placeholder() -> HTMLResponse:
            return HTMLResponse(PLACEHOLDER)

        return

    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{path:path}", include_in_schema=False, response_model=None)
    def frontend(path: str) -> FileResponse | JSONResponse | HTMLResponse:
        if path.startswith(("api/", "ws/")):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(dist.resolve()):
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
