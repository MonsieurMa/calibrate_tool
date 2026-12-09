#!/usr/bin/env python3
"""OpenCV 相机最小验证脚本：发现相机并抓取一帧。

用法示例：
    python scripts/discover_camera_grab_frame.py --list
    python scripts/discover_camera_grab_frame.py
    python scripts/discover_camera_grab_frame.py --camera 0 --backend msmf --save frame.bmp

这个脚本只验证“能不能发现、能不能打开、能不能取一帧”，不是最终采集服务。
"""

from __future__ import annotations

import argparse
import platform
import sys
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import cv2

try:
    from cv2_enumerate_cameras import enumerate_cameras
except ImportError:
    enumerate_cameras = None


@dataclass(frozen=True)
class DiscoveredCamera:
    index: int
    backend: int
    backend_name: str
    name: str
    source: str


BACKEND_NAMES = {
    getattr(cv2, "CAP_ARAVIS", 2100): "aravis",
    getattr(cv2, "CAP_V4L2", 200): "v4l2",
    getattr(cv2, "CAP_MSMF", 1400): "msmf",
    getattr(cv2, "CAP_DSHOW", 700): "dshow",
    getattr(cv2, "CAP_AVFOUNDATION", 1200): "avfoundation",
    getattr(cv2, "CAP_ANY", 0): "any",
}

BACKEND_ALIASES = {value: key for key, value in BACKEND_NAMES.items()}


def backend_name(value: int) -> str:
    return BACKEND_NAMES.get(value, f"backend_{value}")


def default_backends() -> list[int]:
    """按平台返回值得尝试的 OpenCV 采集后端。"""
    system = platform.system()
    if system == "Windows":
        return [cv2.CAP_MSMF, cv2.CAP_DSHOW]
    if system == "Linux":
        # Aravis 用于 GigE Vision；V4L2 用于 UVC/普通 USB 相机。
        return [cv2.CAP_ARAVIS, cv2.CAP_V4L2]
    if system == "Darwin":
        return [cv2.CAP_AVFOUNDATION]
    return [cv2.CAP_ANY]


def parse_backend(value: str) -> int:
    if value.isdigit():
        return int(value)
    try:
        return BACKEND_ALIASES[value.lower()]
    except KeyError as exc:
        choices = ", ".join(BACKEND_NAMES.values())
        raise argparse.ArgumentTypeError(f"未知后端 {value!r}；可用：{choices}") from exc


def enumerate_with_package(backend: int) -> Iterator[DiscoveredCamera]:
    """用 cv2-enumerate-cameras 获取友好名称；当前主要覆盖 Windows MSMF/DShow。"""
    if enumerate_cameras is None:
        return
    try:
        cameras = list(enumerate_cameras(backend))
    except Exception as exc:  # 枚举插件失败不应阻断探测试相机。
        print(f"  枚举后端 {backend_name(backend)} 失败：{exc}", file=sys.stderr)
        return
    for item in cameras:
        yield DiscoveredCamera(
            index=item.index,
            backend=backend,
            backend_name=backend_name(backend),
            name=item.name,
            source="cv2-enumerate-cameras",
        )


def enumerate_by_opening(
    backend: int,
    indices: Sequence[int],
    width: int | None,
    height: int | None,
    timeout_ms: int,
) -> Iterator[DiscoveredCamera]:
    """逐个打开索引来探测；给无枚举器的后端（如 Linux Aravis）兜底。"""
    for index in indices:
        cap = open_capture(index, backend, width, height, timeout_ms)
        if cap is not None:
            cap.release()
            yield DiscoveredCamera(
                index=index,
                backend=backend,
                backend_name=backend_name(backend),
                name=f"camera {index}",
                source="VideoCapture.open",
            )


def discover(
    requested_backend: int | None,
    max_index: int,
    width: int | None,
    height: int | None,
    timeout_ms: int,
) -> list[DiscoveredCamera]:
    backends = [requested_backend] if requested_backend is not None else default_backends()
    found: list[DiscoveredCamera] = []
    seen: set[tuple[int, int]] = set()
    probe_indices = list(range(max_index))

    for backend in backends:
        print(f"正在探测后端：{backend_name(backend)} ({backend})")
        cameras: Iterator[DiscoveredCamera]
        if requested_backend is None and enumerate_cameras is not None:
            cameras = enumerate_with_package(backend)
        else:
            cameras = enumerate_by_opening(
                backend, probe_indices, width, height, timeout_ms
            )

        for camera in cameras:
            key = (camera.index, camera.backend)
            if key in seen:
                continue
            seen.add(key)
            found.append(camera)
            print(f"  发现 {camera.index}: {camera.name} [{camera.backend_name}]")

    if not found:
        print("  未发现可打开的相机。")
    return found


