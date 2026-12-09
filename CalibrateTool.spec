# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 规格：本地 Web 服务（FastAPI + uvicorn）+ 前端静态产物 + 厂商 CTI。

Windows 与 Linux 共用同一份规格，各自在目标平台构建（Linux 不能交叉打包）。
"""

import glob
import os

# 把厂商 GenTL producer（CTI）随包分发到 _internal/cti/。
# 现场仍可通过界面“CTI 目录”或 CALIBRATE_TOOL_CTI_DIR 改用其他厂商的 CTI。
CTI_DIR = os.path.join(SPECPATH, "cti")
cti_datas = [
    (path, "cti")
    for path in sorted(glob.glob(os.path.join(CTI_DIR, "*.cti")))
]

# 前端构建产物（提交进仓库的 web_dist/）随包分发到 _internal/web_dist/。
WEB_DIST_DIR = os.path.join(SPECPATH, "web_dist")
web_datas = [
    (os.path.join(dirpath, name), os.path.join("web_dist", os.path.relpath(dirpath, WEB_DIST_DIR)))
    for dirpath, _dirnames, filenames in os.walk(WEB_DIST_DIR)
    for name in filenames
] if os.path.isdir(WEB_DIST_DIR) else []

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=cti_datas + web_datas,
    hiddenimports=[
        # uvicorn / FastAPI 的后端与解析器都是运行时动态导入，PyInstaller 静态分析看不到。
        'uvicorn.logging',
        'uvicorn.loops.auto',
        'uvicorn.protocols.http.auto',
        'uvicorn.protocols.websockets.auto',
        'uvicorn.lifespan.on',
        'multipart',
        'python_multipart',
        'websockets.legacy',
        'websockets.sync',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # 界面层已改为 Web UI，不再携带任何 Qt 依赖。
        'PySide6',
        'shiboken6',
        'PyQt5',
        'PyQt6',
    ],
    noarchive=False,
    optimize=0,
)

# PyInstaller 从 conda base 收集了 Windows API-set stub DLL，部署时会导致加载报错。
a.binaries = [
    entry for entry in a.binaries
    if not entry[0].lower().startswith(("api-ms-win-core-", "api-ms-win-crt-"))
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='CalibrateTool',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    # 需要控制台：启动时询问端口、显示服务日志、Ctrl+C 结束服务。
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='CalibrateTool',
)
