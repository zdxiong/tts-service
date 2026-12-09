"""AI 文案创作接口：由 Dify 生成可直接朗读的正文。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.config import DIFY_DEFAULT_SCRIPT_CHARS, DIFY_MAX_QUERY_CHARS, MAX_TEXT_CHARS
from app.services.dify_llm import DifyConfig, DifyError, generate_speech_script

router = APIRouter(prefix="/api/creation", tags=["creation"])


class CreationScriptRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=DIFY_MAX_QUERY_CHARS)
    max_chars: int = Field(
        default=DIFY_DEFAULT_SCRIPT_CHARS,
        ge=100,
        le=min(MAX_TEXT_CHARS, DIFY_MAX_QUERY_CHARS),
    )
    conversation_id: str = Field(default="", max_length=128)


@router.get("/config")
def creation_config() -> dict[str, Any]:
    config = DifyConfig.from_env()
    return {
        "provider": "Dify",
        "configured": config.configured,
        "default_script_chars": DIFY_DEFAULT_SCRIPT_CHARS,
        "max_script_chars": min(MAX_TEXT_CHARS, DIFY_MAX_QUERY_CHARS),
        "workflow": "dify_script_then_tts",
        "providers": ["local", "doubao"],
    }


@router.post("/script")
async def create_script(payload: CreationScriptRequest) -> dict[str, Any]:
    prompt = payload.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="创作要求不能为空")
    try:
        return await generate_speech_script(
            prompt,
            max_chars=payload.max_chars,
            conversation_id=payload.conversation_id,
        )
    except DifyError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
