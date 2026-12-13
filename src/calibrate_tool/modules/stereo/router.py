from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ...calibration import calibrate_stereo
from ...models import BoardConfig, DistortionModel
from ...sample_data import generate_stereo_sample_set, write_stereo_sample_set
from ...session import write_samples
from ...stereo_io import paired_stereo_files
from ...web.deps import require_user
from ...web.module_state import ModuleState
from ...web.sessions import HIDDEN_SESSION_MESSAGE, SessionHidden
from ...web.users import User
from .. import ModuleDescriptor
from ...explain import stereo as explain_stereo
from ..common import (
    add_explain_routes,
    board_from_json,
    detect_entry,
    resolve_image_path,
    resolve_intrinsics,
    save_calibration_process,
)

MIN_PAIRS = 3

router = APIRouter(prefix="/api/sessions/{session_id}/stereo", tags=["stereo"])


def default_state() -> dict:
    none_source = {"kind": "none", "result_id": None, "text": ""}
    return {
        "board": BoardConfig().to_dict(),
        "model": DistortionModel.STANDARD_5.value,
        "min_area_ratio": 0.08,
        "intrinsics_mode": "guess",  # ADR-0027：引用内参默认作为初值，固定只解外参需显式选择
        "left_intrinsics_source": dict(none_source),
        "right_intrinsics_source": dict(none_source),
        "pairs": [],
        "directory": None,
        "frame_size": None,
    }


def _ctx(request: Request, user: User, session_id: str):
    sessions = request.app.state.session_store
    try:
        sessions.get(user, session_id)
    except SessionHidden as exc:
        raise HTTPException(status_code=403, detail=HIDDEN_SESSION_MESSAGE) from exc
    session_dir = sessions.data_dir(user.id, session_id)
    return ModuleState(session_dir, "stereo"), session_dir, request.app


def _portable_path(session_dir: Path, path: Path) -> str:
    """会话内的路径用相对形式，搬动会话目录仍然有效；会话外保留绝对路径。"""
    try:
        return path.resolve().relative_to(session_dir.resolve()).as_posix()
    except ValueError:
        return str(path)


def _pair_entry(session_dir: Path, left: Path, right: Path) -> dict:
    return {
        "left": _portable_path(session_dir, left),
        "right": _portable_path(session_dir, right),
        "left_ok": None,
        "right_ok": None,
        "message": None,
        "reprojection_error_px": None,
    }


class ConfigRequest(BaseModel):
    """部分更新：为 None 的字段保留原值。"""

    board: dict | None = None
    model: str | None = None
    min_area_ratio: float | None = None
    intrinsics_mode: str | None = None
    left_intrinsics_source: dict | None = None
    right_intrinsics_source: dict | None = None


class PairsRequest(BaseModel):
    directory: str


class SampleDataRequest(BaseModel):
    seed: int = 0
    pair_count: int = 10
    baseline_mm: float = 60.0


def _public_config(stored: dict) -> dict:
    return {
        key: stored[key]
        for key in ("board", "model", "min_area_ratio", "intrinsics_mode", "left_intrinsics_source", "right_intrinsics_source")
    }


