# 相机与 Python 3.14 验证记录

验证时间：2026-11-27  
平台：Windows + uv 虚拟环境 `.venv-exp314`

## 结论

1. **Python 3.14 可以继续使用**。实验环境使用 Python 3.14.0。
2. OpenCV、GUI、GenICam 传输层、Harvesters 都已在该解释器下安装并通过导入验证。
3. **OpenCV 官方 Windows wheel 没有编译 Aravis 后端**。`cv2.CAP_ARAVIS` 常量存在，但实际打开失败；`cv2.getBuildInformation()` 显示 DirectShow/MediaFoundation 为 YES，GStreamer 为 NO。
4. 因此第一版采集能力按平台分：
   - Linux 官方 OpenCV wheel 可用 `CAP_ARAVIS`，适合 GigE Vision；USB3 Vision 也可由 Aravis 支持时尝试。
   - Windows 只能用 MSMF/DirectShow/UVC 或厂商注册的 DirectShow 路径；原生 GigE Vision/USB3 Vision 不能靠官方 OpenCV wheel 直接打开。

## 实测结果

| 包/能力 | 版本/结果 |
| --- | --- |
| Python | 3.14.0 |
| opencv-python | 初始实验 5.0.0.93；实现阶段升级到 5.1.0.95 |
| PySide6 | 6.12.0 |
| numpy | 2.5.5 |
| genicam | 1.6.0 |
| harvesters | 1.4.3 |
| cv2-enumerate-cameras | 1.4.0 |
| `cv2.VideoCapture(index, cv2.CAP_ARAVIS)` | Windows 上不能打开；官方 wheel 未编译 Aravis |

## 对后续选型的含义

- 第一版继续只用 `cv2.VideoCapture`，不做曝光/增益控制。
- Windows 上如需原生 GigE Vision/USB3 Vision，后续应引入 Harvesters + GenICam、viva-genicam 或厂商 SDK；不再被 Python 3.14 卡住。
- Aravis 本体可以独立部署，并通过 GObject Introspection/PyGObject 绑定；但 Windows 安装和 exe 打包复杂，不作为第一版依赖。

## 实现阶段的 OpenCV 更正

实现合成测试时发现 `opencv-python 5.0.0.93` 没有 `cv2.calibrateHandEye`，对应上游 issue `opencv/opencv#29565`。由于手眼标定是硬需求，项目已改用 `opencv-python 5.1.0.95`，实测 `cv2.calibrateHandEye` 可用，`cv2.__version__` 为 `5.1.0`。

## GenICam/CTI 验证

用户提供的海康 CTI（`cti/MvProducerGEV.cti`、`cti/MvProducerU3V.cti` 等）可以被 Harvesters 加载，说明标准 GenTL producer 路径可用。但 MVS 中创建的虚拟相机没有通过这些 CTI 暴露出来：

```text
MVS SDK enumeration: 1 device (MV-CS050-20GC, Vir77752940)
Harvesters + MvProducerGEV.cti: 0 devices
Harvesters + all MVS CTI: 0 devices
viva-genicam GVCP discovery: 0 devices
```

因此 MVS 虚拟相机目前只能通过 MVS SDK 看到，不能作为标准 GigE Vision/GenTL 协议适配的验收设备。协议适配代码应使用真实工业相机或标准 GigE Vision 模拟器验证。

## 无硬件模拟器

`genicam` 包自带 `viky.cti`，可提供 3 台本地虚拟 GenTL 设备。已验证：

```text
Harvesters + viky.cti: 3 devices
GenICamCamera(viky.cti, 0): read 400x400x4 frame OK
```

项目还提供应用层 `SimulatedCamera`，生成棋盘格/圆点/ChArUco 标定板，用于验证预览、检测、采样和单目标定：

```text
scripts/run_simulator_test.py --board chessboard: RMS 0.013401
scripts/run_simulator_test.py --board charuco: RMS 0.077523
scripts/run_simulator_test.py --board circles: RMS 0.015675
```
