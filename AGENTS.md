# Repository Guidelines

本仓库是机器视觉标定工具：Python 3.14 + OpenCV 5 后端，Vue 3 + Three.js 前端（浏览器访问的本地 Web 服务，局域网多用户）。文档、注释与 UI 文案一律使用中文，术语以 `GLOSSARY.md` 为准（用“标定板”，不用“校准板”）。

## 项目结构

- `src/calibrate_tool/`：核心算法与 IO，零 HTTP/Qt 依赖——`boards.py`、`calibration.py`、`nine_point.py`、`stereo_io.py`、`hand_eye.py`、`quality.py`、`session.py`/`result_io.py`、`genicam_camera.py`、`simulator.py`（仅调试）、`sample_data.py`（示例数据合成 + 真值）。
- `src/calibrate_tool/web/`：FastAPI 基础设施——`users.py`、`sessions.py`、`camera.py`（独占占用 + WS 预览）、`jobs.py`、`uploads.py`、`paths.py`、`results.py`、`preview*.py`、`static.py`。
- `src/calibrate_tool/modules/`：四个标定模块插件（`mono`、`nine_point`、`stereo`、`hand_eye`），互不 import；`common.py` 放共享管线与“计算过程/贴图”端点。
- `src/calibrate_tool/explain/`：计算过程纯函数（标定 + 应用），不改动求解器。
- `web/`：Vue 源码与自研新拟物组件；构建产物提交到 `web_dist/`（打包与部署不依赖 Node）。
- `tests/`：API/WebSocket 测试、示例数据真值测试、`test_e2e_playwright.py`（无浏览器自动 skip）、`test_packaged_exe_smoke.py`。
- `docs/adr/NNNN-*.md`：架构决策；`GLOSSARY.md`：领域术语；`cti/`：厂商 GenTL producer（gitignore）。

## 构建、测试与运行

Windows 下先把 uv 缓存与 Playwright 浏览器放到项目内：

```powershell
$env:UV_CACHE_DIR = "$PWD\.uv-cache"; $env:UV_PYTHON_INSTALL_DIR = "$PWD\.uv-python"
uv sync --group dev
uv run pytest -q                                   # 全量测试
uv run calibrate-tool --port 18567 --no-browser    # 启动 Web 服务
uv run calibrate-tool discover --cti-dir cti       # 枚举 GenTL 相机
npm --prefix web install; npm --prefix web run dev # 前端开发（代理 /api /ws）
npm --prefix web run build                         # 产出 web_dist/（需提交）
pwsh -File scripts/build_windows_exe.ps1           # dist/CalibrateTool/
```

Linux 包在 x86-64 Linux 上执行 `bash scripts/build_linux_dir.sh`，不能交叉打包。E2E 需要 `PLAYWRIGHT_BROWSERS_PATH="$PWD\.playwright-browsers"` 与 `uv run playwright install chromium`。

## 代码风格

- Python：`from __future__ import annotations`、完整类型注解、4 空格、双引号、约 120 列；值类型用 `@dataclass(slots=True)`，种类用 `Enum`（`models.py`）。
- 前端：Vue 3 `<script setup lang="ts">`，strict TS；组件只使用 `web/src/ui/` 的新拟物控件与 `tokens.css` 令牌（无边框、无实色填充、单一左上光源）。
- 依赖钉版：OpenCV `5.1.0.95`（5.0.0.93 缺 `cv2.calibrateHandEye`）；TypeScript 固定 5.9（vue-tsc 未验证 TS 7）。
- 面向用户的错误必须说明原因与处理办法（如“非对称圆点标定板需要奇数行”），不要静默失败。

## 测试规范

- 只在确认过的接缝写测试：HTTP/WebSocket API（TestClient + 真实 `tmp_path`）、`explain/*` 与 `sample_data.py` 纯函数、Playwright 端到端冒烟。
- 测试名 `test_<行为>_<期望>`（英文）；修 bug/加功能先写失败测试；不 mock 自己的内部协作者（只替换硬件、时钟、浏览器等系统边界）。
- 数值断言用独立真值来源（OpenCV 的 projectPoints/perspectiveTransform/triangulatePoints、示例数据的已知 K/R/T），不要重算实现公式。
- 打包测试在有 `dist/CalibrateTool/CalibrateTool.exe` 时运行；改 spec/依赖后必须重建再跑。

## 提交与 PR

仓库尚无提交记录，采用 Conventional Commits + 中文摘要，scope 用模块名：`feat(web): 相机独占占用`、`fix(stereo): 每视图位姿写回结果`。PR 需说明用户可见行为、`uv run pytest -q` 通过；改变既有决策时新增 ADR（不改旧 ADR 结论），术语变更同步 `GLOSSARY.md` 与 `README.md`，界面布局改动附截图。

## Agent 专属约定

- 遇到第三方库（harvesters/genicam/OpenCV/FastAPI/Three）的未知错误，先搜索网络与上游 issue，再动手。
- 只通过 Harvesters + GenTL/CTI 访问工业相机，不直接调用厂商 SDK；原始图像按位深存 BMP；预览帧只用于显示。
- 界面与接口只使用中文文案；手眼位姿只支持粘贴输入；手动内参只支持粘贴/输入。
- 服务默认绑定 `0.0.0.0` 且无鉴权（用户决定）；不要在未确认前加入登录/令牌层。
- 运行时数据写入 `calibrate_tool_data/`（gitignore）；`web_dist/` 必须提交；`web/node_modules/`、`.npm-cache/`、`.playwright-browsers/` 不入库。
