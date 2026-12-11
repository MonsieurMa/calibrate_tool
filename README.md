# calibrate-tool

机器视觉标定工具：圆点标定板 / 棋盘格 / ChArUco 标定板，张氏标定、九点标定、双目标定、手眼标定，界面为浏览器访问的本地 Web 服务，右侧常驻“标定原理解析”（可交互 3D + 逐步数值计算过程）。

## 当前环境

- Python **3.14**，OpenCV `opencv-python 5.1.0.95`（5.0.0.93 的 wheel 缺 `cv2.calibrateHandEye`）。
- 后端：FastAPI + uvicorn（WebSocket 实时预览 / 任务进度）；工业相机经 **Harvesters + GenICam/CTI** 标准协议访问，不调用任何厂商 SDK。
- 前端：Vue 3 + TypeScript + Vite + Pinia + Three.js + KaTeX，自研新拟物组件（风格见 `docs/design.md`）。Node 只在构建 `web_dist/` 时需要，运行与打包不依赖 Node。
- Windows 与 Linux 同一套代码；Linux 包必须在 x86-64 Linux 上构建（见“打包”）。

## 运行

```powershell
# 源码运行（= 启动服务 + 自动打开系统浏览器）
uv run calibrate-tool

# 指定端口 / 不打开浏览器 / 调试用模拟相机
uv run calibrate-tool --port 18567 --no-browser --simulator

# 只枚举相机
uv run calibrate-tool discover --cti-dir cti
```

- 启动时询问端口：**直接回车 = 18567**；端口被占用会提示重新输入，**不会静默顺延**。同一台机器可以跑多个实例（各占一个端口）。
- 绑定 `0.0.0.0`，控制台打印所有网卡的可达地址；本机自动用系统浏览器打开。
- 服务**无访问控制**（用户明确要求）：局域网内任何设备都能操作，部署文档需说明这一边界。
- 关闭浏览器标签页只是结束使用；关闭控制台窗口或 Ctrl+C 才结束服务。
- exe：`dist/CalibrateTool/CalibrateTool.exe`，双击即可（会弹控制台问端口）。

## 用户与标定会话

- 首次访问自动注册用户，生成 8 位易读 **用户 ID**（去掉 0/O/1/I）并弹窗展示；昵称可改。
- 用户 ID 就是找回会话的凭证：换设备/清浏览器后在用户菜单输入 ID 即可恢复自己的历史会话。
- 每个用户拥有互相独立的**标定会话**（标定板配置、样本、结果、3D 状态、上传图像）。他人打开会话 URL 只会得到“会话不存在或无权访问”。
- 历史会话可加载、改名、删除；用“加载示例”创建的会话带**示例**标记。
- 数据在 `calibrate_tool_data/sessions/<用户ID>/<会话ID>/`。

## 相机

- 服务端共享层：CTI 目录、设备枚举、当前相机与实时流；会话层各自独立。
- **独占占用**：同一时刻只有一个用户能用相机；其他人得到“相机被 X 占用”与一个**重试**按钮（无排队）。断线/心跳超时/停止实时流都会释放。
- 实时流 = 预览（WebSocket，JPEG 预览帧 + JSON 叠加层，长边 ≤1280、≤20 fps）；**拍照**取全分辨率原始帧，按相机位深存 BMP，从不压缩。
- 支持 GenTL/CTI（GigE Vision、USB3 Vision 等）与 OpenCV `VideoCapture` 回退；`--simulator` 启动时设备列表才出现“模拟相机（调试）”，不对现场用户开放。
- CTI 查找顺序：`CALIBRATE_TOOL_CTI_DIR` → exe 同目录 `cti/` → 打包内置 `_internal/cti/` → 源码项目 `cti/` 与当前目录 `cti/`。界面可改多个目录（`;` 分隔），有人占用相机时不能改。

## 标定板注意事项

- 非对称圆点标定板必须**奇数行**（偶数行首末行错位，OpenCV 无法闭合网格），界面直接提示。
- ChArUco 支持局部遮挡：只要求足够的可见 marker 与角点，不要求完整边界。

## 四个模块与流程依赖

| 模块 | 输入 | 可选/必需内参 |
|---|---|---|
| 张氏标定 | 多张标定板图（拍照/导入/上传/示例） | 无（自身求解 K 与畸变） |
| 九点标定 | 1 张板图自动识别 9 点 + 手输平台坐标（mm） | **可选**：引用张氏结果或手动内参 → 图像点先去畸变再解单应 |
| 双目标定 | `left_NNNN` / `right_NNNN` 配对目录或示例 | **可选**：左右各引用/手动；**固定**只解外参或作为**初值** |
| 手眼标定 | 每行一个法兰位姿 + 对应图像 | **必需**：引用张氏结果或手动粘贴 |

- 模块插件化装载，互不 import；依赖只通过**结果引用**（同一会话内的结果列表）或手动内参实现。
- 手动内参只支持粘贴/输入（3×3 矩阵 + 4/5/8/12/14 个畸变系数），不提供文件导入。
- 手眼位姿只支持粘贴文本（空格/逗号/Tab 分隔），支持 `quat_xyzw` / `quat_wxyz` / `rpy_deg_xyz` / `rpy_rad_xyz` 与 `flange_to_base` / `base_to_flange`。

