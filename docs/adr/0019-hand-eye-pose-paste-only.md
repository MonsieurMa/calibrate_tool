# 手眼位姿只支持粘贴文本输入，不做文件导入

用户明确：手眼标定的机器人位姿**不需要** CSV/JSON/YAML/TXT 文件导入。第一版只在界面文本框中粘贴每行一个位姿，避免引入一套文件格式解析与校验逻辑。

## Consequences

- 输入格式固定为每行 `x y z` + 旋转（四元数 `quat_xyzw` / `quat_wxyz`，或欧拉角 `rpy_deg_xyz` / `rpy_rad_xyz`），支持空格、逗号、Tab 分隔，`#` 之后视为注释。
- 支持两种输入方向：`flange_to_base`（默认）与 `base_to_flange`；工具内部统一转换为 OpenCV `calibrateHandEye` 需要的方向。
- 从机械臂自动获取位姿仍是后续提升项，不属于第一版。
