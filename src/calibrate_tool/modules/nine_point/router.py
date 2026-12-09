from __future__ import annotations

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from ...boards import detect_board
from ...calibration import calibrate_nine_point
from ...models import BoardConfig
from ...nine_point import GridPoint, default_lattice, draw_selected_points, grid_points, select_lattice
from ...sample_data import generate_mono_sample_set, write_sample_set
from ...web.deps import require_user
from ...web.module_state import ModuleState
from ...web.sessions import HIDDEN_SESSION_MESSAGE, SessionHidden
from ...web.users import User
from .. import ModuleDescriptor
from ...explain import nine_point as explain_nine
from ..common import add_explain_routes, board_from_json, resolve_image_path, resolve_intrinsics, save_calibration_process

PLATFORM_OFFSET_MM = (120.0, 50.0)  # 示例数据里板原点在平台上的位置

router = APIRouter(prefix="/api/sessions/{session_id}/nine_point", tags=["nine_point"])


def default_state() -> dict:
    return {
        "board": BoardConfig().to_dict(),
        "min_area_ratio": 0.08,
        "lattice": {"auto": True, "start_row": 0, "start_col": 0, "step_row": 1, "step_col": 1},
        "intrinsics_source": {"kind": "none", "result_id": None, "text": ""},
        "image_path": None,
        "frame_size": None,
        "image_points": [None] * 9,
        "platform_points": [None] * 9,
        "message": None,
    }


def _ctx(request: Request, user: User, session_id: str):
    sessions = request.app.state.session_store
    try:
        sessions.get(user, session_id)
    except SessionHidden as exc:
        raise HTTPException(status_code=403, detail=HIDDEN_SESSION_MESSAGE) from exc
    session_dir = sessions.data_dir(user.id, session_id)
    return ModuleState(session_dir, "nine_point"), session_dir, request.app


class ConfigRequest(BaseModel):
    """部分更新：为 None 的字段保留原值。"""

    board: dict | None = None
    min_area_ratio: float | None = None
    lattice: dict | None = None
    intrinsics_source: dict | None = None


class ImageRequest(BaseModel):
    path: str | None = None
    capture: bool = False


class PointsRequest(BaseModel):
    image_points: list[list[float] | None] | None = None
    platform_points: list[list[float] | None] | None = None


