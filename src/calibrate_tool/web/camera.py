from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocketDisconnect

from ..acquisition import BACKEND_NAMES, default_backends, open_camera, save_bmp_raw
from ..config import collect_cti_files
from ..models import BoardConfig
from ..session import utc_now
from .deps import require_user
from .preview import CameraFrame, build_frame
from .preview_protocol import encode_preview_message
from .users import User

LEASE_TTL_S = 10.0
LOGGER = logging.getLogger(__name__)

router = APIRouter(prefix="/api/camera", tags=["camera"])
ws_router = APIRouter(prefix="/ws/camera")


class FrameSource(Protocol):
    """采集层最小接口：OpenCV VideoCapture / GenICamCamera / SimulatedCamera 都满足。"""

    def read(self) -> tuple[bool, np.ndarray | None]: ...

    def release(self) -> None: ...


@dataclass(slots=True, frozen=True)
class DeviceRef:
    kind: str  # opencv | genicam | simulator
    index: int = 0
    backend: str = ""
    label: str = ""


class CameraBusy(Exception):
    def __init__(self, holder_label: str) -> None:
        super().__init__(f"相机被 {holder_label} 占用，请稍后重试")
        self.holder_label = holder_label


class NotLeasing(Exception):
    def __init__(self) -> None:
        super().__init__("当前未占用相机，请先启动实时流")


class CameraNotReady(Exception):
    def __init__(self) -> None:
        super().__init__("相机尚未出帧，请稍后重试")


DeviceOpener = Callable[[DeviceRef, BoardConfig], FrameSource]
DeviceLister = Callable[[list[Path], bool], list[dict]]


def default_device_lister(cti_dirs: Callable[[], list[Path]], simulator_enabled: bool) -> DeviceLister:
    """枚举设备：GenTL/CTI 工业相机优先，OpenCV 后端回退，模拟相机仅在调试模式出现。"""

    def list_devices(cti_dir_list: list[Path], simulator: bool) -> list[dict]:
        devices: list[dict] = []
        cti_paths = collect_cti_files(cti_dir_list)
        if cti_paths:
            try:
                from ..genicam_camera import list_genicam_devices

                for info in list_genicam_devices(cti_paths):
                    devices.append(
                        asdict(DeviceRef("genicam", int(info.index), info.transport_layer, info.display_name))
                    )
            except Exception as exc:  # 枚举失败不能阻塞整个列表
                LOGGER.warning("GenTL 枚举失败：%s", exc)
        try:
            from ..acquisition import discover_cameras

            for camera in discover_cameras():
                devices.append(asdict(DeviceRef("opencv", int(camera.index), camera.backend_name, camera.name)))
        except Exception as exc:
            LOGGER.warning("OpenCV 相机枚举失败：%s", exc)
        return devices

    return list_devices


def default_device_opener(cti_dirs: Callable[[], list[Path]], simulator_enabled: bool) -> DeviceOpener:
    """生产用打开器：GenTL/CTI 优先，OpenCV VideoCapture 回退，模拟相机仅调试模式。"""

    def open(device: DeviceRef, board_config: BoardConfig) -> FrameSource:
        if device.kind == "simulator":
            if not simulator_enabled:
                raise RuntimeError("模拟相机仅在调试模式（--simulator）下可用")
            from ..simulator import SimulatedCamera

            return SimulatedCamera(board_config)
        if device.kind == "genicam":
            from ..genicam_camera import GenICamCamera

            cti_paths = collect_cti_files(cti_dirs())
            if not cti_paths:
                raise RuntimeError("未找到 CTI producer，请先在相机面板设置 CTI 目录")
            return GenICamCamera(cti_paths, device.index)
        backend_codes = {name: code for code, name in BACKEND_NAMES.items()}
        return open_camera(device.index, backend_codes.get(device.backend, default_backends()[0]))

    return open


@dataclass(slots=True)
class Lease:
    user_id: str
    label: str
    ip: str
    device: DeviceRef
    acquired_at: float
    last_heartbeat: float


