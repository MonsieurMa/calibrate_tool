# Python 3.14 可行性以 10 分钟验证实验为准，不做架构赌注

## Status

Superseded by ADR-0015。

用户指出"Python 3.14 是否可行"应当是一个可以快速验证的实验，而非拍脑袋决策。验证方法：在当前机器上分别尝试 `uv python pin 3.14` 后安装 opencv-python 5.0.0.93 + PySide6 6.12.0，并用 `cv2.VideoCapture` 探测 GigE/USB3 相机。若通过 → 钉死 3.14；若失败 → 回退 `uv python pin 3.13`（成本极小，仅改 pin 文件）。该决策推迟到实验结果出来后再写死 ADR。
