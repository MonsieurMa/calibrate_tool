from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ...calibration import calibrate_mono
from ...models import BoardConfig, BoardKind, DistortionModel
from ...sample_data import generate_mono_sample_set, write_sample_set
from ...session import utc_now, write_samples
from ...web.deps import require_user
from ...web.module_state import ModuleState
from ...web.sessions import HIDDEN_SESSION_MESSAGE, SessionHidden
from ...web.users import READABLE_ALPHABET, User
from .. import ModuleDescriptor
from ...explain import mono as explain_mono
from ..common import add_explain_routes, board_from_json, detect_entry, resolve_image_path, save_calibration_process

MIN_SAMPLES = 6
SAMPLE_DATA_VIEW_COUNT = 12

router = APIRouter(prefix="/api/sessions/{session_id}/mono", tags=["mono"])


def default_state() -> dict:
    return {"board": BoardConfig().to_dict(), "model": DistortionModel.STANDARD_5.value, "min_area_ratio": 0.08, "samples": []}


def _new_entry(path: str, name: str, source: str) -> dict:
    return {
        "id": "".join(secrets.choice(READABLE_ALPHABET) for _ in range(8)),
        "path": path,
        "name": name,
        "created_at": utc_now(),
        "source": source,
        "ok": None,
        "point_count": None,
        "frame_size": None,
        "message": None,
        "reprojection_error_px": None,
    }


def _ctx(request: Request, user: User, session_id: str):
    sessions = request.app.state.session_store
    try:
        sessions.get(user, session_id)
    except SessionHidden as exc:
        raise HTTPException(status_code=403, detail=HIDDEN_SESSION_MESSAGE) from exc
    session_dir = sessions.data_dir(user.id, session_id)
    return ModuleState(session_dir, "mono"), session_dir, request.app


class SamplesRequest(BaseModel):
    paths: list[str]


class SampleDataRequest(BaseModel):
    board_kind: str = "chessboard"
    seed: int = 0
    view_count: int = SAMPLE_DATA_VIEW_COUNT


class ConfigRequest(BaseModel):
    """部分更新：为 None 的字段保留原值。"""

    board: dict | None = None
    model: str | None = None
    min_area_ratio: float | None = None


