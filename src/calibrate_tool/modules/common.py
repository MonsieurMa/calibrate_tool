from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from ..models import BoardKind
from ..nine_point import grid_points
from ..web.deps import require_user
from ..web.results import HIDDEN_RESULT_MESSAGE, ResultHidden
from ..web.sessions import HIDDEN_SESSION_MESSAGE, SessionHidden
from ..web.users import User

common_router = APIRouter(prefix="/api/sessions/{session_id}", tags=["images"])


class ImageRequest(BaseModel):
    path: str
    max_side: int = 1280


class BoardTextureRequest(BaseModel):
    path: str
    board: dict
    px_per_mm: float = 4.0


def _session_dir_or_403(request: Request, user: User, session_id: str) -> Path:
    try:
        request.app.state.session_store.get(user, session_id)
    except SessionHidden as exc:
        raise HTTPException(status_code=403, detail=HIDDEN_SESSION_MESSAGE) from exc
    return request.app.state.session_store.data_dir(user.id, session_id)


def _load_color(path: Path) -> np.ndarray | None:
    return cv2.imread(str(path), cv2.IMREAD_COLOR)


def _jpeg(frame: np.ndarray, quality: int = 88) -> Response:
    ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise HTTPException(status_code=500, detail="预览编码失败")
    return Response(content=encoded.tobytes(), media_type="image/jpeg")


@common_router.post("/image/preview")
def image_preview(session_id: str, body: ImageRequest, request: Request, user: User = Depends(require_user)) -> Response:
    """任意会话图像的预览帧（JPEG，长边 ≤ max_side）——仅供显示，不落盘。"""
    session_dir = _session_dir_or_403(request, user, session_id)
    try:
        frame = _load_color(resolve_image_path(session_dir, body.path))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if frame is None:
        raise HTTPException(status_code=404, detail=f"无法读取图像：{body.path}")
    scale = min(1.0, body.max_side / max(frame.shape[:2]))
    if scale < 1.0:
        frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return _jpeg(frame)


@common_router.get("/ground-truth")
def ground_truth(session_id: str, request: Request, user: User = Depends(require_user)) -> dict:
    """示例数据的真值（ground_truth.yaml）；没有示例数据时 404。"""
    session_dir = _session_dir_or_403(request, user, session_id)
    candidates = [session_dir / "ground_truth.yaml"] + [
        session_dir / module / "sample_data" / "ground_truth.yaml"
        for module in ("mono", "nine_point", "stereo", "hand_eye")
    ]
    existing = [path for path in candidates if path.is_file()]
    if not existing:
        raise HTTPException(status_code=404, detail="本会话没有示例数据真值")
    path = max(existing, key=lambda item: item.stat().st_mtime)
    storage = cv2.FileStorage(str(path), cv2.FILE_STORAGE_READ)
    try:
        return _node_to_plain(storage.root())
    finally:
        storage.release()


def _node_to_plain(node) -> object:
    if node.empty():
        return None
    if node.isSeq():
        return [_node_to_plain(node.at(index)) for index in range(node.size())]
    if node.isMap():
        keys = list(node.keys())
        if keys and {"dt", "data"} <= set(keys) and set(keys) <= {"sizes", "rows", "cols", "dt", "data"}:
            # OpenCV 5 把矩阵节点呈现成 sizes/dt/data 的 map；用 mat() 还原成嵌套列表。
            return np.asarray(node.mat()).tolist()
        return {key: _node_to_plain(node.getNode(key)) for key in keys}
    if node.isInt():
        return int(node.real())
    if node.isReal():
        return float(node.real())
    if node.isString():
        return node.string()
    return node.real()


