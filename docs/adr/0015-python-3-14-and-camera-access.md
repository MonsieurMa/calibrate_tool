# Python 3.14 通过实验确认；第一版采集仍只用 OpenCV VideoCapture

## Status

Superseded by ADR-0018 中的采集层结论；Python 3.14 结论继续有效。

2026-11-27 实验证明 Python 3.14.0 可以安装并导入 `opencv-python 5.0.0.93`、`PySide6 6.12.0`、`genicam 1.6.0`、`harvesters 1.4.3`、`numpy 2.5.5` 和 `cv2-enumerate-cameras 1.4.0`，因此 Python 钉在 3.14，不再回退 3.13。Windows 官方 OpenCV wheel 未编译 `CAP_ARAVIS`，只能访问 UVC/MSMF/DirectShow；Linux 官方 wheel 可用 `CAP_ARAVIS` 访问 GigE Vision。第一版仍只使用 `cv2.VideoCapture`，Windows 原生工业协议和相机参数控制留给下一版本，用 Harvesters + GenICam、viva-genicam 或厂商 SDK 评估。

## Status

Supersedes ADR-0001 和 ADR-0009 中的 Python 版本结论。

## Considered Options

- Python 3.13：可作为回退，但实验已证明没有必要。
- Python 3.15：当前生态仍不足，不选。
- Windows 自编译 OpenCV + Aravis：可打开原生工业相机，但打包和运维成本高，第一版不选。
