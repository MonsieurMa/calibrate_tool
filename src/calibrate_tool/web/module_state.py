from __future__ import annotations

import json
import os
import shutil
from pathlib import Path


class ModuleState:
    """每个模块在会话目录下各有一份 JSON 状态（``<session>/<module>/state.json``）。"""

    def __init__(self, session_dir: Path, module: str) -> None:
        self._path = session_dir / module / "state.json"
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def load(self, default: dict | None = None) -> dict:
        if not self._path.is_file():
            return dict(default or {})
        try:
            return json.loads(self._path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            # 断电/并发写留下的坏文件不能把整个模块卡死：留档后回到默认状态。
            shutil.copy2(self._path, self._path.with_suffix(".json.bad"))
            return dict(default or {})

    def save(self, state: dict) -> dict:
        # 原子写：先写临时文件再替换，避免并发的读请求看到半个 JSON。
        temporary = self._path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, self._path)
        return state
