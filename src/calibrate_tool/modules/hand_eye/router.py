from __future__ import annotations

import secrets

import numpy as np

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ...hand_eye import PoseInputConfig, calibrate_hand_eye, parse_pose_text, solve_target_poses
from ...models import BoardConfig, DistortionModel, HandEyeType
from ...sample_data import generate_hand_eye_sample_set, write_hand_eye_sample_set
from ...session import utc_now
from ...web.deps import require_user
from ...web.module_state import ModuleState
from ...web.sessions import HIDDEN_SESSION_MESSAGE, SessionHidden
from ...web.users import READABLE_ALPHABET, User
from .. import ModuleDescriptor
from ...explain import hand_eye as explain_hand_eye
from ..common import add_explain_routes, board_from_json, detect_entry, resolve_image_path, resolve_intrinsics, save_calibration_process

MIN_POSES = 3
METHODS = [
    "CALIB_HAND_EYE_TSAI",
    "CALIB_HAND_EYE_PARK",
    "CALIB_HAND_EYE_HORAUD",
    "CALIB_HAND_EYE_ANDREFF",
    "CALIB_HAND_EYE_DANIILIDIS",
]

router = APIRouter(prefix="/api/sessions/{session_id}/hand_eye", tags=["hand_eye"])


def default_state() -> dict:
    return {
        "board": BoardConfig().to_dict(),
        "min_area_ratio": 0.08,
        "hand_eye_type": HandEyeType.EYE_IN_HAND.value,
        "method": METHODS[0],
        "rotation_format": "quat_xyzw",
        "pose_convention": "flange_to_base",
        "intrinsics_source": {"kind": "none", "result_id": None, "text": ""},
        "pose_text": "",
        "samples": [],
    }


def _ctx(request: Request, user: User, session_id: str):
    sessions = request.app.state.session_store
    try:
        sessions.get(user, session_id)
    except SessionHidden as exc:
        raise HTTPException(status_code=403, detail=HIDDEN_SESSION_MESSAGE) from exc
    session_dir = sessions.data_dir(user.id, session_id)
    return ModuleState(session_dir, "hand_eye"), session_dir, request.app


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
    }


class ConfigRequest(BaseModel):
    """部分更新：为 None 的字段保留原值。"""

    board: dict | None = None
    min_area_ratio: float | None = None
    hand_eye_type: str | None = None
    method: str | None = None
    rotation_format: str | None = None
    pose_convention: str | None = None
    intrinsics_source: dict | None = None


class SamplesRequest(BaseModel):
    paths: list[str]


class PosesRequest(BaseModel):
    text: str


class SampleDataRequest(BaseModel):
    hand_eye_type: str = HandEyeType.EYE_IN_HAND.value
    seed: int = 0
    pose_count: int = 8


def _public_config(stored: dict) -> dict:
    return {
        key: stored[key]
        for key in (
            "board",
            "min_area_ratio",
            "hand_eye_type",
            "method",
            "rotation_format",
            "pose_convention",
            "intrinsics_source",
            "pose_text",
        )
    }


