"""API 路由聚合。"""
from __future__ import annotations

from fastapi import APIRouter

from app.api import audio, creation, docs, doubao, meta, project, service, stream, tts

api_router = APIRouter()
api_router.include_router(meta.router)
api_router.include_router(creation.router)
api_router.include_router(docs.router)
api_router.include_router(project.router)
api_router.include_router(service.router)
api_router.include_router(service.services_router)
api_router.include_router(service.agent_router)
api_router.include_router(tts.router)
api_router.include_router(audio.router)
api_router.include_router(stream.router)
api_router.include_router(doubao.router)
