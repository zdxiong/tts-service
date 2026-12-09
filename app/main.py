"""FastAPI 应用装配入口。"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router
from app.config import APP_NAME, WEB_DIR
from app.services import storage


def create_app() -> FastAPI:
    storage.backfill_auto_titles()
    application = FastAPI(
        title=f"{APP_NAME} · VoxCPM2 语音服务",
        version="3.0.0",
        description="本地 VoxCPM2 流式语音合成、音频库与项目源码预览服务",
    )
    application.include_router(api_router)
    application.mount(
        "/static",
        StaticFiles(directory=str(WEB_DIR)),
        name="static",
    )

    @application.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB_DIR / "index.html")

    return application


app = create_app()