@router.get("/config")
def get_config(request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    state, _dir, _app = _ctx(request, user, session_id)
    return _public_config(state.load(default_state()))


@router.put("/config")
def put_config(body: ConfigRequest, request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    state, _dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    if body.intrinsics_mode is not None and body.intrinsics_mode not in ("fix", "guess"):
        raise HTTPException(status_code=400, detail="intrinsics_mode 只能是 fix 或 guess")
    if body.board is not None:
        stored["board"] = board_from_json(body.board).to_dict()
    if body.model is not None:
        stored["model"] = DistortionModel(body.model).value
    if body.min_area_ratio is not None:
        stored["min_area_ratio"] = body.min_area_ratio
    if body.intrinsics_mode is not None:
        stored["intrinsics_mode"] = body.intrinsics_mode
    for key in ("left_intrinsics_source", "right_intrinsics_source"):
        value = getattr(body, key)
        if value is not None:
            stored[key] = {**stored[key], **value}
    state.save(stored)
    return _public_config(stored)


@router.get("/pairs")
def list_pairs(request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    state, _dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    return {"directory": stored["directory"], "pairs": stored["pairs"], "frame_size": stored["frame_size"]}


@router.post("/pairs")
def set_pairs(body: PairsRequest, request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    """服务端目录直读：按 left_NNNN/right_NNNN 配对，编号不一致直接报错。

    相对路径（浏览器上传落在会话 ``uploads/`` 下）按会话目录解析；绝对路径原样使用。
    """
    state, session_dir, _app = _ctx(request, user, session_id)
    try:
        folder = resolve_image_path(session_dir, body.directory)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        lefts, rights = paired_stereo_files(folder)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    stored = state.load(default_state())
    stored["directory"] = _portable_path(session_dir, folder)
    stored["pairs"] = [_pair_entry(session_dir, left, right) for left, right in zip(lefts, rights, strict=True)]
    state.save(stored)
    return {"directory": stored["directory"], "pairs": stored["pairs"], "frame_size": None}


@router.post("/sample-data", status_code=201)
def load_sample_data(
    request: Request, session_id: str, user: User = Depends(require_user), body: SampleDataRequest | None = None
) -> dict:
    body = body or SampleDataRequest()
    state, session_dir, app = _ctx(request, user, session_id)
    board = BoardConfig()
    sample_set = generate_stereo_sample_set(board, seed=body.seed, pair_count=body.pair_count, baseline_mm=body.baseline_mm)
    root = write_stereo_sample_set(sample_set, session_dir).image_dir
    stored = state.load(default_state())
    stored.update(
        board=board.to_dict(),
        pairs=[
            _pair_entry(session_dir, root / pair.left.file_name, root / pair.right.file_name)
            for pair in sample_set.pairs
        ],
        directory=_portable_path(session_dir, root),
    )
    state.save(stored)
    app.state.session_store.mark_sample(user, session_id)
    return {"directory": stored["directory"], "pairs": stored["pairs"], "frame_size": None}


def calibrate_job(app):
    def run(payload: dict, progress) -> dict:
        session_id = payload["session_id"]
        user = app.state.user_store.get(payload["user_id"])
        state = ModuleState(app.state.session_store.data_dir(user.id, session_id), "stereo")
        stored = state.load(default_state())
        pairs = stored["pairs"]
        if len(pairs) < MIN_PAIRS:
            raise RuntimeError(f"双目标定至少需要 {MIN_PAIRS} 对图像，当前 {len(pairs)} 对")
        board = board_from_json(stored["board"])
        session_dir = app.state.session_store.data_dir(user.id, session_id)
        objects, lefts, rights, used, frame_sizes = [], [], [], [], set()
        for index, pair in enumerate(pairs, 1):
            progress(0.05 + 0.5 * index / len(pairs), f"检测左右图 {index}/{len(pairs)}")
            left_entry = {"path": pair["left"]}
            right_entry = {"path": pair["right"]}
            left = detect_entry(left_entry, session_dir, board, stored["min_area_ratio"])
            right = detect_entry(right_entry, session_dir, board, stored["min_area_ratio"])
            pair["left_ok"] = left is not None
            pair["right_ok"] = right is not None
            if left is None or right is None:
                pair["message"] = f"左图：{left_entry.get('message')}；右图：{right_entry.get('message')}"
                continue
            if left_entry["frame_size"] != right_entry["frame_size"]:
                pair["message"] = "左右图像尺寸不一致"
                continue
            pair["message"] = None
            objects.append(left[0])
            lefts.append(left[1])
            rights.append(right[1])
            used.append(pair)
            frame_sizes.add(tuple(left_entry["frame_size"]))
        if len(frame_sizes) > 1:
            raise RuntimeError("各对图像尺寸不一致，请统一分辨率后再标定")
        if len(objects) < MIN_PAIRS:
            raise RuntimeError(f"有效双目样本不足：至少 {MIN_PAIRS} 对，当前 {len(objects)} 对")
        progress(0.65, "读取内参来源")
        try:
            left_intrinsics = resolve_intrinsics(stored["left_intrinsics_source"], app.state.results, user, session_id)
            right_intrinsics = resolve_intrinsics(stored["right_intrinsics_source"], app.state.results, user, session_id)
        except (KeyError, ValueError) as exc:
            raise RuntimeError(f"内参来源不可用：{exc}") from exc
        if (left_intrinsics is None) != (right_intrinsics is None):
            raise RuntimeError("左右内参必须同时引用或同时不引用")
        if left_intrinsics is not None:
            selected_model = stored["model"]
            for side, resolved in (("左", left_intrinsics), ("右", right_intrinsics)):
                referenced_model = resolved[2]
                if referenced_model is not None and referenced_model != selected_model:
                    raise RuntimeError(
                        f"{side}引用内参的畸变模型（{referenced_model}）与本次所选畸变模型（{selected_model}）不一致；"
                        "请引用相同模型的结果，或更换本次所选模型后重试"
                    )
        progress(0.75, "求解双目内外参")
        frame_size = next(iter(frame_sizes))
        output = calibrate_stereo(
            objects,
            lefts,
            rights,
            (int(frame_size[0]), int(frame_size[1])),
            DistortionModel(stored["model"]),
            left_intrinsics=left_intrinsics,
            right_intrinsics=right_intrinsics,
            intrinsics_mode=stored["intrinsics_mode"],
        )
        for pair, error in zip(used, output.per_view_errors, strict=True):
            pair["reprojection_error_px"] = round(float(error), 4)
        progress(0.95, "写入结果")
        meta = app.state.results.save(
            user,
            session_id,
            module="stereo",
            kind="stereo",
            output=output,
            extra={
                "distortion_model": stored["model"],
                "board_config": stored["board"],
                "pair_count": len(used),
                "intrinsics_mode": stored["intrinsics_mode"] if left_intrinsics is not None else "internal",
                "frame_size": [int(frame_size[0]), int(frame_size[1])],
                "pairs": [
                    {
                        "left": pair["left"],
                        "right": pair["right"],
                        "reprojection_error_px": pair["reprojection_error_px"],
                    }
                    for pair in used
                ],
            },
            title="双目标定",
        )
        write_samples(app.state.results.results_dir(user, session_id, meta["id"]), [dict(pair) for pair in used])
        save_calibration_process(app, user, session_id, meta["id"], explain_stereo.calibration_process(lefts, rights, output.data))
        state.save(stored)
        return meta

    return run


add_explain_routes(
    router,
    lambda data, body: explain_stereo.application_process(
        data, [float(value) for value in body["pixel"]], float(body["disparity"])
    ),
)

DESCRIPTOR = ModuleDescriptor(
    id="stereo",
    title="双目标定",
    router=router,
    register_jobs=lambda app: app.state.jobs.register("stereo.calibrate", calibrate_job(app)),
)
