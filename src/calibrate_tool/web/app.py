from __future__ import annotations

from pathlib import Path
from collections.abc import Callable

from fastapi import FastAPI

from ..modules import install_modules
from .camera import CameraHub, DeviceLister, DeviceOpener, default_device_lister, default_device_opener
from .camera import router as camera_router
from .camera import ws_router as camera_ws_router
from ..config import default_cti_dir, parse_cti_dirs
from .jobs import JobManager, router as jobs_router
from .jobs import ws_router as jobs_ws_router
from .paths import router as paths_router
from .results import ResultStore, router as results_router
from .sessions import SessionStore, router as sessions_router
from .uploads import router as uploads_router
from .users import UserStore, router as users_router


def create_app(
    data_root: Path,
    device_opener: DeviceOpener | None = None,
    cti_dir_text: str | None = None,
    simulator_enabled: bool = False,
    clock: Callable[[], float] | None = None,
    device_lister: DeviceLister | None = None,
) -> FastAPI:
    app = FastAPI(title="calibrate-tool", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.user_store = UserStore(data_root / "users")
    app.state.session_store = SessionStore(data_root / "sessions")
    cti_dirs = parse_cti_dirs(cti_dir_text) if cti_dir_text else [default_cti_dir()]
    app.state.cti_dirs = cti_dirs
    app.state.camera_hub = CameraHub(
        device_opener or default_device_opener(lambda: cti_dirs, simulator_enabled), clock=clock
    )
    app.state.simulator_enabled = simulator_enabled
    app.state.device_lister = device_lister or default_device_lister(lambda: cti_dirs, simulator_enabled)
    app.state.jobs = JobManager()
    app.state.results = ResultStore(app.state.session_store)
    app.include_router(users_router)
    app.include_router(sessions_router)
    app.include_router(camera_router)
    app.include_router(camera_ws_router)
    app.include_router(paths_router)
    app.include_router(uploads_router)
    app.include_router(jobs_router)
    app.include_router(jobs_ws_router)
    app.include_router(results_router)
    install_modules(app)
    return app
