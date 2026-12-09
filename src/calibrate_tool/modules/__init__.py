"""标定模块插件注册表。

每个模块是一个独立包，只依赖核心算法与 web 基础设施（会话/结果库/任务），模块之间互不 import；
模块间唯一的耦合是通过 ``web.results`` 显式引用结果或手动内参（ADR-0027）。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import APIRouter, Depends, FastAPI

from .common import common_router
from ..web.deps import require_user
from ..web.users import User


@dataclass(slots=True, frozen=True)
class ModuleDescriptor:
    id: str
    title: str
    router: APIRouter
    register_jobs: Callable[[FastAPI], None]


def _descriptors() -> tuple[ModuleDescriptor, ...]:
    from .hand_eye import DESCRIPTOR as HAND_EYE
    from .mono import DESCRIPTOR as MONO
    from .nine_point import DESCRIPTOR as NINE_POINT
    from .stereo import DESCRIPTOR as STEREO

    return (MONO, NINE_POINT, STEREO, HAND_EYE)


def install_modules(app: FastAPI) -> list[dict]:
    descriptors = _descriptors()
    app.state.modules = [{"id": item.id, "title": item.title} for item in descriptors]
    app.include_router(common_router)
    for descriptor in descriptors:
        app.include_router(descriptor.router)
        descriptor.register_jobs(app)
    modules_router = APIRouter(prefix="/api", tags=["modules"])

    @modules_router.get("/modules")
    def list_modules(user: User = Depends(require_user)) -> list[dict]:
        return app.state.modules

    app.include_router(modules_router)
    return app.state.modules
