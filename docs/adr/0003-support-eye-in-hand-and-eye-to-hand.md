# 手眼标定同时支持 eye-in-hand 与 eye-to-hand

用户上轮确认：相机既可能固定在平台上方（eye-to-hand），也可能装在机械臂/运动轴上会动（eye-in-hand）。两种拓扑的标定数学不同（eye-in-hand 需求 AX=XB 完整手眼求解，eye-to-hand 是固定外参），工具须同时支持，不能只做其一。
