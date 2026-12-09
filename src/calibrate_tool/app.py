from __future__ import annotations

import argparse
import logging
import socket
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path

from .config import (
    AppConfig,
    collect_cti_files,
    default_config,
    default_cti_dir,
    parse_cti_dirs,
)
from .logging_setup import setup_logging

DEFAULT_PORT = 18567
LOGGER = logging.getLogger(__name__)


def is_port_free(port: int, host: str = "0.0.0.0") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError:
            return False
    return True


def choose_port(
    reader: Callable[[], str | None],
    default: int,
    is_free: Callable[[int], bool],
    writer: Callable[[str], None] = print,
) -> int:
    """启动时询问端口：回车用默认值；被占用就提示重输，不静默顺延。"""
    writer(f"请输入启动端口（回车使用 {default}）：")
    while True:
        text = (reader() or "").strip()
        if not text:
            port = default
        elif text.isdigit():
            port = int(text)
        else:
            writer("请输入数字端口: ")
            continue
        if is_free(port):
            return port
        writer(f"端口 {port} 已被占用（可能已有实例在运行），请输入其他端口: ")


def interface_addresses() -> dict[str, str]:
    """跨平台列出本机 IPv4：主机名解析 + 默认路由 UDP 探测（不发包）。"""
    addresses: dict[str, str] = {}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addresses.setdefault(info[4][0], info[4][0])
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 1))
            addresses.setdefault(probe.getsockname()[0], probe.getsockname()[0])
    except OSError:
        pass
    return addresses


def lan_urls(host: str, port: int, addresses: Callable[[], dict[str, str]] | None = None) -> list[str]:
    if host not in ("0.0.0.0", "::", ""):
        return [f"http://{host}:{port}/"]
    found = (addresses or interface_addresses)()
    ordered = dict.fromkeys(["127.0.0.1", *found.values()])
    return [f"http://{ip}:{port}/" for ip in ordered]


def default_server_factory() -> Callable[[object, str, int], None]:
    import uvicorn

    def run(application, host: str, port: int) -> None:
        uvicorn.run(application, host=host, port=port, log_level="info", ws_ping_interval=None, ws_ping_timeout=None)

    return run


def open_browser_when_ready(url: str, port: int, opener: Callable[[str], object] | None = None) -> None:
    """等服务真正监听后再打开浏览器；无显示环境的 Linux 上静默跳过。"""

    def worker() -> None:
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline and is_port_free(port):
            time.sleep(0.1)
        try:
            if not (opener or webbrowser.open)(url):
                LOGGER.warning("没有可用的浏览器，请手动访问 %s", url)
        except Exception as exc:  # 浏览器打不开不能影响服务
            LOGGER.warning("打开浏览器失败：%s，请手动访问 %s", exc, url)

    threading.Thread(target=worker, name="open-browser", daemon=True).start()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="calibrate-tool", description="机器视觉标定工具（Web UI）")
    parser.add_argument("--data-root", help="覆盖可移植数据目录")
    parser.add_argument("--smoke", action="store_true", help="验证 Web 依赖可加载后立即退出；用于打包部署检查")
    parser.add_argument(
        "--cti-dir",
        default=None,
        help=("GenICam/CTI producer 目录，可用“;”分隔多个厂商目录；" f"默认自动查找（当前解析为 {default_cti_dir()}）"),
    )
    parser.add_argument("--host", default="0.0.0.0", help="绑定地址，默认 0.0.0.0 供局域网访问")
    parser.add_argument("--port", type=int, default=None, help=f"固定端口；不填则在启动时询问（默认 {DEFAULT_PORT}）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--simulator", action="store_true", help="调试：允许选择模拟相机")
    cti_option = argparse.ArgumentParser(add_help=False)
    cti_option.add_argument("--cti-dir", default=argparse.SUPPRESS, help="GenICam/CTI producer 目录")
    subparsers = parser.add_subparsers(dest="command")
    discover = subparsers.add_parser("discover", help="发现 GenICam 与 OpenCV 可打开的相机", parents=[cti_option])
    discover.add_argument("--probe-count", type=int, default=5)
    subparsers.add_parser("serve", help="启动 Web 服务（默认命令）", parents=[cti_option])
    return parser


def main(argv: list[str] | None = None, *, stdin=None, stdout=None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    cti_dir = getattr(args, "cti_dir", None)
    data_root: AppConfig = default_config()
    if getattr(args, "data_root", None):
        data_root = AppConfig(Path(args.data_root))
    out = stdout or sys.stdout
    if args.smoke:
        import cv2
        import fastapi
        import numpy
        import uvicorn

        setup_logging(data_root.logs_dir)
        cti_dirs = parse_cti_dirs(cti_dir) if cti_dir else [default_cti_dir()]
        cti_paths = collect_cti_files(cti_dirs)
        # 输出保持 ASCII，避免打包后控制台代码页差异导致乱码/解析失败。
        print(f"fastapi {fastapi.__version__} uvicorn {uvicorn.__version__} opencv {cv2.__version__} numpy {numpy.__version__} OK")
        print(f"CTI dirs: {'; '.join(str(item) for item in cti_dirs)}")
        print(f"CTI producers: {len(cti_paths)}")
        return 0
    if args.command == "discover":
        from .acquisition import discover_cameras
        from .genicam_camera import list_genicam_devices

        setup_logging(data_root.logs_dir)
        found_any = False
        cti_dirs = parse_cti_dirs(cti_dir) if cti_dir else [default_cti_dir()]
        cti_paths = collect_cti_files(cti_dirs)
        if cti_paths:
            try:
                devices = list_genicam_devices(cti_paths)
                for device in devices:
                    found_any = True
                    print(
                        f"genicam {device.index}: {device.display_name} "
                        f"[{device.transport_layer}] {device.vendor} {device.model} "
                        f"serial={device.serial_number}"
                    )
            except Exception as exc:
                LOGGER.exception("GenICam 枚举失败")
                print(f"GenICam 枚举失败：{exc}")
        else:
            print(f"未找到 CTI producer（目录：{'; '.join(str(item) for item in cti_dirs)}）")
        cameras = discover_cameras(max_index=args.probe_count)
        for camera in cameras:
            found_any = True
            print(f"{camera.index}: {camera.name} [{camera.backend_name}]")
        return 0 if found_any else 1

    # 默认命令：serve
    setup_logging(data_root.logs_dir)
    reader = (stdin or sys.stdin).readline
    def prompt(text: str) -> None:
        out.write(text)
        out.flush()

    port = args.port if args.port is not None else choose_port(reader, DEFAULT_PORT, is_port_free, writer=prompt)
    from .web.app import create_app
    from .web.static import install_static

    application = create_app(
        data_root.data_root, cti_dir_text=cti_dir, simulator_enabled=bool(args.simulator)
    )
    install_static(application)
    urls = lan_urls(args.host, port)
    print("标定工具已启动，可用地址：", file=out)
    for url in urls:
        print(f"  {url}", file=out)
    print("关闭此窗口或按 Ctrl+C 结束服务。", file=out)
    if not args.no_browser:
        open_browser_when_ready(urls[0], port)
    try:
        default_server_factory()(application, args.host, port)
    except KeyboardInterrupt:
        print("\n已停止。", file=out)
    return 0
