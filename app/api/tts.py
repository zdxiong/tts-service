"""非流式语音合成接口。"""
from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.config import MAX_UPLOAD_BYTES
from app.services import storage
from app.services.tts import tts_service

router = APIRouter(prefix="/api/tts", tags=["tts"])

_ALLOWED_SUFFIXES = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".webm"}


def _upload_suffix(upload: UploadFile) -> str:
    suffix = Path(upload.filename or "").suffix.lower()
    return suffix if suffix in _ALLOWED_SUFFIXES else ".wav"


async def _write_upload(upload: UploadFile, target_dir: Path) -> Path:
    content = await upload.read()
    if not content:
        raise HTTPException(status_code=400, detail="参考音频为空")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="参考音频过大")

    path = target_dir / f"reference{_upload_suffix(upload)}"
    await asyncio.to_thread(path.write_bytes, content)
    return path


@router.post("/generate")
async def generate(
    mode: str = Form(...),
    text: str = Form(...),
    language: str = Form("Auto"),
    speaker: str = Form("natural_female"),
    instruct: str | None = Form(None),
    context: str | None = Form(None),
    style: str | None = Form(None),
    name: str | None = Form(None),
    ref_text: str | None = Form(None),
    ref_audio: UploadFile | None = File(None),
    ref_audio_id: str | None = Form(None),
):
    try:
        mode = tts_service.validate_mode(mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    text = text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="合成文本不能为空")
    ref_audio_id = (ref_audio_id or "").strip()
    if mode == "clone" and ref_audio is None and not ref_audio_id:
        raise HTTPException(status_code=400, detail="克隆模式需要上传参考音频或选择音频库素材")

    try:
        with tempfile.TemporaryDirectory(prefix="voxcpm2-") as temp_dir:
            ref_path = None
            if mode == "clone":
                if ref_audio is not None:
                    ref_path = await _write_upload(ref_audio, Path(temp_dir))
                else:
                    ref_path = storage.wav_path(ref_audio_id)
                    if ref_path is None:
                        raise HTTPException(status_code=404, detail="音频库素材不存在")

            wav, sample_rate = await asyncio.to_thread(
                tts_service.synthesize,
                mode=mode,
                text=text,
                language=language,
                speaker=speaker,
                instruct=instruct,
                context=context,
                style=style,
                ref_path=str(ref_path) if ref_path else None,
                ref_text=ref_text,
            )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"语音合成失败: {exc}") from exc

    filename, duration = await asyncio.to_thread(storage.save_wav, wav, sample_rate)
    return await asyncio.to_thread(
        storage.add_record,
        filename,
        duration,
        {
            "name": name,
            "mode": mode,
            "text": text,
            "speaker": speaker if mode == "custom" else "",
            "language": language or "Auto",
            "instruct": instruct,
            "context": context,
            "style": style,
            "model": "VoxCPM2",
        },
    )