class _AcquisitionThread(threading.Thread):
    """后台取帧：检测标定板、生成预览帧；与 ADR-0011 的后台检测线程一致，只是不再依赖 Qt。"""

    def __init__(self, hub: CameraHub, source: FrameSource) -> None:
        super().__init__(name="camera-acquisition", daemon=True)
        self._hub = hub
        self._source = source
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        consecutive_failures = 0
        while not self._stop.is_set():
            try:
                ok, frame = self._source.read()
            except Exception:  # 相机异常不能杀死服务线程
                ok, frame = False, None
            if self._stop.is_set():
                break
            if not ok or frame is None:
                consecutive_failures += 1
                self._stop.wait(min(2.0, 0.2 * consecutive_failures))
                continue
            consecutive_failures = 0
            self._hub._publish(frame)
            # 真实相机的 read() 会阻塞到下一帧；替身/模拟器即时返回时避免空转。
            self._stop.wait(0.001)


class CameraHub:
    """服务端共享的“当前相机”：独占占用，断线/心跳超时自动释放。"""

    def __init__(
        self,
        opener: DeviceOpener,
        clock: Callable[[], float] | None = None,
        lease_ttl_s: float = LEASE_TTL_S,
    ) -> None:
        self._opener = opener
        self._clock = clock or time.monotonic
        self._ttl = lease_ttl_s
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._lease: Lease | None = None
        self._source: FrameSource | None = None
        self._thread: _AcquisitionThread | None = None
        self._frame: CameraFrame | None = None
        self._viewers: dict[str, int] = {}  # user_id → 活跃预览连接数
        self.board_config = BoardConfig()
        self.min_board_area_ratio = 0.08

    def _close_locked(self) -> None:
        if self._thread is not None:
            self._thread.stop()
            self._thread = None
        if self._source is not None:
            try:
                self._source.release()
            finally:
                self._source = None
        self._lease = None
        self._frame = None

    def _publish(self, raw: np.ndarray) -> None:
        with self._cond:
            if self._lease is None:
                return
            seq = self._frame.seq + 1 if self._frame is not None else 1
            self._frame = build_frame(seq, raw, self.board_config, self.min_board_area_ratio)
            self._cond.notify_all()

    def wait_for_frame(self, timeout_s: float = 3.0) -> CameraFrame | None:
        with self._cond:
            if self._frame is None:
                self._cond.wait(timeout_s)
            return self._frame

    def latest(self) -> CameraFrame | None:
        with self._lock:
            return self._frame

    def _expire_if_stale(self) -> None:
        if self._lease is not None and self._clock() - self._lease.last_heartbeat > self._ttl:
            self._close_locked()

    def acquire(self, user: User, ip: str, device: DeviceRef) -> Lease:
        with self._lock:
            self._expire_if_stale()
            if self._lease is not None and self._lease.user_id != user.id:
                raise CameraBusy(self._lease.label)
            self._close_locked()
            self._source = self._opener(device, self.board_config)
            self._thread = _AcquisitionThread(self, self._source)
            self._thread.start()
            now = self._clock()
            self._lease = Lease(user.id, user.nickname, ip, device, now, now)
            return self._lease

    def holder_or_raise(self, user: User) -> Lease:
        with self._lock:
            self._expire_if_stale()
            if self._lease is None:
                raise NotLeasing()
            if self._lease.user_id != user.id:
                raise CameraBusy(self._lease.label)
            return self._lease

    def release(self, user: User) -> None:
        with self._lock:
            if self._lease is not None and self._lease.user_id != user.id:
                raise CameraBusy(self._lease.label)
            self._close_locked()

    def heartbeat(self, user: User) -> None:
        with self._lock:
            self.holder_or_raise(user).last_heartbeat = self._clock()

    def configure_board(self, user: User, board_config: BoardConfig, min_area_ratio: float) -> None:
        with self._lock:
            self.holder_or_raise(user)
            self.board_config = board_config
            self.min_board_area_ratio = min_area_ratio

    def viewer_joined(self, user_id: str) -> None:
        with self._lock:
            self._viewers[user_id] = self._viewers.get(user_id, 0) + 1

    def viewer_left(self, user_id: str) -> None:
        """最后一个预览连接断开即释放占用（ADR-0026）；同一用户多标签页由计数保护。"""
        with self._lock:
            remaining = self._viewers.get(user_id, 1) - 1
            if remaining > 0:
                self._viewers[user_id] = remaining
                return
            self._viewers.pop(user_id, None)
            if self._lease is not None and self._lease.user_id == user_id:
                self._close_locked()

    def status(self) -> dict:
        with self._lock:
            self._expire_if_stale()
            if self._lease is None:
                return {"leased_by": None, "leased_by_ip": None, "device": None}
            return {
                "leased_by": self._lease.label,
                "leased_by_ip": self._lease.ip,
                "device": asdict(self._lease.device),
            }

    def is_mine(self, user: User) -> bool:
        with self._lock:
            return self._lease is not None and self._lease.user_id == user.id

    def require_idle(self, user: User) -> None:
        """改共享设置（如 CTI 目录）前确认没有人在用相机。"""
        with self._lock:
            self._expire_if_stale()
            if self._lease is not None:
                raise CameraBusy(self._lease.label)

    def capture(self, user: User, session_dir: Path) -> dict:
        self.holder_or_raise(user)
        frame = self.wait_for_frame()
        if frame is None:
            raise CameraNotReady()
        relative = Path("raw") / f"{_utc_timestamp()}.bmp"
        info = save_bmp_raw(session_dir / relative, frame.raw)
        info["path"] = relative.as_posix()
        info["captured_at"] = utc_now()
        info["detection"] = frame.detection
        return info