@router.get("/config")
def get_config(request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    state, _dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    return {key: stored[key] for key in ("board", "min_area_ratio", "lattice", "intrinsics_source")}


@router.put("/config")
def put_config(body: ConfigRequest, request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    state, _dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    if body.board is not None:
        stored["board"] = board_from_json(body.board).to_dict()
    if body.min_area_ratio is not None:
        stored["min_area_ratio"] = body.min_area_ratio
    if body.lattice is not None:
        stored["lattice"].update(body.lattice)
    if body.intrinsics_source is not None:
        stored["intrinsics_source"] = {**stored["intrinsics_source"], **body.intrinsics_source}
    state.save(stored)
    return {key: stored[key] for key in ("board", "min_area_ratio", "lattice", "intrinsics_source")}


@router.get("/points")
def get_points(request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    state, _dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    return {key: stored[key] for key in ("image_path", "frame_size", "image_points", "platform_points", "message")}


@router.put("/points")
def put_points(body: PointsRequest, request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    state, _dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    for key in ("image_points", "platform_points"):
        value = getattr(body, key)
        if value is not None:
            if len(value) != 9:
                raise HTTPException(status_code=400, detail=f"{key} 必须正好 9 行，当前 {len(value)} 行")
            stored[key] = [list(point) if point is not None else None for point in value]
    state.save(stored)
    return {key: stored[key] for key in ("image_path", "frame_size", "image_points", "platform_points", "message")}


def _load_image(session_dir, path: str):
    from ..common import load_gray

    return load_gray(resolve_image_path(session_dir, path))


@router.post("/image")
def set_image(body: ImageRequest, request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    """导入标定板图像或用当前预览帧拍照：自动识别 9 个图像坐标，平台坐标保留。"""
    state, session_dir, app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    if body.capture:
        try:
            info = app.state.camera_hub.capture(user, session_dir)
        except Exception as exc:  # CameraBusy / NotLeasing / CameraNotReady
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        path = info["path"]
    else:
        if not body.path:
            raise HTTPException(status_code=400, detail="请提供图像路径或选择拍照")
        path = body.path
    gray = _load_image(session_dir, path)
    if gray is None:
        raise HTTPException(status_code=400, detail=f"无法读取图像：{path}")
    board = board_from_json(stored["board"])
    detection = detect_board(gray, board)
    stored["image_path"] = path
    stored["frame_size"] = [int(gray.shape[1]), int(gray.shape[0])]
    if not detection.ok or detection.detection is None:
        stored["message"] = detection.message
        state.save(stored)
        return {"ok": False, "message": detection.message, "image_path": path, "image_points": stored["image_points"]}
    points = grid_points(detection.detection, board)
    lattice = stored["lattice"]
    try:
        selected = (
            default_lattice(points)
            if lattice.get("auto", True)
            else select_lattice(
                points, 3, 3, int(lattice["start_row"]), int(lattice["start_col"]), int(lattice["step_row"]), int(lattice["step_col"])
            )
        )
    except ValueError as exc:
        stored["message"] = str(exc)
        state.save(stored)
        return {"ok": False, "message": str(exc), "image_path": path, "image_points": stored["image_points"]}
    stored["image_points"] = [[float(x), float(y)] for x, y in (point.xy for point in selected)]
    stored["message"] = f"已识别 {len(selected)} 个点（编号 1–9）"
    state.save(stored)
    return {"ok": True, "message": stored["message"], "image_path": path, "image_points": stored["image_points"]}


@router.get("/preview")
def preview(request: Request, session_id: str, user: User = Depends(require_user)) -> Response:
    """带 1–9 编号叠加的预览帧（JPEG，仅供显示）。"""
    state, session_dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    if not stored["image_path"]:
        raise HTTPException(status_code=404, detail="尚未导入图像")
    gray = _load_image(session_dir, stored["image_path"])
    if gray is None:
        raise HTTPException(status_code=404, detail="图像已不存在")
    frame = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    selected = [
        GridPoint(index, 0, 0, (float(point[0]), float(point[1])))
        for index, point in enumerate(stored["image_points"])
        if point is not None
    ]
    if selected:
        frame = draw_selected_points(frame, selected)
    scale = min(1.0, 1280 / max(frame.shape[:2]))
    if scale < 1.0:
        frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise HTTPException(status_code=500, detail="预览编码失败")
    return Response(content=encoded.tobytes(), media_type="image/jpeg")


@router.post("/sample-data", status_code=201)
def load_sample_data(request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    """一键示例：合成一张板图，自动取 9 点，并按已知平台位置填好平台坐标。"""
    state, session_dir, app = _ctx(request, user, session_id)
    board = BoardConfig()
    sample_set = generate_mono_sample_set(board, seed=0, view_count=1)
    manifest = write_sample_set(sample_set, session_dir / "nine_point" / "sample_data", subdir="views")
    stored = state.load(default_state())
    stored["board"] = board.to_dict()
    stored["platform_points"] = [None] * 9
    state.save(stored)
    app.state.session_store.mark_sample(user, session_id)
    result = set_image(ImageRequest(path=manifest.image_paths[0].relative_to(session_dir).as_posix()), request, session_id, user)
    if result["ok"]:
        stored = state.load(default_state())
        from ...nine_point import default_lattice, grid_points

        detection = detect_board(_load_image(session_dir, stored["image_path"]), board)
        points = grid_points(detection.detection, board)
        stored["platform_points"] = [
            [point.col * board.square_size_mm + PLATFORM_OFFSET_MM[0], point.row * board.square_size_mm + PLATFORM_OFFSET_MM[1]]
            for point in default_lattice(points)
        ]
        state.save(stored)
    return result


def calibrate_job(app):
    def run(payload: dict, progress) -> dict:
        session_id = payload["session_id"]
        user = app.state.user_store.get(payload["user_id"])
        state = ModuleState(app.state.session_store.data_dir(user.id, session_id), "nine_point")
        stored = state.load(default_state())
        missing_image = [index + 1 for index, point in enumerate(stored["image_points"]) if point is None]
        missing_platform = [index + 1 for index, point in enumerate(stored["platform_points"]) if point is None]
        if missing_image or missing_platform:
            raise RuntimeError(
                f"表格不完整：图像坐标缺第 {missing_image} 行，平台坐标缺第 {missing_platform} 行；请补全 9 行"
            )
        progress(0.3, "读取内参来源")
        try:
            intrinsics = resolve_intrinsics(stored["intrinsics_source"], app.state.results, user, session_id)
        except (KeyError, ValueError) as exc:
            raise RuntimeError(f"内参来源不可用：{exc}") from exc
        progress(0.6, "求解单应")
        output = calibrate_nine_point(
            np.asarray(stored["image_points"], np.float64),
            np.asarray(stored["platform_points"], np.float64),
            intrinsics,
        )
        progress(0.95, "写入结果")
        meta = app.state.results.save(
            user,
            session_id,
            module="nine_point",
            kind="nine_point",
            output=output,
            extra={
                "board_config": stored["board"],
                "undistorted": intrinsics is not None,
                "intrinsics_source": stored["intrinsics_source"].get("kind", "none"),
                "image_path": stored["image_path"],
            },
            title="九点标定",
        )
        save_calibration_process(
            app, user, session_id, meta["id"],
            explain_nine.calibration_process(np.asarray(output.data["fit_image_points"]), np.asarray(stored["platform_points"], np.float64)),
        )
        return meta

    return run


add_explain_routes(
    router,
    lambda data, body: explain_nine.application_process(data, [float(value) for value in body["pixel"]]),
)

DESCRIPTOR = ModuleDescriptor(
    id="nine_point",
    title="九点标定",
    router=router,
    register_jobs=lambda app: app.state.jobs.register("nine_point.calibrate", calibrate_job(app)),
)