def open_capture(
    index: int,
    backend: int,
    width: int | None,
    height: int | None,
    timeout_ms: int,
) -> cv2.VideoCapture | None:
    """打开相机；失败时返回 None，不抛异常。"""
    params: list[int] = []
    if hasattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC"):
        params.extend([cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, timeout_ms])
    try:
        cap = cv2.VideoCapture(index, backend, params)
    except Exception as exc:
        print(f"  打开 {backend_name(backend)}:{index} 异常：{exc}", file=sys.stderr)
        return None

    if not cap.isOpened():
        cap.release()
        return None

    if width is not None:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    if height is not None:
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    return cap


def grab_one_frame(
    index: int,
    backend: int,
    width: int | None,
    height: int | None,
    timeout_ms: int,
    discard_stale: bool,
) -> tuple[cv2.MatLike | None, dict[str, object]]:
    cap = open_capture(index, backend, width, height, timeout_ms)
    if cap is None:
        return None, {}

    props = {
        "backend": backend_name(backend),
        "requested_width": cap.get(cv2.CAP_PROP_FRAME_WIDTH),
        "requested_height": cap.get(cv2.CAP_PROP_FRAME_HEIGHT),
    }
    if hasattr(cap, "getBackendName"):
        try:
            props["opencv_backend_name"] = cap.getBackendName()
        except Exception:
            pass

    frame = None
    if discard_stale:
        # 有些 USB/工业相机首帧是驱动缓存帧，丢弃一次后再取。
        cap.grab()
    ok, frame = cap.read()
    props["width"] = 0 if frame is None else frame.shape[1]
    props["height"] = 0 if frame is None else frame.shape[0]
    props["channels"] = 0 if frame is None else frame.shape[2] if frame.ndim == 3 else 1
    props["dtype"] = "none" if frame is None else str(frame.dtype)
    cap.release()
    return frame if ok else None, props


def save_bmp(frame: cv2.MatLike, path: str) -> None:
    params = [cv2.IMWRITE_BMP_COMPRESSION, cv2.IMWRITE_BMP_COMPRESSION_RGB]
    if not cv2.imwrite(path, frame, params):
        raise RuntimeError(f"BMP 写入失败：{path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="OpenCV 最小相机发现和取帧验证脚本")
    parser.add_argument("--list", action="store_true", help="只列出相机，不取帧")
    parser.add_argument("--camera", type=int, default=0, help="相机索引，默认 0")
    parser.add_argument(
        "--backend",
        type=parse_backend,
        default=None,
        help="采集后端：aravis/v4l2/msmf/dshow/avfoundation/any 或数字 ID",
    )
    parser.add_argument("--width", type=int, default=None, help="请求的图像宽度")
    parser.add_argument("--height", type=int, default=None, help="请求的图像高度")
    parser.add_argument(
        "--timeout-ms", type=int, default=3000, help="打开相机超时，默认 3000 ms"
    )
    parser.add_argument(
        "--probe-count", type=int, default=5, help="无友好枚举时探测 0..N-1，默认 5"
    )
    parser.add_argument("--save", metavar="PATH.bmp", help="把抓到的帧保存为未压缩 BMP")
    parser.add_argument(
        "--no-discard-stale", action="store_true", help="不丢弃可能缓存的首帧"
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cameras = discover(
        requested_backend=args.backend,
        max_index=max(1, args.probe_count),
        width=args.width,
        height=args.height,
        timeout_ms=args.timeout_ms,
    )

    if args.list:
        return 0 if cameras else 1

    backend = args.backend
    if backend is None:
        preferred = default_backends()
        matching = [item for item in cameras if item.backend in preferred]
        if matching:
            backend = matching[0].backend
        elif cameras:
            backend = cameras[0].backend
        else:
            backend = preferred[0]

    started = time.perf_counter()
    frame, props = grab_one_frame(
        index=args.camera,
        backend=backend,
        width=args.width,
        height=args.height,
        timeout_ms=args.timeout_ms,
        discard_stale=not args.no_discard_stale,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000

    print(f"相机：{args.camera}")
    for key, value in props.items():
        print(f"  {key}: {value}")
    print(f"耗时：{elapsed_ms:.1f} ms")

    if frame is None:
        print("取帧失败。", file=sys.stderr)
        return 1

    print(f"取帧成功：shape={frame.shape}, dtype={frame.dtype}")
    if args.save:
        save_bmp(frame, args.save)
        print(f"已保存未压缩 BMP：{args.save}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
