from __future__ import annotations

import os
import re
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGED_EXE = ROOT / "dist" / "CalibrateTool" / "CalibrateTool.exe"
PACKAGED_CTI_DIR = ROOT / "dist" / "CalibrateTool" / "_internal" / "cti"
PACKAGED_WEB_DIST = ROOT / "dist" / "CalibrateTool" / "_internal" / "web_dist"


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def test_spec_bundles_vendor_cti_producers_and_web_dist() -> None:
    """打包规格必须把 cti/ 里的厂商 producer 与前端产物一起分发。"""
    spec = (ROOT / "CalibrateTool.spec").read_text(encoding="utf-8")
    assert "*.cti" in spec and "cti_datas" in spec
    assert "web_dist" in spec
    assert "uvicorn.protocols.websockets" in spec  # uvicorn 的后端是动态导入的


@pytest.mark.skipif(not PACKAGED_EXE.exists(), reason="尚未打包 exe")
def test_packaged_exe_smoke_reports_web_stack_and_cti() -> None:
    environment = os.environ.copy()
    environment.pop("CALIBRATE_TOOL_CTI_DIR", None)
    process = subprocess.run(
        [str(PACKAGED_EXE), "--smoke"],
        cwd=ROOT,
        env=environment,
        timeout=60,
        check=False,
        capture_output=True,
        text=True,
    )
    assert process.returncode == 0, process.stdout + process.stderr
    assert re.search(r"CTI producers: (\d+)", process.stdout), process.stdout
    assert "Traceback" not in process.stderr, process.stderr


@pytest.mark.skipif(not PACKAGED_EXE.exists(), reason="尚未打包 exe")
def test_packaged_exe_serves_http_api_and_frontend() -> None:
    """用户场景：双击 exe（这里用固定端口 + 不开浏览器代替交互）后，浏览器能拿到页面和 API。"""
    port = _free_port()
    environment = os.environ.copy()
    environment.pop("CALIBRATE_TOOL_CTI_DIR", None)
    process = subprocess.Popen(
        [str(PACKAGED_EXE), "--port", str(port), "--no-browser", "--data-root", str(ROOT / ".test-tmp-exe-data")],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 60
        body = None
        while time.monotonic() < deadline:
            if process.poll() is not None:
                stdout, stderr = process.communicate()
                raise AssertionError(f"exe 启动即退出：{stdout}\n{stderr}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/docs", timeout=2) as response:
                    if response.status == 200:
                        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as page:
                            body = page.read().decode("utf-8", "replace")
                        break
            except OSError:
                time.sleep(0.5)
        assert body is not None, "服务在 60 秒内未就绪"
        assert "<html" in body.lower()
        if PACKAGED_WEB_DIST.exists():
            assert "前端尚未构建" not in body
    finally:
        if process.poll() is None:
            process.kill()
        stdout, stderr = process.communicate(timeout=20)
    assert "Traceback" not in stderr, stderr


@pytest.mark.skipif(not PACKAGED_EXE.exists(), reason="尚未打包 exe")
def test_packaged_exe_shows_port_prompt_before_waiting_for_input() -> None:
    """双击场景：没有 --port 时控制台必须先显示启动端口提示，再等待回车。"""
    port = _free_port()
    environment = os.environ.copy()
    environment.pop("CALIBRATE_TOOL_CTI_DIR", None)
    process = subprocess.Popen(
        [str(PACKAGED_EXE), "--no-browser", "--data-root", str(ROOT / ".test-tmp-exe-data")],
        cwd=ROOT,
        env=environment,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdin is not None
        process.stdin.write(f"{port}\n")
        process.stdin.flush()
        deadline = time.monotonic() + 60
        ready = False
        while time.monotonic() < deadline:
            if process.poll() is not None:
                stdout, stderr = process.communicate()
                raise AssertionError(f"exe 启动即退出：{stdout}\n{stderr}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/docs", timeout=2):
                    ready = True
                    break
            except OSError:
                time.sleep(0.5)
        assert ready, "输入空闲端口后服务未启动"
    finally:
        if process.poll() is None:
            process.kill()
        stdout, stderr = process.communicate(timeout=20)
    assert "请输入启动端口" in stdout, stdout
    assert "已被占用" not in stdout, stdout