def _utc_timestamp() -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%Y%m%d-%H%M%S-") + f"{now.microsecond:06d}"


class LeaseRequest(BaseModel):
    kind: str
    index: int = 0
    backend: str = ""
    label: str = ""


class CaptureRequest(BaseModel):
    session_id: str


class BoardRequest(BaseModel):
    kind: str
    rows: int
    cols: int
    square_size_mm: float
    marker_size_mm: float = 12.0
    dictionary: str = "DICT_5X5_250"
    asymmetric: bool = False
    charuco_min_markers: int = 6
    charuco_min_corners: int = 8
    charuco_min_marker_id: int = 0
    charuco_origin_black: bool = True
    circle_black: bool = True
    min_area_ratio: float = 0.08


class CtiDirsRequest(BaseModel):
    dirs: str


def _hub(request: Request) -> CameraHub:
    return request.app.state.camera_hub


def _busy_response(exc: CameraBusy) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc), "occupied_by": exc.holder_label})


@router.get("")
def camera_status(request: Request, user: User = Depends(require_user)) -> dict:
    hub = _hub(request)
    return {**hub.status(), "mine": hub.is_mine(user)}


@router.post("/devices")
def list_devices(request: Request, user: User = Depends(require_user)):
    app = request.app
    devices = list(app.state.device_lister(list(app.state.cti_dirs), app.state.simulator_enabled))
    if app.state.simulator_enabled:
        devices.append(asdict(DeviceRef("simulator", 0, "", "模拟相机（调试）")))
    return {"devices": devices}


@router.get("/cti")
def get_cti_dirs(request: Request, user: User = Depends(require_user)) -> dict:
    return {"dirs": [str(path) for path in request.app.state.cti_dirs]}


@router.put("/cti")
def put_cti_dirs(body: CtiDirsRequest, request: Request, user: User = Depends(require_user)):
    from ..config import parse_cti_dirs

    try:
        _hub(request).require_idle(user)
    except CameraBusy as exc:
        return _busy_response(exc)
    dirs = parse_cti_dirs(body.dirs)
    if not dirs:
        raise HTTPException(status_code=400, detail="CTI 目录不能为空")
    request.app.state.cti_dirs = dirs
    return {"dirs": [str(path) for path in dirs]}


