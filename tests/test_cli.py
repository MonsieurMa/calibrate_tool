from __future__ import annotations

import io

import pytest

from calibrate_tool import app as app_module
from calibrate_tool.app import DEFAULT_PORT, choose_port, lan_urls, main


class _FakeServer:
    """系统边界替身：记录 uvicorn 收到的参数，立即返回。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    def __call__(self, application, host: str, port: int) -> None:
        self.calls.append((host, port))


class _ConsoleRecorder:
    """模拟真实控制台：write 不会自动展示，flush 后才能被用户看到。"""

    def __init__(self) -> None:
        self.text = ""
        self.flush_count = 0

    def write(self, value: str) -> int:
        self.text += value
        return len(value)

    def flush(self) -> None:
        self.flush_count += 1


def test_port_prompt_uses_default_on_empty_input() -> None:
    answer = io.StringIO("\n")
    port = choose_port(answer.readline, DEFAULT_PORT, is_free=lambda _port: True, writer=lambda _msg: None)
    assert port == DEFAULT_PORT == 18567


def test_port_prompt_reasks_while_port_is_busy() -> None:
    """第二次双击 exe：默认端口被占用时提示重新输入，不静默顺延。"""
    answer = io.StringIO("\n\nabc\n18600\n")
    messages: list[str] = []
    busy = {DEFAULT_PORT, 18600 - 1}
    port = choose_port(answer.readline, DEFAULT_PORT, is_free=lambda value: value not in busy, writer=messages.append)
    assert port == 18600
    assert any("已被占用" in message for message in messages)
    assert any("请输入数字" in message for message in messages)


def test_port_prompt_is_visible_before_waiting_for_input(tmp_path, monkeypatch) -> None:
    """双击 exe 后，端口提示必须先显示再等待输入；不能留在 stdout 缓冲区里。"""
    server = _FakeServer()
    monkeypatch.setattr(app_module, "default_server_factory", lambda: server)
    monkeypatch.setattr(app_module, "open_browser_when_ready", lambda url, port: None)
    monkeypatch.setattr(app_module, "setup_logging", lambda directory: None)
    monkeypatch.setattr(app_module, "is_port_free", lambda port, host="0.0.0.0": True)
    out = _ConsoleRecorder()
    reads_at_flush_count: list[int] = []

    class _Input:
        def readline(self) -> str:
            reads_at_flush_count.append(out.flush_count)
            return "\n"

    code = main(["--data-root", str(tmp_path), "--no-browser"], stdin=_Input(), stdout=out)
    assert code == 0
    assert "请输入启动端口" in out.text
    assert reads_at_flush_count == [1], "等待输入时端口提示尚未 flush，控制台会保持空白"


def test_lan_urls_cover_every_interface() -> None:
    addresses = {"lo": "127.0.0.1", "eth0": "192.168.0.5", "wlan0": "10.0.0.8"}
    urls = lan_urls("0.0.0.0", 18567, addresses=lambda: addresses)
    assert urls == ["http://127.0.0.1:18567/", "http://192.168.0.5:18567/", "http://10.0.0.8:18567/"]
    assert lan_urls("127.0.0.1", 18567) == ["http://127.0.0.1:18567/"]


def test_serve_starts_server_on_chosen_port_without_prompt_and_opens_browser(tmp_path, monkeypatch) -> None:
    server = _FakeServer()
    opened: list[tuple[str, int]] = []
    monkeypatch.setattr(app_module, "default_server_factory", lambda: server)
    monkeypatch.setattr(app_module, "open_browser_when_ready", lambda url, port: opened.append((url, port)))
    monkeypatch.setattr(app_module, "setup_logging", lambda directory: None)

    code = main(["--data-root", str(tmp_path), "--port", "18599", "--host", "0.0.0.0"])
    assert code == 0
    assert server.calls == [("0.0.0.0", 18599)]
    assert opened and opened[0][1] == 18599
    assert opened[0][0] == "http://127.0.0.1:18599/"


def test_serve_without_port_prompts_on_stdin(tmp_path, monkeypatch) -> None:
    server = _FakeServer()
    monkeypatch.setattr(app_module, "default_server_factory", lambda: server)
    monkeypatch.setattr(app_module, "open_browser_when_ready", lambda url, port: None)
    monkeypatch.setattr(app_module, "setup_logging", lambda directory: None)
    monkeypatch.setattr(app_module, "is_port_free", lambda port, host="0.0.0.0": port != 18567)
    out = io.StringIO()

    code = main(["--data-root", str(tmp_path), "--no-browser"], stdin=io.StringIO("\n18601\n"), stdout=out)
    assert code == 0
    assert server.calls == [("0.0.0.0", 18601)]
    assert "18567" in out.getvalue()  # 提示里告诉了用户默认端口被占用


def test_smoke_reports_web_stack_without_qt(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(app_module, "setup_logging", lambda directory: None)
    assert main(["--smoke", "--data-root", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert "fastapi" in output and "uvicorn" in output and "opencv" in output
    assert "PySide6" not in output


def test_discover_subcommand_still_available() -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["discover", "--help"])
    assert exc_info.value.code == 0
