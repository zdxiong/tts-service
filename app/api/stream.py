"""VoxCPM2 WebSocket 流式语音接口。

协议采用 JSON 控制消息 + 单声道 PCM s16le 二进制帧：
- ready: 服务端告知采样率和音频格式
- processing: 当前文本开始推理
- audio_chunk: 下一条二进制帧的元数据
- binary: PCM s16le 音频
- batch_done: 当前文本生成结束
- done: 会话结束并返回音频库记录
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import re
import secrets
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import MAX_CONTEXT_CHARS, MAX_UPLOAD_BYTES, STREAM_SAMPLE_RATE
from app.services import storage
from app.services.tts import tts_service

router = APIRouter(tags=["stream"])

_MIME_SUFFIXES = {
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/flac": ".flac",
    "audio/ogg": ".ogg",
    "audio/webm": ".webm",
    "video/webm": ".webm",
}

# 短句没有足够文本上下文，继续让模型独立起声最容易造成音高和语气跳变。
# 只对中性短句沿用上一段音频，避免长句也携带大段 prompt 而拖慢首包。
_SHORT_STABILITY_CHARS = 24
_CONTINUATION_PROMPT_MAX_CHARS = 48
_EMPHATIC_PUNCTUATION = re.compile(r"[!?！？]")


def _is_neutral_utterance(text: str) -> bool:
    """感叹句和疑问句作为语气边界，不继承上一句的声学状态。"""
    return not bool(_EMPHATIC_PUNCTUATION.search(text))


class StreamProtocolError(ValueError):
    pass


@dataclass
class StreamSession:
    mode: str
    language: str
    speaker: str
    instruct: str
    context: str = ""
    style: str = ""
    ref_path: Path | None = None
    ref_text: str = ""
    owns_ref_path: bool = False
    reference_source: str = ""
    chunks: list[np.ndarray] = field(default_factory=list)
    text_parts: list[str] = field(default_factory=list)
    sample_rate: int | None = None
    audio_seq: int = 0
    seed: int = 0
    stabilize_short_sentences: bool = True
    continuation_path: Path | None = None
    continuation_text: str = ""

    def cleanup(self) -> None:
        # 只有上传和续写时创建的临时文件由会话负责删除；音频库文件不能删除。
        if self.ref_path and self.owns_ref_path:
            self.ref_path.unlink(missing_ok=True)
        if self.continuation_path:
            self.continuation_path.unlink(missing_ok=True)

    def full_text(self) -> str:
        return "\n".join(part for part in self.text_parts if part.strip())

    def continuation_prompt(self, text: str) -> tuple[str | None, str | None]:
        """只让中性短句沿用上一段音频，感叹句和疑问句必须重新起句。"""
        if (
            not self.stabilize_short_sentences
            or len(text) > _SHORT_STABILITY_CHARS
            or not self.continuation_path
            or not self.continuation_text
            or len(self.continuation_text) > _CONTINUATION_PROMPT_MAX_CHARS
            or not _is_neutral_utterance(text)
            or not _is_neutral_utterance(self.continuation_text)
        ):
            return None, None
        return str(self.continuation_path), self.continuation_text

    def remember_utterance(
        self,
        chunks: list[np.ndarray],
        sample_rate: int,
        text: str,
    ) -> None:
        """保存本句完整音频，供下一条短句做声学续写。"""
        if not chunks or not text.strip():
            return
        wav = np.concatenate(chunks).astype(np.float32, copy=False)
        temp_file = tempfile.NamedTemporaryFile(
            delete=False,
            suffix=".wav",
            prefix="voxcpm2-continuation-",
        )
        try:
            temp_file.write(tts_service.wav_bytes(wav, sample_rate))
        finally:
            temp_file.close()

        new_path = Path(temp_file.name)
        old_path = self.continuation_path
        self.continuation_path = new_path
        self.continuation_text = text.strip()
        if old_path and old_path != new_path:
            old_path.unlink(missing_ok=True)


def _decode_audio_data_url(value: Any) -> tuple[bytes, str]:
    if not isinstance(value, str) or not value.strip():
        raise StreamProtocolError("克隆模式需要 ref_audio_id 或 ref_audio_b64")

    header, separator, encoded = value.partition(",")
    if not separator:
        header, encoded = "", value
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise StreamProtocolError("参考音频 Base64 格式错误") from exc
    if not raw:
        raise StreamProtocolError("参考音频为空")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise StreamProtocolError("参考音频过大")

    mime = header.removeprefix("data:").split(";", 1)[0].lower()
    return raw, _MIME_SUFFIXES.get(mime, ".wav")


async def _create_session(data: dict[str, Any]) -> StreamSession:
    mode = str(data.get("mode", "custom"))
    try:
        tts_service.validate_mode(mode)
    except ValueError as exc:
        raise StreamProtocolError(str(exc)) from exc

    try:
        context = tts_service.clean_context(str(data.get("context") or ""))
        style = tts_service.clean_style(str(data.get("style") or ""))
    except ValueError as exc:
        raise StreamProtocolError(str(exc)) from exc

    raw_seed = data.get("seed")
    if raw_seed is None:
        seed = secrets.randbits(31)
    elif isinstance(raw_seed, bool):
        raise StreamProtocolError("seed 必须是整数")
    else:
        try:
            seed = int(raw_seed)
        except (TypeError, ValueError) as exc:
            raise StreamProtocolError("seed 必须是整数") from exc
        if seed < 0:
            raise StreamProtocolError("seed 不能为负数")
    stabilize_short_sentences = data.get("stabilize_short_sentences", True)
    if not isinstance(stabilize_short_sentences, bool):
        raise StreamProtocolError("stabilize_short_sentences 必须是布尔值")

    session = StreamSession(
        mode=mode,
        language=str(data.get("language", "Auto")),
        speaker=str(data.get("speaker", "natural_female")),
        instruct=str(data.get("instruct") or ""),
        context=context,
        style=style,
        ref_text=str(data.get("ref_text") or ""),
        seed=seed,
        stabilize_short_sentences=stabilize_short_sentences,
    )

    if mode == "clone":
        ref_audio_id = str(data.get("ref_audio_id") or "").strip()
        if ref_audio_id:
            library_path = storage.wav_path(ref_audio_id)
            if library_path is None:
                raise StreamProtocolError("音频库素材不存在")
            session.ref_path = library_path
            session.reference_source = "library"
        else:
            raw, suffix = _decode_audio_data_url(data.get("ref_audio_b64"))
            temp_file = tempfile.NamedTemporaryFile(
                delete=False,
                suffix=suffix,
                prefix="voxcpm2-ref-",
            )
            try:
                temp_file.write(raw)
            finally:
                temp_file.close()
            session.ref_path = Path(temp_file.name)
            session.owns_ref_path = True
            session.reference_source = "upload"

    return session


def _merge_recent_context(context: str, previous_texts: list[str]) -> str:
    """把最近播报压缩成短摘要；不把完整历史塞进每次推理。"""
    clean_context = (context or "").strip()
    previous = "；".join(
        part.strip() for part in previous_texts[-2:] if part and part.strip()
    )
    if not previous:
        return clean_context

    prefix = "最近已播报："
    available = MAX_CONTEXT_CHARS - len(clean_context) - len(prefix) - 1
    if available < 24:
        return clean_context
    previous = previous[-available:]
    return f"{clean_context}；{prefix}{previous}" if clean_context else f"{prefix}{previous}"


async def _send_json(ws: WebSocket, lock: asyncio.Lock, payload: dict[str, Any]) -> None:
    async with lock:
        await ws.send_json(payload)


async def _send_audio_chunk(
    ws: WebSocket,
    lock: asyncio.Lock,
    session: StreamSession,
    text_id: str,
    wav: np.ndarray,
    sample_rate: int,
) -> None:
    session.audio_seq += 1
    seq = session.audio_seq
    session.sample_rate = sample_rate
    pcm = tts_service.pcm_bytes(wav)
    duration = round(len(wav) / sample_rate, 4)

    async with lock:
        await ws.send_json(
            {
                "type": "audio_chunk",
                "seq": seq,
                "text_id": text_id,
                "sample_rate": sample_rate,
                "format": "pcm_s16le",
                "channels": 1,
                "duration": duration,
                "bytes": len(pcm),
            }
        )
        await ws.send_bytes(pcm)


async def _synthesize_text(
    ws: WebSocket,
    send_lock: asyncio.Lock,
    session: StreamSession,
    text: str,
    cancel_event: threading.Event,
) -> None:
    text = text.strip()
    if not text:
        raise StreamProtocolError("合成文本不能为空")

    # 只把最近两段已播报内容作为连续性摘要，避免完整历史反复进入提示词。
    effective_context = _merge_recent_context(session.context, session.text_parts[-2:])
    text_id = uuid.uuid4().hex[:12]
    prompt_path, prompt_text = session.continuation_prompt(text)
    continued = bool(prompt_path)
    await _send_json(
        ws,
        send_lock,
        {
            "type": "processing",
            "text_id": text_id,
            "text": text,
            "continued": continued,
        },
    )

    loop = asyncio.get_running_loop()
    output: asyncio.Queue[tuple[str, Any, int | None]] = asyncio.Queue(maxsize=2)

    def put_from_thread(item: tuple[str, Any, int | None]) -> None:
        future = asyncio.run_coroutine_threadsafe(output.put(item), loop)
        future.result()

    def worker() -> None:
        try:
            for wav, sample_rate in tts_service.stream_synthesize(
                mode=session.mode,
                text=text,
                language=session.language,
                speaker=session.speaker,
                instruct=session.instruct,
                ref_path=str(session.ref_path) if session.ref_path else None,
                ref_text=session.ref_text,
                context=effective_context,
                style=session.style,
                prompt_path=prompt_path,
                prompt_text=prompt_text,
                seed=session.seed,
                cancel_event=cancel_event,
            ):
                put_from_thread(("chunk", wav, sample_rate))
            put_from_thread(("done", None, None))
        except Exception as exc:  # noqa: BLE001 - 跨线程传回原始异常
            try:
                put_from_thread(("error", exc, None))
            except Exception:
                pass

    worker_task = asyncio.create_task(asyncio.to_thread(worker))
    chunk_count = 0
    utterance_chunks: list[np.ndarray] = []
    try:
        while True:
            kind, payload, sample_rate = await output.get()
            if kind == "error":
                raise payload
            if kind == "done":
                break
            if cancel_event.is_set():
                continue

            wav = np.asarray(payload, dtype=np.float32).reshape(-1)
            if not wav.size or sample_rate is None:
                continue
            session.chunks.append(wav)
            utterance_chunks.append(wav)
            chunk_count += 1
            await _send_audio_chunk(ws, send_lock, session, text_id, wav, sample_rate)

            if chunk_count == 1 or chunk_count % 4 == 0:
                await _send_json(
                    ws,
                    send_lock,
                    {
                        "type": "progress",
                        "text_id": text_id,
                        "chunks": chunk_count,
                        "audio_seconds": round(
                            sum(len(chunk) for chunk in utterance_chunks)
                            / (session.sample_rate or sample_rate),
                            3,
                        ),
                    },
                )
    finally:
        await worker_task

    if cancel_event.is_set():
        await _send_json(ws, send_lock, {"type": "cancelled", "text_id": text_id})
        return

    session.text_parts.append(text)
    session.remember_utterance(
        utterance_chunks,
        session.sample_rate or STREAM_SAMPLE_RATE,
        text,
    )

    await _send_json(
        ws,
        send_lock,
        {
            "type": "batch_done",
            "text_id": text_id,
            "count": chunk_count,
            "sample_rate": session.sample_rate or STREAM_SAMPLE_RATE,
            "continued": continued,
        },
    )


async def _finish_session(
    ws: WebSocket,
    send_lock: asyncio.Lock,
    session: StreamSession,
    data: dict[str, Any],
) -> None:
    record = None
    if data.get("save") and session.chunks:
        sample_rate = session.sample_rate or STREAM_SAMPLE_RATE
        full_wav = np.concatenate(session.chunks)
        filename, duration = await asyncio.to_thread(
            storage.save_wav, full_wav, sample_rate
        )
        record = await asyncio.to_thread(
            storage.add_record,
            filename,
            duration,
            {
                "name": data.get("name"),
                "mode": session.mode,
                "text": str(data.get("full_text") or session.full_text()),
                "speaker": session.speaker if session.mode == "custom" else "",
                "language": session.language,
                "instruct": session.instruct,
                "model": "VoxCPM2",
            },
        )
    await _send_json(ws, send_lock, {"type": "done", "record": record})


@router.websocket("/ws/tts/stream")
async def stream_tts(ws: WebSocket) -> None:
    await ws.accept()
    session: StreamSession | None = None
    generation_task: asyncio.Task[None] | None = None
    cancel_event = threading.Event()
    send_lock = asyncio.Lock()

    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("text") is None:
                await _send_json(ws, send_lock, {"type": "error", "message": "仅支持 JSON 文本消息"})
                continue

            try:
                data = json.loads(message["text"])
            except json.JSONDecodeError:
                await _send_json(ws, send_lock, {"type": "error", "message": "JSON 消息格式错误"})
                continue
            if not isinstance(data, dict):
                await _send_json(ws, send_lock, {"type": "error", "message": "消息必须是 JSON 对象"})
                continue

            message_type = data.get("type")
            if message_type == "start":
                if session is not None:
                    await _send_json(ws, send_lock, {"type": "error", "message": "会话已经开始"})
                    break
                session = await _create_session(data)
                await _send_json(
                    ws,
                    send_lock,
                    {
                        "type": "ready",
                        "mode": session.mode,
                        "model": "VoxCPM2",
                        "streaming": True,
                        "format": "pcm_s16le",
                        "channels": 1,
                        "sample_rate": STREAM_SAMPLE_RATE,
                        "voice_lock": (
                            "reference" if session.mode == "clone" else "anchor"
                        ),
                        "reference_source": session.reference_source or None,
                        "context_chars": len(session.context),
                        "style_applied": bool(session.style),
                        "seed": session.seed,
                        "short_sentence_stability": session.stabilize_short_sentences,
                    },
                )
            elif session is None:
                await _send_json(ws, send_lock, {"type": "error", "message": "请先发送 start"})
            elif message_type == "text":
                if generation_task is not None and not generation_task.done():
                    await _send_json(
                        ws,
                        send_lock,
                        {
                            "type": "error",
                            "code": "BUSY",
                            "retryable": True,
                            "message": "上一段仍在生成，请稍后再发送",
                        },
                    )
                    continue
                try:
                    if "context" in data:
                        session.context = tts_service.clean_context(
                            str(data.get("context") or "")
                        )
                    if "style" in data:
                        session.style = tts_service.clean_style(
                            str(data.get("style") or "")
                        )
                except ValueError as exc:
                    await _send_json(
                        ws,
                        send_lock,
                        {
                            "type": "error",
                            "code": "INVALID_CONTEXT",
                            "retryable": True,
                            "message": str(exc),
                        },
                    )
                    continue
                text = str(data.get("text") or "").strip()
                cancel_event.clear()
                generation_task = asyncio.create_task(
                    _synthesize_text(ws, send_lock, session, text, cancel_event)
                )
            elif message_type == "stop":
                cancel_event.set()
                if generation_task is not None and not generation_task.done():
                    await _send_json(ws, send_lock, {"type": "cancelling"})
                    try:
                        await generation_task
                    except Exception as exc:  # noqa: BLE001
                        await _send_json(ws, send_lock, {"type": "error", "message": str(exc)})
                await _finish_session(ws, send_lock, session, data)
                break
            else:
                await _send_json(
                    ws,
                    send_lock,
                    {"type": "error", "message": f"未知消息类型: {message_type}"},
                )
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        cancel_event.set()
        try:
            await _send_json(ws, send_lock, {"type": "error", "message": str(exc)})
        except Exception:
            pass
    finally:
        cancel_event.set()
        if generation_task is not None and not generation_task.done():
            try:
                await asyncio.wait_for(asyncio.shield(generation_task), timeout=10)
            except Exception:
                pass
        if session is not None:
            session.cleanup()
        try:
            await ws.close()
        except Exception:
            pass