@router.get("/config")
def get_config(request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    state, _session_dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    return {key: stored[key] for key in ("board", "model", "min_area_ratio")}


@router.put("/config")
def put_config(body: ConfigRequest, request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    state, _session_dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    if body.board is not None:
        stored["board"] = board_from_json(body.board).to_dict()
    if body.model is not None:
        stored["model"] = DistortionModel(body.model).value
    if body.min_area_ratio is not None:
        stored["min_area_ratio"] = body.min_area_ratio
    state.save(stored)
    return {key: stored[key] for key in ("board", "model", "min_area_ratio")}


@router.get("/samples")
def list_samples(request: Request, session_id: str, user: User = Depends(require_user)) -> list[dict]:
    state, _session_dir, _app = _ctx(request, user, session_id)
    return state.load(default_state())["samples"]


@router.post("/samples", status_code=201)
def add_samples(body: SamplesRequest, request: Request, session_id: str, user: User = Depends(require_user)) -> list[dict]:
    state, session_dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    added = []
    for path in body.paths:
        try:
            resolved = resolve_image_path(session_dir, path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        entry = _new_entry(path, resolved.name, "import")
        stored["samples"].append(entry)
        added.append(entry)
    state.save(stored)
    return added


@router.delete("/samples/{sample_id}", status_code=204)
def delete_sample(sample_id: str, request: Request, session_id: str, user: User = Depends(require_user)) -> None:
    state, _session_dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    stored["samples"] = [item for item in stored["samples"] if item["id"] != sample_id]
    state.save(stored)


@router.post("/sample-data", status_code=201)
def load_sample_data(
    request: Request, session_id: str, user: User = Depends(require_user), body: SampleDataRequest | None = None
) -> list[dict]:
    body = body or SampleDataRequest()
    state, session_dir, app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    if body.board_kind == BoardKind.CIRCLES.value:
        board = BoardConfig(kind=BoardKind.CIRCLES, rows=5, cols=8)
    elif body.board_kind == BoardKind.CHARUCO.value:
        board = BoardConfig(kind=BoardKind.CHARUCO, rows=5, cols=7, square_size_mm=30.0, marker_size_mm=22.0)
    else:
        board = BoardConfig(kind=BoardKind.CHESSBOARD)
    sample_set = generate_mono_sample_set(board, seed=body.seed, view_count=body.view_count)
    manifest = write_sample_set(sample_set, session_dir / "mono" / "sample_data", subdir="views")
    stored["samples"] = [
        _new_entry(path.relative_to(session_dir).as_posix(), view.file_name, "sample_data")
        for path, view in zip(manifest.image_paths, sample_set.views, strict=True)
    ]
    stored["board"] = board.to_dict()
    state.save(stored)
    app.state.session_store.mark_sample(user, session_id)
    return stored["samples"]


def calibrate_job(app):
    def run(payload: dict, progress) -> dict:
        session_id = payload["session_id"]
        user = app.state.user_store.get(payload["user_id"])
        state = ModuleState(app.state.session_store.data_dir(user.id, session_id), "mono")
        stored = state.load(default_state())
        samples = stored["samples"]
        if len(samples) < MIN_SAMPLES:
            raise RuntimeError(f"至少需要 {MIN_SAMPLES} 张样本，当前 {len(samples)} 张")
        board = board_from_json(stored["board"])
        session_dir = app.state.session_store.data_dir(user.id, session_id)
        objects, images, used, frame_sizes = [], [], [], set()
        for index, entry in enumerate(samples, 1):
            progress(0.05 + 0.55 * index / len(samples), f"检测样本 {index}/{len(samples)}")
            detected = detect_entry(entry, session_dir, board, stored["min_area_ratio"])
            if detected is None:
                continue
            objects.append(detected[0])
            images.append(detected[1])
            used.append(entry)
            frame_sizes.add(tuple(entry["frame_size"]))
        if len(frame_sizes) > 1:
            raise RuntimeError("样本图像尺寸不一致，请统一分辨率后再标定")
        if len(objects) < MIN_SAMPLES:
            raise RuntimeError(
                f"有效样本不足：至少需要 {MIN_SAMPLES} 张检测到标定板的图像，当前 {len(objects)} 张"
            )
        frame_size = next(iter(frame_sizes))
        progress(0.7, "求解内参与畸变")
        model = DistortionModel(stored["model"])
        output = calibrate_mono(objects, images, (int(frame_size[0]), int(frame_size[1])), model)
        for entry, error in zip(used, output.per_view_errors, strict=True):
            entry["reprojection_error_px"] = round(float(error), 4)
        progress(0.95, "写入结果")
        meta = app.state.results.save(
            user,
            session_id,
            module="mono",
            kind="mono",
            output=output,
            extra={
                "distortion_model": model.value,
                "board_config": board.to_dict(),
                "sample_count": len(used),
                "sample_paths": [entry["path"] for entry in used],
                "frame_size": [int(frame_size[0]), int(frame_size[1])],
            },
            title=f"张氏标定 {model.value}",
        )
        write_samples(app.state.results.results_dir(user, session_id, meta["id"]), [dict(entry) for entry in used])
        save_calibration_process(
            app, user, session_id, meta["id"],
            explain_mono.calibration_process(
                objects, images, (int(frame_size[0]), int(frame_size[1])), model,
                final={
                    "camera_matrix": output.data["camera_matrix"],
                    "distortion_coefficients": output.data["distortion_coefficients"],
                    "rvecs": output.data["rvecs"],
                    "tvecs": output.data["tvecs"],
                    "per_view_errors": output.per_view_errors,
                },
            ),
        )
        state.save(stored)
        return meta

    return run


add_explain_routes(
    router,
    lambda data, body: explain_mono.application_process(
        data, int(body["view_index"]), [float(value) for value in body["point"]]
    ),
)

DESCRIPTOR = ModuleDescriptor(
    id="mono",
    title="张氏标定",
    router=router,
    register_jobs=lambda app: app.state.jobs.register("mono.calibrate", calibrate_job(app)),
)
