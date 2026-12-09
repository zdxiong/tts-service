"""健康检查与元数据接口。"""
from __future__ import annotations

from fastapi import APIRouter

from app.config import APP_NAME, LANGUAGES, SPEAKERS
from app.core.model_manager import manager

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "service": "voxcpm2-tts",
        "app": APP_NAME,
        "model": "VoxCPM2",
        "resident_models": manager.resident_modes,
    }


@router.get("/speakers")
def get_speakers() -> dict[str, list[str]]:
    return {"speakers": SPEAKERS}


@router.get("/languages")
def get_languages() -> dict[str, list[str]]:
    return {"languages": LANGUAGES}