@router.post("/lease", response_model=None)
def lease_camera(body: LeaseRequest, request: Request, user: User = Depends(require_user)):
    hub = _hub(request)
    device = DeviceRef(body.kind, body.index, body.backend, body.label)
    try:
        hub.acquire(user, request.client.host if request.client else "", device)
    except CameraBusy as exc:
        return _busy_response(exc)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return hub.status()


@router.delete("/lease", status_code=204, response_model=None)
def release_camera(request: Request, user: User = Depends(require_user)):
    try:
        _hub(request).release(user)
    except CameraBusy as exc:
        return _busy_response(exc)
    return None


@router.post("/heartbeat", status_code=204, response_model=None)
def heartbeat(request: Request, user: User = Depends(require_user)):
    try:
        _hub(request).heartbeat(user)
    except CameraBusy as exc:
        return _busy_response(exc)
    except NotLeasing as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return None


@router.put("/board", status_code=204, response_model=None)
def configure_board(body: BoardRequest, request: Request, user: User = Depends(require_user)):
    from ..models import BoardKind

    try:
        _hub(request).configure_board(
            user,
            BoardConfig(
                kind=BoardKind(body.kind),
                rows=body.rows,
                cols=body.cols,
                square_size_mm=body.square_size_mm,
                marker_size_mm=body.marker_size_mm,
                dictionary=body.dictionary,
                asymmetric=body.asymmetric,
                charuco_min_markers=body.charuco_min_markers,
                charuco_min_corners=body.charuco_min_corners,
                charuco_min_marker_id=body.charuco_min_marker_id,
                charuco_origin_black=body.charuco_origin_black,
                circle_black=body.circle_black,
            ),
            body.min_area_ratio,
        )
    except (CameraBusy, NotLeasing) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return None


@router.post("/capture", response_model=None)
def capture_frame(body: CaptureRequest, request: Request, user: User = Depends(require_user)):
    from .sessions import HIDDEN_SESSION_MESSAGE, SessionHidden

    store = request.app.state.session_store
    try:
        store.get(user, body.session_id)
    except SessionHidden as exc:
        raise HTTPException(status_code=403, detail=HIDDEN_SESSION_MESSAGE) from exc
    try:
        return _hub(request).capture(user, store.data_dir(user.id, body.session_id))
    except CameraBusy as exc:
        return _busy_response(exc)
    except (NotLeasing, CameraNotReady) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


PREVIEW_FPS = 20


@ws_router.websocket("/preview")
async def preview_stream(websocket: WebSocket) -> None:
    """实时预览：仅占用者可看；每条二进制消息是一帧预览帧 + JSON 叠加层。"""
    user = websocket.app.state.user_store.get(websocket.query_params.get("uid", ""))
    await websocket.accept()
    if user is None:
        await websocket.send_json({"type": "error", "code": 401, "reason": "用户不存在，请重新注册或检查用户 ID"})
        await websocket.close(code=4401)
        return
    hub: CameraHub = websocket.app.state.camera_hub
    try:
        hub.holder_or_raise(user)
    except (CameraBusy, NotLeasing) as exc:
        await websocket.send_json({"type": "error", "code": 409, "reason": str(exc)})
        await websocket.close(code=4409)
        return
    hub.viewer_joined(user.id)
    interval = 1.0 / PREVIEW_FPS
    try:
        while True:
            frame = await run_in_threadpool(hub.wait_for_frame, timeout_s=interval)
            if frame is None:
                continue
            hub.heartbeat(user)  # 连接存活即心跳
            await websocket.send_bytes(
                encode_preview_message(
                    {
                        "seq": frame.seq,
                        "w": frame.preview_width,
                        "h": frame.preview_height,
                        "scale": frame.scale,
                        "overlay": frame.overlay,
                    },
                    frame.jpeg,
                )
            )
            await asyncio.sleep(interval)
    except WebSocketDisconnect:
        pass
    finally:
        hub.viewer_left(user.id)
