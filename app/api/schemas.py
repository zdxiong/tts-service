"""REST 请求模型。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class RenameAudioRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class DeleteAudioBatchRequest(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=500)
