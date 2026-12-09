from __future__ import annotations

import asyncio
import logging
import secrets
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from pydantic import BaseModel
from starlette.websockets import WebSocketDisconnect

from ..session import utc_now
from .deps import require_user
from .users import READABLE_ALPHABET, User

ProgressCallback = Callable[[float, str], None]
JobFunction = Callable[[Any, ProgressCallback], Any]
HIDDEN_JOB_MESSAGE = "任务不存在或无权访问"
TERMINAL_STATES = {"done", "failed"}

router = APIRouter(prefix="/api/jobs", tags=["jobs"])
ws_router = APIRouter(prefix="/ws/jobs")
LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class Job:
    id: str
    owner_id: str
    kind: str
    status: str = "queued"  # queued | running | done | failed
    progress: float = 0.0
    message: str = ""
    result: Any = None
    error: str | None = None
    created_at: str = field(default_factory=utc_now)


class JobHidden(Exception):
    pass


class JobManager:
    """后台任务：标定计算在线程池执行，状态对归属者可见。"""

    def __init__(self, max_workers: int = 2) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="job")
        self._kinds: dict[str, JobFunction] = {}
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}

    def register(self, kind: str, function: JobFunction) -> None:
        self._kinds[kind] = function

    def submit(self, owner: User, kind: str, payload: Any) -> Job:
        function = self._kinds.get(kind)
        if function is None:
            raise KeyError(kind)
        if isinstance(payload, dict):
            payload = {**payload, "user_id": owner.id}
        job = Job(
            id="".join(secrets.choice(READABLE_ALPHABET) for _ in range(16)),
            owner_id=owner.id,
            kind=kind,
        )
        with self._lock:
            self._jobs[job.id] = job
        self._executor.submit(self._run, job, function, payload)
        return job

    def _run(self, job: Job, function: JobFunction, payload: Any) -> None:
        job.status = "running"

        def progress(fraction: float, message: str = "") -> None:
            job.progress = max(0.0, min(1.0, float(fraction)))
            if message:
                job.message = message

        try:
            job.result = function(payload, progress)
            job.progress = 1.0
            job.status = "done"
        except Exception as exc:  # 面向用户的错误原样透出，其余记录日志
            LOGGER.exception("任务 %s 失败", job.kind)
            job.status = "failed"
            job.error = str(exc) or exc.__class__.__name__

    def get(self, owner: User, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None or job.owner_id != owner.id:
            raise JobHidden()
        return job

    def list(self, owner: User) -> list[Job]:
        with self._lock:
            jobs = [job for job in self._jobs.values() if job.owner_id == owner.id]
        return sorted(jobs, key=lambda item: item.created_at, reverse=True)

    def snapshot(self, job: Job) -> dict:
        data = asdict(job)
        data.pop("owner_id")
        return data


class JobRequest(BaseModel):
    kind: str
    payload: Any = None


def _jobs(request: Request) -> JobManager:
    return request.app.state.jobs


@router.post("", status_code=202)
def submit_job(body: JobRequest, request: Request, user: User = Depends(require_user)) -> dict:
    try:
        return _jobs(request).snapshot(_jobs(request).submit(user, body.kind, body.payload))
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=f"未知的任务类型：{body.kind}") from exc


@router.get("")
def list_jobs(request: Request, user: User = Depends(require_user)) -> list[dict]:
    return [_jobs(request).snapshot(job) for job in _jobs(request).list(user)]


@router.get("/{job_id}")
def get_job(job_id: str, request: Request, user: User = Depends(require_user)) -> dict:
    try:
        return _jobs(request).snapshot(_jobs(request).get(user, job_id))
    except JobHidden as exc:
        raise HTTPException(status_code=403, detail=HIDDEN_JOB_MESSAGE) from exc


@ws_router.websocket("/{job_id}")
async def job_stream(job_id: str, websocket: WebSocket) -> None:
    """进度推送：100ms 轮询内存状态，状态变化才发送，终态发完即关。"""
    user = websocket.app.state.user_store.get(websocket.query_params.get("uid", ""))
    await websocket.accept()
    if user is None:
        await websocket.send_json({"type": "error", "code": 401, "reason": "用户不存在"})
        await websocket.close(code=4401)
        return
    jobs: JobManager = websocket.app.state.jobs
    try:
        jobs.get(user, job_id)
    except JobHidden:
        await websocket.send_json({"type": "error", "code": 403, "reason": HIDDEN_JOB_MESSAGE})
        await websocket.close(code=4403)
        return
    last_sent: str | None = None
    try:
        while True:
            snapshot = jobs.snapshot(jobs.get(user, job_id))
            fingerprint = f"{snapshot['status']}|{snapshot['progress']:.3f}|{snapshot['message']}"
            if fingerprint != last_sent:
                await websocket.send_json(snapshot)
                last_sent = fingerprint
            if snapshot["status"] in TERMINAL_STATES:
                await websocket.close(code=1000)
                return
            await asyncio.sleep(0.1)
    except WebSocketDisconnect:
        pass
