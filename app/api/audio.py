"""音频库 REST 接口。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from app.api.schemas import DeleteAudioBatchRequest, RenameAudioRequest
from app.services import storage

router = APIRouter(prefix="/api/audio", tags=["audio"])


@router.get("")
def list_audio(
    q: str = "",
    mode: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=100),
):
    return storage.list_records(q, mode, page, page_size)


@router.post("/delete-batch")
def delete_batch(payload: DeleteAudioBatchRequest):
    return {"deleted": storage.delete_batch(payload.ids)}


@router.get("/{record_id}")
def audio_detail(record_id: str):
    record = storage.get_record(record_id)
    if not record:
        raise HTTPException(status_code=404, detail="音频不存在")
    return record


@router.get("/{record_id}/file")
def audio_file(record_id: str, download: bool = False):
    record = storage.get_record(record_id)
    path = storage.wav_path(record_id)
    if not record or not path:
        raise HTTPException(status_code=404, detail="音频不存在")
    if download:
        return FileResponse(
            path,
            media_type="audio/wav",
            filename=f"{record['name']}.wav",
        )
    return FileResponse(path, media_type="audio/wav")


@router.post("/{record_id}/rename")
def rename_audio(record_id: str, payload: RenameAudioRequest):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="名称不能为空")
    record = storage.rename(record_id, name)
    if not record:
        raise HTTPException(status_code=404, detail="音频不存在")
    return record


@router.delete("/{record_id}")
def delete_audio(record_id: str):
    if not storage.delete(record_id):
        raise HTTPException(status_code=404, detail="音频不存在")
    return {"ok": True}
