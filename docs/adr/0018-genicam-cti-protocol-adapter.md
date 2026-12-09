# 工业相机采集采用 Harvesters + GenICam/CTI，不直接调用厂商 SDK

用户明确目标是工业相机，采集层不能只依赖 Windows 相机枚举。项目改用 `harvesters` + `genicam` 标准协议适配：通过 GenTL/CTI producer 枚举和控制 GigE Vision / USB3 Vision 相机，应用代码只依赖 GenICam 标准接口，不直接调用海康 MVS SDK。厂商提供的 `.cti` 文件作为 GenTL producer，运行时可指定目录。OpenCV `VideoCapture` 保留为 UVC/普通相机回退。

## Status

Supersedes ADR-0008 和 ADR-0015 中的采集层选择。

## CTI 分发与加载路径

用户要求“CTI 打包进去，并且可以修改加载路径”。实现为：

- 构建时把项目 `cti/*.cti` 作为 PyInstaller `datas` 收进 `_internal/cti/`，随包分发。
- 运行时按优先级查找：环境变量 `CALIBRATE_TOOL_CTI_DIR` → exe 同目录 `cti/` → 打包内置 `_internal/cti/` → 源码/工作目录 `cti/`。
- 界面“CTI 目录”可编辑、可浏览，支持 `;` 分隔多个厂商目录；命令行 `--cti-dir` 同样支持多目录。
- 单个 CTI 加载失败只跳过并记录警告，不阻断其余厂商相机枚举。
- Linux 包必须使用厂商提供的 Linux 版 CTI（ELF 动态库），Windows 版 CTI 不能跨平台复用。

## Consequences

- 标准工业相机接入不绑定单一厂商，但需要对应传输层的 CTI producer。
- MVS 的“虚拟设备”不一定通过 GenTL 暴露；它可能只在 MVS SDK 层可见，不能作为标准协议路径的验收依据。`genicam` 自带的 `viky.cti` 才是标准协议路径的验收设备。
- 更换厂商相机时无需重新打包：把 CTI 放到 exe 同目录 `cti/` 或修改加载路径即可。