@router.get("/config")
def get_config(request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    state, _dir, _app = _ctx(request, user, session_id)
    return _public_config(state.load(default_state()))


@router.put("/config")
def put_config(body: ConfigRequest, request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    state, _dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    if body.method is not None and body.method not in METHODS:
        raise HTTPException(status_code=400, detail=f"不支持的手眼方法：{body.method}；可选 {' / '.join(METHODS)}")
    if body.pose_convention is not None and body.pose_convention not in ("flange_to_base", "base_to_flange"):
        raise HTTPException(status_code=400, detail="pose_convention 只能是 flange_to_base 或 base_to_flange")
    if body.board is not None:
        stored["board"] = board_from_json(body.board).to_dict()
    if body.min_area_ratio is not None:
        stored["min_area_ratio"] = body.min_area_ratio
    if body.hand_eye_type is not None:
        stored["hand_eye_type"] = HandEyeType(body.hand_eye_type).value
    if body.method is not None:
        stored["method"] = body.method
    if body.rotation_format is not None:
        stored["rotation_format"] = body.rotation_format
    if body.pose_convention is not None:
        stored["pose_convention"] = body.pose_convention
    if body.intrinsics_source is not None:
        stored["intrinsics_source"] = {**stored["intrinsics_source"], **body.intrinsics_source}
    state.save(stored)
    return _public_config(stored)


@router.put("/poses")
def put_poses(body: PosesRequest, request: Request, session_id: str, user: User = Depends(require_user)) -> dict:
    """手眼位姿只支持粘贴文本：每行 x y z + 旋转。解析错误在这里就报出来。"""
    state, _dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    config = PoseInputConfig(stored["rotation_format"], stored["pose_convention"])
    try:
        rotations, _translations = parse_pose_text(body.text, config)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    stored["pose_text"] = body.text
    state.save(stored)
    return {**_public_config(stored), "pose_count": len(rotations)}


@router.get("/samples")
def list_samples(request: Request, session_id: str, user: User = Depends(require_user)) -> list[dict]:
    state, _dir, _app = _ctx(request, user, session_id)
    return state.load(default_state())["samples"]


@router.post("/samples", status_code=201)
def add_samples(body: SamplesRequest, request: Request, session_id: str, user: User = Depends(require_user)) -> list[dict]:
    """按位姿顺序一行一张图；图像顺序必须与位姿文本顺序一致。"""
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
    state, _dir, _app = _ctx(request, user, session_id)
    stored = state.load(default_state())
    stored["samples"] = [item for item in stored["samples"] if item["id"] != sample_id]
    state.save(stored)


@router.post("/sample-data", status_code=201)
def load_sample_data(
    request: Request, session_id: str, user: User = Depends(require_user), body: SampleDataRequest | None = None
) -> dict:
    body = body or SampleDataRequest()
    """一键示例：按已知手眼矩阵合成 8 个位姿的图与对应位姿文本。"""
    state, session_dir, app = _ctx(request, user, session_id)
    eye = HandEyeType(body.hand_eye_type)
    board = BoardConfig()
    sample_set = generate_hand_eye_sample_set(eye, board, seed=body.seed, pose_count=body.pose_count)
    manifest = write_hand_eye_sample_set(sample_set, session_dir)
    stored = state.load(default_state())
    stored.update(
        board=board.to_dict(),
        hand_eye_type=eye.value,
        pose_text=sample_set.pose_text,
        samples=[
            _new_entry(
                path.relative_to(session_dir).as_posix(), path.name, "sample_data"
            )
            for path in manifest.image_paths
        ],
    )
    state.save(stored)
    app.state.session_store.mark_sample(user, session_id)
    return {"pose_count": len(sample_set.views), "pose_text": sample_set.pose_text}


def calibrate_job(app):
    def run(payload: dict, progress) -> dict:
        session_id = payload["session_id"]
        user = app.state.user_store.get(payload["user_id"])
        state = ModuleState(app.state.session_store.data_dir(user.id, session_id), "hand_eye")
        stored = state.load(default_state())
        samples = stored["samples"]
        if len(samples) < MIN_POSES:
            raise RuntimeError(f"手眼标定至少需要 {MIN_POSES} 个位姿，当前 {len(samples)} 张图")
        progress(0.1, "解析机器人位姿")
        config = PoseInputConfig(stored["rotation_format"], stored["pose_convention"])
        try:
            rotations, translations = parse_pose_text(stored["pose_text"], config)
        except Exception as exc:
            raise RuntimeError(f"位姿文本无法解析：{exc}") from exc
        if len(rotations) != len(samples):
            raise RuntimeError(
                f"机器人位姿数量（{len(rotations)}）与图像数量（{len(samples)}）不一致；"
                "请保证一行位姿对应一张图"
            )
        try:
            intrinsics = resolve_intrinsics(stored["intrinsics_source"], app.state.results, user, session_id)
        except (KeyError, ValueError) as exc:
            raise RuntimeError(f"内参来源不可用：{exc}") from exc
        if intrinsics is None:
            raise RuntimeError("手眼标定必须提供内参：请引用张氏结果或手动粘贴内参")
        progress(0.2, "检测标定板")
        board = board_from_json(stored["board"])
        session_dir = app.state.session_store.data_dir(user.id, session_id)
        objects, images, used = [], [], []
        for index, entry in enumerate(samples, 1):
            progress(0.2 + 0.4 * index / len(samples), f"检测样本 {index}/{len(samples)}")
            detected = detect_entry(entry, session_dir, board, stored["min_area_ratio"])
            if detected is None:
                continue
            objects.append(detected[0])
            images.append(detected[1])
            used.append(entry)
        if len(objects) != len(rotations):
            raise RuntimeError(
                f"有 {len(samples) - len(objects)} 张图未检测到标定板；位姿与图像必须一一对应，请剔除或重拍"
            )
        progress(0.7, "求解各法兰位姿下的板位姿")
        rvecs, tvecs = solve_target_poses(
            objects, images, intrinsics[0], intrinsics[1],
            intrinsics[2] if intrinsics[2] is not None else DistortionModel.STANDARD_5.value,
        )
        progress(0.85, "求解手眼矩阵")
        output = calibrate_hand_eye(
            HandEyeType(stored["hand_eye_type"]),
            stored["method"],
            rotations,
            translations,
            rvecs,
            tvecs,
            pose_convention=stored["pose_convention"],
        )
        residuals = explain_hand_eye.ax_xb_residuals(
            rotations,
            translations,
            rvecs,
            tvecs,
            output.data["hand_eye_type"],
            output.data["rotation"],
            output.data["translation"],
        )
        progress(0.95, "写入结果")
        meta = app.state.results.save(
            user,
            session_id,
            module="hand_eye",
            kind="hand_eye",
            output=output,
            extra={
                "hand_eye_type": stored["hand_eye_type"],
                "method": stored["method"],
                "board_config": stored["board"],
                "sample_count": len(used),
                "pose_convention": stored["pose_convention"],
                "intrinsics_source": stored["intrinsics_source"].get("kind", "none"),
                "sample_paths": [entry["path"] for entry in used],
                "target_poses": [
                    {"rvec": np.asarray(rvec, np.float64).ravel().tolist(), "tvec": np.asarray(tvec, np.float64).ravel().tolist()}
                    for rvec, tvec in zip(rvecs, tvecs, strict=True)
                ],
                "robot_poses": [
                    {"rotation": np.asarray(rot, np.float64).tolist(), "translation": np.asarray(tr, np.float64).ravel().tolist()}
                    for rot, tr in zip(rotations, translations, strict=True)
                ],
                "rotation_error_deg": [round(value, 4) for value in residuals["rotation_error_deg"]],
                "translation_error_mm": [round(value, 4) for value in residuals["translation_error_mm"]],
                "rotation_error_deg_max": round(max(residuals["rotation_error_deg"], default=0.0), 4),
                "translation_error_mm_max": round(max(residuals["translation_error_mm"], default=0.0), 4),
            },
            title=f"手眼标定 {stored['hand_eye_type']}",
        )
        save_calibration_process(
            app, user, session_id, meta["id"],
            explain_hand_eye.calibration_process(rotations, translations, rvecs, tvecs, output.data),
        )
        state.save(stored)
        return meta

    return run


add_explain_routes(
    router,
    lambda data, body: explain_hand_eye.application_process(
        data, str(body["pose_line"]), [float(value) for value in body["point"]], HandEyeType(data["hand_eye_type"])
    ),
)

DESCRIPTOR = ModuleDescriptor(
    id="hand_eye",
    title="手眼标定",
    router=router,
    register_jobs=lambda app: app.state.jobs.register("hand_eye.calibrate", calibrate_job(app)),
)
