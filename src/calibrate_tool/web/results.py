from __future__ import annotations

import json
import secrets
from pathlib import Path

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request

from ..calibration import CalibrationOutput
from ..result_io import save_calibration
from ..session import utc_now
from .deps import require_user
from .sessions import HIDDEN_SESSION_MESSAGE, SessionHidden, SessionStore
from .users import READABLE_ALPHABET, User
from .values import format_result_values

RESULT_ID_LENGTH = 8
HIDDEN_RESULT_MESSAGE = "标定结果不存在或无权访问"

router = APIRouter(prefix="/api/sessions/{session_id}/results", tags=["results"])


class ResultHidden(Exception):
    pass


class ResultStore:
    """标定结果按 ``sessions/<uid>/<sid>/results/<rid>/`` 存放；模块之间只通过这里引用结果。"""

    def __init__(self, sessions: SessionStore) -> None:
        self._sessions = sessions

    def _dir(self, user: User, session_id: str, result_id: str) -> Path:
        return self._sessions.data_dir(user.id, session_id) / "results" / result_id

    def save(
        self,
        user: User,
        session_id: str,
        *,
        module: str,
        kind: str,
        output: CalibrationOutput,
        extra: dict | None = None,
        title: str = "",
    ) -> dict:
        result_id = "".join(secrets.choice(READABLE_ALPHABET) for _ in range(RESULT_ID_LENGTH))
        target = self._dir(user, session_id, result_id)
        target.mkdir(parents=True)
        save_calibration(output, target, extra)
        meta = {
            "id": result_id,
            "module": module,
            "kind": kind,
            "title": title.strip() or f"{kind} {utc_now()[:16].replace('T', ' ')}",
            "created_at": utc_now(),
            "summary": {
                "rms": output.rms,
                "calibration_type": output.calibration_type,
                **{
                    key: extra[key]
                    for key in ("distortion_model", "hand_eye_type", "method", "undistorted", "sample_count", "pair_count", "intrinsics_mode")
                    if extra and key in extra
                },
            },
        }
        (target / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        self._sessions.touch(user, session_id)
        return meta

    def list(self, user: User, session_id: str, module: str | None = None) -> list[dict]:
        self._sessions.get(user, session_id)
        root = self._sessions.data_dir(user.id, session_id) / "results"
        metas = []
        for path in sorted(root.glob("*/meta.json")):
            meta = json.loads(path.read_text(encoding="utf-8"))
            if module is None or meta["module"] == module:
                metas.append(meta)
        return sorted(metas, key=lambda item: item["created_at"], reverse=True)

    def get(self, user: User, session_id: str, result_id: str) -> dict:
        self._sessions.get(user, session_id)
        path = self._dir(user, session_id, result_id) / "meta.json"
        if not result_id.isalnum() or not path.is_file():
            raise ResultHidden()
        return json.loads(path.read_text(encoding="utf-8"))

    def data_path(self, user: User, session_id: str, result_id: str, calibration_type: str) -> Path:
        return self._dir(user, session_id, result_id) / f"{calibration_type}.json"

    def results_dir(self, user: User, session_id: str, result_id: str) -> Path:
        return self._dir(user, session_id, result_id)

    def save_extra(self, user: User, session_id: str, result_id: str, name: str, payload: dict) -> None:
        self.get(user, session_id, result_id)
        path = self._dir(user, session_id, result_id) / f"{name}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_extra(self, user: User, session_id: str, result_id: str, name: str) -> dict | None:
        self.get(user, session_id, result_id)
        path = self._dir(user, session_id, result_id) / f"{name}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def load_data(self, user: User, session_id: str, result_id: str) -> dict:
        meta = self.get(user, session_id, result_id)
        path = self.data_path(user, session_id, result_id, meta["summary"]["calibration_type"])
        return json.loads(path.read_text(encoding="utf-8"))

    def delete(self, user: User, session_id: str, result_id: str) -> None:
        self.get(user, session_id, result_id)
        import shutil

        shutil.rmtree(self._dir(user, session_id, result_id))

    @staticmethod
    def read_intrinsics(payload: dict) -> tuple[np.ndarray, np.ndarray, str | None]:
        """从单目结果数据中取 (K, d, 畸变模型)；供九点/双目/手眼引用，不需要 import 张氏模块。"""
        missing = [key for key in ("camera_matrix", "distortion_coefficients") if key not in payload]
        if missing:
            raise ValueError(
                f"该结果不包含相机内参（{', '.join(missing)}）；请引用张氏标定结果"
            )
        model = payload.get("distortion_model")
        return (
            np.asarray(payload["camera_matrix"], np.float64),
            np.asarray(payload["distortion_coefficients"], np.float64).ravel(),
            None if model is None else str(model),
        )


def _store(request: Request) -> ResultStore:
    return request.app.state.results


def _hidden(exc: Exception) -> HTTPException:
    return HTTPException(status_code=403, detail=HIDDEN_SESSION_MESSAGE) if isinstance(exc, SessionHidden) else HTTPException(status_code=404, detail=HIDDEN_RESULT_MESSAGE)


@router.get("")
def list_results(session_id: str, request: Request, module: str | None = None, user: User = Depends(require_user)) -> list[dict]:
    try:
        return _store(request).list(user, session_id, module)
    except SessionHidden as exc:
        raise _hidden(exc) from exc


@router.get("/{result_id}")
def get_result(session_id: str, result_id: str, request: Request, user: User = Depends(require_user)) -> dict:
    try:
        meta = _store(request).get(user, session_id, result_id)
        return {"meta": meta, "data": _store(request).load_data(user, session_id, result_id)}
    except (SessionHidden, ResultHidden) as exc:
        raise _hidden(exc) from exc


@router.get("/{result_id}/values")
def get_result_values(
    session_id: str, result_id: str, request: Request, user: User = Depends(require_user)
) -> dict:
    """结果的全部数值，按可直接复制的文本返回（矩阵行 Tab 分隔）。"""
    try:
        meta = _store(request).get(user, session_id, result_id)
        data = _store(request).load_data(user, session_id, result_id)
        return {"meta": meta, "entries": format_result_values(data)}
    except (SessionHidden, ResultHidden) as exc:
        raise _hidden(exc) from exc


@router.delete("/{result_id}", status_code=204)
def delete_result(session_id: str, result_id: str, request: Request, user: User = Depends(require_user)) -> None:
    try:
        _store(request).delete(user, session_id, result_id)
    except (SessionHidden, ResultHidden) as exc:
        raise _hidden(exc) from exc
