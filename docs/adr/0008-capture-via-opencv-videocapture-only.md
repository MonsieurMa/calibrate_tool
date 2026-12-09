# 采集层第一版仅用 OpenCV VideoCapture，不用 Harvesters/genicam

## Status

Superseded by ADR-0018。保留以下历史原因，仅用于记录当时判断。

用户明确：当前版本不需要控制相机曝光/增益等参数，只需要"发现相机 + 取帧"能力。2026-11-27 实验后更正：`genicam 1.6.0` 和 `harvesters 1.4.3` 已能运行在 Python 3.14，不再是版本锁；但第一版没有相机参数控制需求，Windows 官方 OpenCV wheel 又未编译 `CAP_ARAVIS`，因此**采集层第一版统一走 `cv2.VideoCapture`**：Linux 直接尝试 `CAP_ARAVIS`，Windows 使用 MSMF/DirectShow/UVC 或厂商注册的兼容路径。相机参数控制和原生 GigE/USB3 Vision 的 Windows 接入作为下一版本需求，届时再评估 Harvesters/GenICam、viva-genicam、Aravis 绑定或厂商 SDK。

## Considered Options

- Harvesters + genicam：品牌无关、功能强，但 wheel 只支持 3.9–3.11，与"尽可能新 Python"冲突 → 弃（列为后续提升项）
- Aravis 原生 Python 绑定（PyGObject）：Linux 可行，Windows 安装/打包复杂 → 弃（第一版）
- OpenCV VideoCapture：零额外依赖，wheel 原生支持，覆盖 GigE(Linux)/USB3(UVC)，但无法精细控制相机参数 → 选定（第一版）
