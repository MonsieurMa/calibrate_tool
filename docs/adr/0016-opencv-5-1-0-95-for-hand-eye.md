# OpenCV 钉在 5.1.0.95，修复 Python wheel 手眼函数缺失

实测发现 `opencv-python 5.0.0.93` 的 Python wheel 没有 `cv2.calibrateHandEye`，上游 issue #29565 也确认该 Python 绑定缺失；这会直接阻断项目硬需求“eye-in-hand / eye-to-hand 手眼标定”。因此放弃原先只钉 5.0.0.93 的保守方案，改用 `opencv-python 5.1.0.95`。该版本已实测提供 `cv2.calibrateHandEye`，并在 Python 3.14 下通过张氏标定、九点、双目、手眼和三种标定板检测的合成图像测试。

## Status

Supersedes ADR-0001 中 OpenCV 5.0.0.93 的版本选择，并与 ADR-0015 的 Python 3.14 结论组合生效。