## 标定原理解析（右侧常驻）

- 5 个主题随模块交付：成像模型与畸变、张氏多视图、九点平面单应、双目几何、手眼 AX=XB。
- 每个主题开头先讲坐标系与变换链（标定板/相机/像素/平台/左/右相机/法兰/基座/校正），并配 SVG 坐标系示意图；统一约定：右手系、旋转向量按右手定则、像素原点左上、相机系 x 右/y 下/z 前、长度用 mm；3D 中轴色固定为红 = x、绿 = y、蓝 = z，轴端标签跟随各自坐标系。
- **通用演示**：滑块调焦距/畸变/板倾斜（与真实数据无关）；**本次结果**：用当前选中的标定结果驱动 3D（视锥、像平面照片、贴真实照片的标定板、真值虚线、极线/平台对应线等）。
- 板面贴图来自“照片中检测到的标定板区域”的透视校正（`/board-texture`），像平面显示整张照片（预览帧质量）。
- **标定计算过程**：输入 → 每视图单应 → 张氏闭式内参 K0 → 非线性精修 → 外参与每视图误差；九点 A h=b；双目 E/F 与极线距离；手眼 A/B 运动与 AX=XB 残差。
- **应用计算过程**：物点→像素、像素→平台、左像素+视差→三维点、法兰位姿+点→基座坐标，均可改输入重算。
- 所有中间量由独立 `explain/` 纯函数重算，测试用 OpenCV 独立实现（projectPoints / perspectiveTransform / triangulatePoints / 矩阵定义）逐项校验。

## 示例数据

每个模块有“加载示例”：按真实相机模型（投影 + 畸变 + 噪声）合成图像，BMP 落盘后走完全相同的检测/评分/标定流程；固定随机种子可复现。真值写 `ground_truth.yaml`，3D 可叠加真值对照。示例不依赖模拟相机，现场用户也能用。

## 结果格式

- 结果 YAML 由 `cv2.FileStorage` 写出，OpenCV（含 C++ 工具）可直接读回；同时导出 JSON 副本。
- 九点启用内参时新增 `camera_matrix`、`distortion_coefficients`、`undistorted: true`；不启用时与旧格式同构。
- 双目标定结果带每对图的 `rvecs/tvecs` 与每视图误差；手眼结果带 `target_poses`、`robot_poses`、`sample_paths` 与 `AX=XB` 残差，供 3D 回放。
- 每个结果目录含 `explain_calibration.json`（标定计算过程）；校正映射表不落盘（可由内参重算）。
- 会话内 `samples.yaml` 记录样本路径、质量评分与每视图重投影误差。
- 选中任一结果后，左栏“结果数值”卡片按字段列出全部数值（矩阵按行 Tab 分隔、向量空格分隔），每项可单独复制，也可“复制全部”，直接粘贴到 Excel / MATLAB / 脚本；接口为 `GET /api/sessions/<会话>/results/<结果>/values`。

## 前端开发

```powershell
cd web
npm install
npm run dev      # http://127.0.0.1:5173，代理 /api 与 /ws 到 127.0.0.1:18567
npm run build    # 类型检查 + 构建到 ../web_dist（提交进仓库，打包时随 Python 一起分发）
```

界面风格令牌在 `web/src/styles/tokens.css`（来自 `docs/design.md`）；组件在 `web/src/ui/`，均为自研新拟物控件，无第三方组件库。

## 测试

```powershell
$env:UV_CACHE_DIR = "$PWD\.uv-cache"
$env:UV_PYTHON_INSTALL_DIR = "$PWD\.uv-python"
uv run pytest -q
```

- API/WebSocket 测试走 FastAPI TestClient（真实文件系统 `tmp_path`，不 mock 内部）。
- 示例数据真值测试：合成图 → 真实检测 → 真实标定，内参必须逼近真值（三种板、双目基线、手眼两种拓扑）。
- 端到端冒烟用 Playwright（Chromium），未安装浏览器时自动 skip：

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = "$PWD\.playwright-browsers"
uv run playwright install chromium
uv run pytest -q tests/test_e2e_playwright.py
```

- 打包相关测试在 `dist/CalibrateTool/CalibrateTool.exe` 存在时运行：`--smoke` 校验 Web 依赖与内置 CTI；再真实启动 exe，用 HTTP 取 `/api/docs` 与首页。

## 打包

```powershell
pwsh -File scripts/build_windows_exe.ps1     # dist/CalibrateTool/CalibrateTool.exe
```

```bash
bash scripts/build_linux_dir.sh              # 在 x86-64 Linux 上执行
```

- PyInstaller one-dir，内置 `_internal/cti/` 与 `_internal/web_dist/`；不含任何 Qt 依赖。
- 部署时把厂商 CTI 放到 exe 同目录 `cti/` 即可覆盖内置版本（Linux 用厂商 ELF 版 CTI，不能复用 Windows DLL）。

## 架构决策

见 `docs/adr/`。本轮新增/相关：0023 Web UI 取代 PySide6、0024 预览帧 JPEG/原始 BMP、0025 局域网无鉴权多客户端、0026 相机独占占用+重试、0027 模块插件化与结果引用、0028 用户自动注册与会话归属、0029 示例数据、0030 标定原理解析与 3D 计算过程、0034 3D 相机模型补回机身（保留凸透镜）。
