# OpenCV 钉死 5.0.0.93；Python 3.13 结论已被推翻

## Status

Superseded by ADR-0015 和 ADR-0016。保留以下历史原因，仅用于记录当时判断。

OpenCV 5.1.0（2026-11-20）官方标注"technology preview, not ready for production"，生产工具不采用；钉死 `opencv-python 5.0.0.93`（2026-07 上架 PyPI，具备 ChArUco/多相机标定增强且是当前生产稳定线）。Python 版本受硬需求"GigE/USB3 Vision 实时取流"约束：`genicam`（C++ 扩展）官方 wheel 仅支持 3.9–3.11，`harvesters` 1.4.3 对 3.12+ 无预编译包，因此选 **Python 3.13** 而非 3.14/3.15——3.14 能装 GUI 与 OpenCV 但装不了工业相机流，3.15 全都装不上。用户原诉求"能新则新"在适配性受限下以 3.13 为生态上限。

## Considered Options

- Python 3.14：OpenCV/PySide6 可装，但 genicam/harvesters 无 wheel，实时取流需自行封装厂商 C SDK（工作量大、跨平台打包复杂）→ 弃
- Python 3.15：OpenCV 无 wheel，PySide6 未广泛验证，genicam/harvesters 无 wheel → 弃
- Python 3.11：genicam 完美支持，但比 3.13 少解释器性能改进 → 备选（若 3.13 实测装 genicam 失败则降级到 3.11）
