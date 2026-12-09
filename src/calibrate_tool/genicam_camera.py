from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
import time
from typing import Callable, Iterable

import numpy as np

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class GenICamDeviceInfo:
    index: int
    display_name: str
    device_id: str
    model: str
    serial_number: str
    transport_layer: str
    user_defined_name: str
    vendor: str
    version: str


def _text(value: object) -> str:
    return "" if value is None else str(value)


def add_cti_files(harvester: object, cti_paths: Iterable[Path | str]) -> list[Path]:
    """向 Harvester 注册 CTI，单个 producer 加载失败不阻断其余厂商。

    某些 CTI（如帧采集卡 producer）依赖额外的厂商运行库；缺 DLL 时只应跳过它，
    否则一台相机都枚举不到。
    """
    added: list[Path] = []
    for cti_path in cti_paths:
        path = Path(cti_path).resolve()
        try:
            harvester.add_file(str(path))
            added.append(path)
        except Exception as exc:
            LOGGER.warning("CTI 加载失败，已跳过 %s：%s", path, exc)
    return added


def _destroy_quietly(raw_device: object) -> None:
    destroy = getattr(raw_device, "destroy", None)
    if not callable(destroy):
        return
    try:
        destroy()
    except Exception:
        LOGGER.warning("释放 GenICam 原始设备失败", exc_info=True)


def _friendly_error(exc: BaseException) -> str:
    name = type(exc).__name__
    text = str(exc)
    if "ResourceExhausted" in name or "resource is exhausted" in text.lower():
        return (
            "相机控制通道被占用：GigE 相机的控制通道数量有限，"
            "可能被 MVS 或上一次未正常关闭的连接占住。"
            "请关闭 MVS，等待约 30 秒后重试。"
        )
    if isinstance(exc, UnicodeDecodeError):
        return (
            "相机返回的 GenICam 描述文件地址异常，通常由控制通道被占用引起。"
            "请关闭 MVS，等待约 30 秒后重试。"
        )
    return f"打开 GenICam 相机失败：{name}: {text}"


def open_acquirer(
    harvester: object,
    device_index: int,
    attempts: int = 3,
    delay_s: float = 0.5,
    device_factory: Callable[..., object] | None = None,
    sleeper: Callable[[float], None] = time.sleep,
) -> object:
    """打开设备并返回 Harvesters 的 ImageAcquirer。

    不直接用 ``Harvester.create``：它在构造 Device 代理失败时不会释放已经打开的
    原始设备，GigE 相机的控制通道会被占住直到心跳超时，表现为
    ``ResourceExhausted`` 或 URL 解码失败。这里显式释放并重试。
    """
    if device_factory is None:
        from harvesters.core import Device as device_factory

    infos = list(getattr(harvester, "device_info_list", []) or [])
    if not infos:
        raise RuntimeError("GenICam/CTI 未发现相机")
    if device_index < 0 or device_index >= len(infos):
        raise RuntimeError(
            f"GenICam 相机索引 {device_index} 超出范围：0..{len(infos) - 1}"
        )
    last_error: BaseException | None = None
    for attempt in range(1, max(1, attempts) + 1):
        info = infos[device_index]
        try:
            raw_device = info.create_device()
        except Exception as exc:
            last_error = exc
            if attempt < attempts:
                sleeper(delay_s)
                continue
            raise RuntimeError(_friendly_error(exc)) from exc
        try:
            proxy = device_factory(module=raw_device, parent=getattr(info, "parent", None))
        except BaseException as exc:
            _destroy_quietly(raw_device)
            last_error = exc
            if attempt < attempts:
                sleeper(delay_s)
                continue
            raise RuntimeError(_friendly_error(exc)) from exc
        try:
            create_acquirer = getattr(harvester, "_create_acquirer")
            return create_acquirer(device_proxy=proxy)
        except BaseException as exc:
            _destroy_quietly(raw_device)
            last_error = exc
            if attempt < attempts:
                sleeper(delay_s)
                continue
            raise RuntimeError(_friendly_error(exc)) from exc
    raise RuntimeError(_friendly_error(last_error) if last_error else "打开 GenICam 相机失败")


def list_genicam_devices(
    cti_paths: Iterable[Path | str],
    harvester_factory: Callable[[], object] | None = None,
) -> list[GenICamDeviceInfo]:
    """通过 GenTL/CTI 枚举标准工业相机。

    这里只依赖 GenICam 标准接口，不直接调用任何相机厂商 SDK。
    """
    if harvester_factory is None:
        from harvesters.core import Harvester

        harvester_factory = Harvester

    harvester = harvester_factory()
    try:
        add_cti_files(harvester, cti_paths)
        harvester.update()
        devices: list[GenICamDeviceInfo] = []
        for index, info in enumerate(harvester.device_info_list):
            props = info.property_dict
            devices.append(
                GenICamDeviceInfo(
                    index=index,
                    display_name=_text(props.get("display_name")),
                    device_id=_text(props.get("id_")),
                    model=_text(props.get("model")),
                    serial_number=_text(props.get("serial_number")),
                    transport_layer=_text(props.get("tl_type")),
                    user_defined_name=_text(props.get("user_defined_name")),
                    vendor=_text(props.get("vendor")),
                    version=_text(props.get("version")),
                )
            )
        return devices
    finally:
        reset = getattr(harvester, "reset", None)
        if callable(reset):
            reset()


class GenICamCamera:
    """Harvesters/GenICam 相机适配器。

    只实现采集层需要的最小接口：``isOpened``、``read``、``release``。
    """

    def __init__(
        self,
        cti_paths: Iterable[Path | str],
        device_index: int = 0,
        timeout_s: float = 3.0,
    ) -> None:
        from harvesters.core import Harvester

        self._harvester = Harvester()
        add_cti_files(self._harvester, cti_paths)
        self._harvester.update()
        if not self._harvester.device_info_list:
            self._harvester.reset()
            raise RuntimeError("GenICam/CTI 未发现相机")
        try:
            self._acquirer = open_acquirer(self._harvester, device_index)
        except BaseException:
            self._harvester.reset()
            raise
        self._acquirer.start()
        self._timeout_s = timeout_s

    def isOpened(self) -> bool:
        return getattr(self, "_acquirer", None) is not None

    def read(self) -> tuple[bool, np.ndarray | None]:
        if not self.isOpened():
            return False, None
        with self._acquirer.fetch(timeout=self._timeout_s) as buffer:
            components = buffer.payload.components
            if not components:
                return False, None
            component = components[0]
            data = component.data
            if data is None:
                return False, None
            height = int(component.height)
            width = int(component.width)
            channels = max(1, int(component.num_components_per_pixel))
            frame = np.asarray(data).reshape(height, width, channels)
            return True, frame.copy()

    def release(self) -> None:
        acquirer = getattr(self, "_acquirer", None)
        if acquirer is not None:
            try:
                acquirer.stop()
            finally:
                acquirer.destroy()
                self._acquirer = None
        harvester = getattr(self, "_harvester", None)
        if harvester is not None:
            harvester.reset()
