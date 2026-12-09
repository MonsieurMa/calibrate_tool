from __future__ import annotations

from pathlib import Path

import pytest

from calibrate_tool.genicam_camera import (
    GenICamDeviceInfo,
    add_cti_files,
    list_genicam_devices,
    open_acquirer,
)


class _FakeDevice:
    property_dict = {
        "display_name": "Virtual Camera",
        "id_": "dev-1",
        "model": "MV-CS050-20GC",
        "serial_number": "Vir123",
        "tl_type": "GigEVision",
        "user_defined_name": "Line1",
        "vendor": "Hikrobot",
        "version": "1.0",
    }


class _FakeHarvester:
    def __init__(self) -> None:
        self.device_info_list = []
        self.added: list[str] = []

    def add_file(self, path: str) -> None:
        self.added.append(path)
        self.device_info_list.append(_FakeDevice())

    def update(self) -> None:
        return None

    def reset(self) -> None:
        return None


def test_list_genicam_devices_maps_standard_device_info(tmp_path: Path) -> None:
    cti = tmp_path / "producer.cti"
    cti.write_bytes(b"fake")

    devices = list_genicam_devices([cti], harvester_factory=_FakeHarvester)

    assert devices == [
        GenICamDeviceInfo(
            index=0,
            display_name="Virtual Camera",
            device_id="dev-1",
            model="MV-CS050-20GC",
            serial_number="Vir123",
            transport_layer="GigEVision",
            user_defined_name="Line1",
            vendor="Hikrobot",
            version="1.0",
        )
    ]


def test_add_cti_files_skips_producer_that_fails_to_load(tmp_path: Path) -> None:
    """帧采集卡 CTI 依赖额外运行库；缺 DLL 时不能拖垮其他厂商相机。"""

    class _Harvester:
        def __init__(self) -> None:
            self.added: list[str] = []

        def add_file(self, path: str) -> None:
            if path.endswith("broken.cti"):
                raise OSError("DLL load failed")
            self.added.append(path)

    good = tmp_path / "good.cti"
    broken = tmp_path / "broken.cti"
    good.write_bytes(b"")
    broken.write_bytes(b"")
    harvester = _Harvester()

    added = add_cti_files(harvester, [broken, good])

    assert added == [good.resolve()]
    assert harvester.added == [str(good.resolve())]


class _FakeAcquirerHarvester:
    def __init__(self, devices: list) -> None:
        self.device_info_list = devices

    def _create_acquirer(self, *, device_proxy):  # pragma: no cover - 不应到达
        raise AssertionError("不应到达")


def test_open_acquirer_releases_raw_device_when_node_map_fails() -> None:
    """Harvesters 构造 Device 代理失败时不会释放原始设备，必须自己释放。"""
    destroyed: list[str] = []

    class _Raw:
        def destroy(self) -> None:
            destroyed.append("raw")

    class _Info:
        parent = None

        def create_device(self) -> _Raw:
            return _Raw()

    def boom(*, module, parent):
        raise UnicodeDecodeError("utf-8", b"\xe0", 0, 1, "invalid start byte")

    with pytest.raises(RuntimeError, match="控制通道"):
        open_acquirer(
            _FakeAcquirerHarvester([_Info()]),
            0,
            attempts=3,
            delay_s=0.0,
            device_factory=boom,
            sleeper=lambda _seconds: None,
        )

    assert destroyed == ["raw"] * 3


def test_open_acquirer_reports_busy_control_channel() -> None:
    class _Info:
        parent = None

        def create_device(self):
            raise RuntimeError(
                "GenTL exception: The requested resource is exhausted. "
                "(Message from the source: GEV) (ID: -1020)"
            )

    with pytest.raises(RuntimeError, match="控制通道"):
        open_acquirer(
            _FakeAcquirerHarvester([_Info()]),
            0,
            attempts=1,
            delay_s=0.0,
            device_factory=lambda **_kwargs: None,
            sleeper=lambda _seconds: None,
        )


def test_open_acquirer_rejects_empty_device_list() -> None:
    with pytest.raises(RuntimeError, match="未发现相机"):
        open_acquirer(
            _FakeAcquirerHarvester([]),
            0,
            attempts=1,
            device_factory=lambda **_kwargs: None,
            sleeper=lambda _seconds: None,
        )


def test_open_acquirer_rejects_out_of_range_index() -> None:
    class _Info:
        parent = None

    with pytest.raises(RuntimeError, match="超出范围"):
        open_acquirer(
            _FakeAcquirerHarvester([_Info()]),
            5,
            attempts=1,
            device_factory=lambda **_kwargs: None,
            sleeper=lambda _seconds: None,
        )