@common_router.post("/board-texture")
def board_texture(session_id: str, body: BoardTextureRequest, request: Request, user: User = Depends(require_user)) -> Response:
    """把照片里的标定板按检测角点透视校正为俯视贴图：固定 px/mm，直接贴到 3D 的板平面上。"""
    session_dir = _session_dir_or_403(request, user, session_id)
    board = board_from_json(body.board)
    try:
        path = resolve_image_path(session_dir, body.path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    frame = _load_color(path)
    if frame is None:
        raise HTTPException(status_code=404, detail=f"无法读取图像：{body.path}")
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    detection = detect_board(gray, board)
    if not detection.ok or detection.detection is None:
        raise HTTPException(status_code=422, detail=f"未检测到标定板，无法生成贴图：{detection.message}")
    points = grid_points(detection.detection, board)
    s_px = board.square_size_mm * body.px_per_mm
    if board.kind == BoardKind.CHARUCO:
        width, height = board.cols * s_px, board.rows * s_px
        offset_x = offset_y = s_px
    elif board.kind == BoardKind.CIRCLES:
        width, height = (board.cols + 1) * s_px, (board.rows + 1) * s_px
        offset_x = offset_y = 0.5 * s_px
    else:
        width, height = (board.cols + 1) * s_px, (board.rows + 1) * s_px
        offset_x = offset_y = s_px
    corners = {
        "tl": min(points, key=lambda p: (p.row, p.col)),
        "tr": min(points, key=lambda p: (p.row, -p.col)),
        "br": min(points, key=lambda p: (-p.row, -p.col)),
        "bl": min(points, key=lambda p: (-p.row, p.col)),
    }
    src = np.float32([corners[key].xy for key in ("tl", "tr", "br", "bl")])
    x0, y0 = offset_x, offset_y
    x1, y1 = offset_x + board.cols * s_px, offset_y + board.rows * s_px
    dst = np.float32([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
    transform = cv2.getPerspectiveTransform(src, dst)
    texture = cv2.warpPerspective(
        frame, transform, (int(round(width)), int(round(height))), flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255),
    )
    return _jpeg(texture, 92)

from ..boards import detect_board
from ..models import BoardConfig
from ..quality import evaluate_detection


def board_from_json(data: dict) -> BoardConfig:
    return BoardConfig(**{key: value for key, value in data.items() if key in BoardConfig.__dataclass_fields__})


def resolve_image_path(session_dir: Path, path: str) -> Path:
    """绝对路径原样使用；相对路径必须在会话目录内（防止穿越到别人的会话）。"""
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate
    resolved = (session_dir / candidate).resolve()
    if not resolved.is_relative_to(session_dir.resolve()):
        raise ValueError(f"非法的相对路径：{path}")
    return resolved


def load_gray(path: Path) -> np.ndarray | None:
    frame = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if frame is None:
        return None
    if frame.ndim == 3:
        return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return frame


def detect_entry(entry: dict, session_dir: Path, board: BoardConfig, min_area_ratio: float):
    """对一条样本记录做检测并把结果写回记录；返回 (object_points, image_points) 或 None。"""
    path = resolve_image_path(session_dir, entry["path"])
    gray = load_gray(path)
    if gray is None:
        entry.update(ok=False, message="图像读取失败", point_count=0)
        return None
    frame_size = (int(gray.shape[1]), int(gray.shape[0]))
    entry["frame_size"] = list(frame_size)
    result = detect_board(gray, board)
    if not result.ok or result.detection is None:
        entry.update(ok=False, message=result.message, point_count=0)
        return None
    sharpness, area, spread, reason = evaluate_detection(gray, result.detection, board, frame_size, min_area_ratio)
    entry.update(
        ok=True,
        message=result.message,
        point_count=int(len(result.detection.image_points)),
        sharpness=round(float(sharpness), 3),
        area_ratio=round(float(area), 4),
        spread=round(float(spread), 4),
        accepted=reason is None,
        rejection_reason=reason,
    )
    return result.detection.object_points, result.detection.image_points


def parse_intrinsics_text(text: str) -> tuple[np.ndarray, np.ndarray]:
    """粘贴的内参：前 9 个数是 3×3 内参矩阵（行主序），其后 4/5/8/12/14 个数是畸变系数。"""
    values = [float(item) for item in text.replace(",", " ").replace(";", " ").split()]
    if len(values) not in (9, 13, 14, 17, 21, 23):
        raise ValueError(
            f"内参应为 9 个数（3×3 矩阵），其后可选 4/5/8/12/14 个畸变系数；当前 {len(values)} 个数"
        )
    camera_matrix = np.asarray(values[:9], np.float64).reshape(3, 3)
    distortion = np.asarray(values[9:] or [0.0] * 5, np.float64)
    return camera_matrix, distortion


def resolve_intrinsics(source: dict | None, results, user, session_id: str):
    """内参来源 → (K, d, 畸变模型)：``none`` 返回 None；``result`` 从结果库读（含模型）；
    ``manual`` 解析粘贴文本，系数按调用方所选模型解释（模型返回 None）。"""
    if not source or source.get("kind", "none") == "none":
        return None
    if source["kind"] == "result":
        try:
            payload = results.load_data(user, session_id, source["result_id"])
        except ResultHidden as exc:
            raise ValueError(
                f"引用的标定结果不存在或已被删除（{source['result_id']}）；请重新选择"
            ) from exc
        return results.read_intrinsics(payload)
    if source["kind"] == "manual":
        camera_matrix, distortion = parse_intrinsics_text(source.get("text", ""))
        return camera_matrix, distortion, None
    raise ValueError(f"未知的内参来源：{source.get('kind')}")


def save_calibration_process(app, user, session_id: str, result_id: str, payload: dict) -> None:
    """标定 Job 顺带产出的“标定计算过程”，存入结果目录供离线回看。"""
    app.state.results.save_extra(user, session_id, result_id, "explain_calibration", payload)


def add_explain_routes(router: APIRouter, application) -> None:
    """为模块挂上两个“计算过程”端点；``application(result_data, body)`` 由各模块提供。"""

    @router.get("/results/{result_id}/explain")
    def get_explain(session_id: str, result_id: str, request: Request, user: User = Depends(require_user)) -> dict:
        results = request.app.state.results
        try:
            results.get(user, session_id, result_id)
            payload = results.load_extra(user, session_id, result_id, "explain_calibration")
        except (SessionHidden, ResultHidden) as exc:
            raise HTTPException(
                status_code=403 if isinstance(exc, SessionHidden) else 404,
                detail=HIDDEN_SESSION_MESSAGE if isinstance(exc, SessionHidden) else HIDDEN_RESULT_MESSAGE,
            ) from exc
        if payload is None:
            raise HTTPException(status_code=404, detail="该结果没有计算过程（旧结果需要重新标定）")
        return payload

    @router.post("/explain/application")
    def application_process(session_id: str, body: dict, request: Request, user: User = Depends(require_user)) -> dict:
        results = request.app.state.results
        try:
            data = results.load_data(user, session_id, str(body.get("result_id", "")))
        except (SessionHidden, ResultHidden) as exc:
            raise HTTPException(
                status_code=403 if isinstance(exc, SessionHidden) else 404,
                detail=HIDDEN_SESSION_MESSAGE if isinstance(exc, SessionHidden) else HIDDEN_RESULT_MESSAGE,
            ) from exc
        try:
            return application(data, body)
        except (KeyError, ValueError, IndexError) as exc:
            raise HTTPException(status_code=400, detail=f"应用计算过程输入无效：{exc}") from exc
