"""豆包语音双向流式合成接口。

浏览器通过同一条 WebSocket 连续发起多次合成；服务端复用到火山引擎的
连接，并为主要合成会话创建独立 session_id。PCM 分片边接收边转发，
合成完成后同时写入音频库。凭证可由服务端环境变量提供，也可由当前页面
临时传入，不会写入磁盘或返回前端。
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import numpy as np
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import (
    DOUBAO_ACCESS_TOKEN,
    DOUBAO_API_KEY,
    DOUBAO_APP_ID,
    DOUBAO_MAX_TEXT_CHARS,
    DOUBAO_RESOURCE_ID,
    DOUBAO_SAMPLE_RATE,
    DOUBAO_VOICE_TYPE,
    DOUBAO_VOICES,
    DOUBAO_WS_URL,
)
from app.core.text import extract_title
from app.services import storage
from app.services.doubao_tts import (
    AUDIO_ONLY_SERVER,
    DOUBAO_RESOURCE_LABELS,
    DoubaoClient,
    DoubaoConfig,
    DoubaoEvent,
    DoubaoMessage,
    DoubaoProtocolError,
    ERROR_FRAME,
    SUPPORTED_SAMPLE_RATES,
    message_error,
    validate_text,
)

router = APIRouter(tags=["doubao"])

_DEFAULT_TIMEOUT_SECONDS = 30


def _server_credentials_configured() -> bool:
    return bool(DOUBAO_API_KEY or (DOUBAO_APP_ID and DOUBAO_ACCESS_TOKEN))


def _server_auth_mode() -> str:
    if DOUBAO_API_KEY:
        return "api_key"
    if DOUBAO_APP_ID and DOUBAO_ACCESS_TOKEN:
        return "legacy"
    return "none"


@router.get("/api/doubao/config")
def get_doubao_config() -> dict[str, Any]:
    """返回可用音色和默认参数，绝不返回任何密钥。"""
    voices = dict(DOUBAO_VOICES)
    if DOUBAO_VOICE_TYPE and DOUBAO_VOICE_TYPE not in voices:
        voices[DOUBAO_VOICE_TYPE] = "服务端自定义音色"

    return {
        "provider": "豆包语音",
        "configured": _server_credentials_configured(),
        "auth_mode": _server_auth_mode(),
        "resource_id": DOUBAO_RESOURCE_ID,
        "resources": {DOUBAO_RESOURCE_ID: DOUBAO_RESOURCE_LABELS.get(
            DOUBAO_RESOURCE_ID, "豆包语音 2.0"
        )},
        "voice_type": DOUBAO_VOICE_TYPE,
        "voices": voices,
        "sample_rate": DOUBAO_SAMPLE_RATE,
        "sample_rates": sorted(SUPPORTED_SAMPLE_RATES),
        "speech_rate": 0,
        "max_text_chars": DOUBAO_MAX_TEXT_CHARS,
        "context_max_chars": 500,
    }


async def _send_json(
    ws: WebSocket,
    send_lock: asyncio.Lock,
    payload: dict[str, Any],
) -> None:
    async with send_lock:
        await ws.send_json(payload)


async def _send_audio(
    ws: WebSocket,
    send_lock: asyncio.Lock,
    payload: bytes,
    meta: dict[str, Any],
) -> None:
    # 元数据与二进制帧必须连续发送，避免前端音频队列错位。
    async with send_lock:
        await ws.send_json(meta)
        await ws.send_bytes(payload)


def _credentials_from_session(data: dict[str, Any]) -> bool:
    return any(
        str(data.get(key) or "").strip()
        for key in ("api_key", "app_id", "access_token")
    )


def _connection_identity(config: DoubaoConfig) -> tuple[str, str, str, str, str]:
    """连接级参数变化时必须重新握手；音色、语速等按会话发送。"""
    return (
        config.endpoint,
        config.resource_id,
        config.api_key,
        config.app_id,
        config.access_token,
    )


async def _open_doubao_client(
    data: dict[str, Any],
    existing_client: DoubaoClient | None = None,
) -> tuple[DoubaoClient, DoubaoConfig, float, bool]:
    config = DoubaoConfig.from_payload(
        data,
        fallback_api_key=DOUBAO_API_KEY,
        fallback_app_id=DOUBAO_APP_ID,
        fallback_access_token=DOUBAO_ACCESS_TOKEN,
        fallback_resource_id=DOUBAO_RESOURCE_ID,
        fallback_voice_type=DOUBAO_VOICE_TYPE,
        fallback_sample_rate=DOUBAO_SAMPLE_RATE,
        endpoint=DOUBAO_WS_URL,
    )
    reused = bool(
        existing_client
        and existing_client.is_connected
        and _connection_identity(existing_client.config) == _connection_identity(config)
    )
    client = existing_client if reused else DoubaoClient(config)
    started_at = time.perf_counter()

    try:
        if not reused:
            if existing_client is not None:
                await existing_client.close()
            await asyncio.wait_for(client.connect(), timeout=20)
            await client.send_start_connection()
            await asyncio.wait_for(
                client.wait_for_connection(), timeout=_DEFAULT_TIMEOUT_SECONDS
            )

        # 新语音始终使用新会话；连接只在连接级参数变化时重建。
        client.config = config
        await client.send_start_session()
        await asyncio.wait_for(
            client.wait_for_session(), timeout=_DEFAULT_TIMEOUT_SECONDS
        )
    except Exception:
        await client.close()
        raise

    elapsed_ms = round((time.perf_counter() - started_at) * 1000)
    return client, config, elapsed_ms, reused


def _usage_from_payload(payload: dict[str, Any]) -> dict[str, Any]:
    usage = payload.get("usage")
    if isinstance(usage, dict):
        return usage
    return {}


async def _persist_doubao_audio(
    audio_parts: list[bytes],
    sample_rate: int,
    text: str,
    config: DoubaoConfig,
) -> dict[str, Any] | None:
    """把本次 PCM 合成结果转换为 WAV，并登记到音频库。"""
    if not audio_parts:
        return None
    pcm = b"".join(audio_parts)
    if not pcm:
        return None

    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32, copy=False)
    samples /= 32768.0
    try:
        filename, duration = await asyncio.to_thread(
            storage.save_wav,
            samples,
            sample_rate,
        )
        record = await asyncio.to_thread(
            storage.add_record,
            filename,
            duration,
            {
                "text": text,
                "mode": "doubao",
                "speaker": config.voice_type,
                "language": "Auto",
                "model": config.resource_id,
                "instruct": config.context_text,
            },
        )
    except Exception as exc:  # noqa: BLE001
        raise DoubaoProtocolError("音频已生成，但写入音频库失败") from exc

    record["audio_url"] = f"/api/audio/{record['id']}/file"
    return record


async def _relay_event(
    ws: WebSocket,
    send_lock: asyncio.Lock,
    message: DoubaoMessage,
    payload: dict[str, Any],
) -> None:
    if message.event == DoubaoEvent.TTS_SENTENCE_START:
        await _send_json(
            ws,
            send_lock,
            {
                "type": "sentence_start",
                "text": str(payload.get("text") or ""),
                "session_id": message.session_id,
            },
        )
        return
    if message.event == DoubaoEvent.TTS_SENTENCE_END:
        await _send_json(
            ws,
            send_lock,
            {
                "type": "sentence_end",
                "text": str(payload.get("text") or ""),
                "session_id": message.session_id,
            },
        )
        return
    if message.event == DoubaoEvent.TTS_ENDED:
        await _send_json(
            ws,
            send_lock,
            {"type": "tts_ended", "event": message.event_name},
        )


async def _synthesize_doubao(
    ws: WebSocket,
    send_lock: asyncio.Lock,
    client: DoubaoClient,
    config: DoubaoConfig,
    text: str,
) -> None:
    sample_rate = config.sample_rate
    started_at = time.perf_counter()
    first_audio_ms: int | None = None
    audio_chunks = 0
    audio_bytes = 0
    audio_parts: list[bytes] = []
    usage: dict[str, Any] = {}
    cancelled = False
    finished = False

    async def send_text() -> None:
        await client.send_text_chunks(text)
        if not client.cancel_requested:
            await client.finish_session()

    sender_task: asyncio.Task[None] | None = asyncio.create_task(send_text())
    receive_task: asyncio.Task[DoubaoMessage] | None = asyncio.create_task(
        client.receive()
    )

    try:
        while not finished:
            waiting = {task for task in (sender_task, receive_task) if task is not None}
            if not waiting:
                raise DoubaoProtocolError("豆包会话已结束，但没有收到完成事件")

            done, _ = await asyncio.wait(
                waiting,
                timeout=_DEFAULT_TIMEOUT_SECONDS,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not done:
                raise DoubaoProtocolError("等待豆包返回音频超时")

            if sender_task is not None and sender_task in done:
                sender_error = sender_task.exception()
                if sender_error is not None:
                    raise sender_error
                sender_task = None

            if receive_task is None or receive_task not in done:
                continue

            message = receive_task.result()
            receive_task = None
            payload = message.json_payload()

            if message.msg_type == ERROR_FRAME:
                raise DoubaoProtocolError(message_error(message))
            if message.event in (
                DoubaoEvent.CONNECTION_FAILED,
                DoubaoEvent.SESSION_FAILED,
            ):
                raise DoubaoProtocolError(message_error(message))

            if message.event == DoubaoEvent.TTS_RESPONSE and message.msg_type in (
                AUDIO_ONLY_SERVER,
                0b1001,
            ):
                audio = message.payload
                if audio:
                    now = time.perf_counter()
                    if first_audio_ms is None:
                        first_audio_ms = round((now - started_at) * 1000)
                    duration = len(audio) / (sample_rate * 2)
                    audio_chunks += 1
                    audio_bytes += len(audio)
                    audio_parts.append(audio)
                    await _send_audio(
                        ws,
                        send_lock,
                        audio,
                        {
                            "type": "audio_chunk",
                            "seq": audio_chunks,
                            "bytes": len(audio),
                            "duration": round(duration, 4),
                            "sample_rate": sample_rate,
                            "format": "pcm_s16le",
                            "channels": 1,
                        },
                    )
                receive_task = asyncio.create_task(client.receive())
                continue

            if message.event == DoubaoEvent.SESSION_FINISHED:
                usage = _usage_from_payload(payload)
                finished = True
                break
            if message.event == DoubaoEvent.SESSION_CANCELED:
                cancelled = True
                finished = True
                break
            if message.event == DoubaoEvent.CONNECTION_FINISHED:
                cancelled = True
                finished = True
                break

            await _relay_event(ws, send_lock, message, payload)
            receive_task = asyncio.create_task(client.receive())
    finally:
        for task in (sender_task, receive_task):
            if task is not None and not task.done():
                task.cancel()
        pending = [task for task in (sender_task, receive_task) if task is not None]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        client.session_started = False

    duration = round(audio_bytes / (sample_rate * 2), 3)
    record = await _persist_doubao_audio(audio_parts, sample_rate, text, config)
    common = {
        "title": extract_title(text),
        "text": text,
        "format": "pcm_s16le",
        "channels": 1,
        "sample_rate": sample_rate,
        "chunks": audio_chunks,
        "bytes": audio_bytes,
        "duration": duration,
        "usage": usage,
        "log_id": client.log_id,
        "latency_ms": {
            "first_audio": first_audio_ms,
            "total": round((time.perf_counter() - started_at) * 1000),
        },
        "record": record,
    }
    if cancelled:
        await _send_json(ws, send_lock, {"type": "cancelled", **common})
    elif audio_chunks:
        await _send_json(ws, send_lock, {"type": "done", **common})
    else:
        raise DoubaoProtocolError("豆包会话已结束，但没有返回音频")


async def _run_synthesis(
    ws: WebSocket,
    send_lock: asyncio.Lock,
    client: DoubaoClient,
    config: DoubaoConfig,
    text: str,
) -> None:
    try:
        await _synthesize_doubao(ws, send_lock, client, config, text)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        # 超时或协议错误后无法可靠地继续使用当前上游会话，
        # 主动断开；下一次生成会自动建立新连接。
        try:
            await client.close()
        except Exception:
            pass
        try:
            await _send_json(
                ws,
                send_lock,
                {
                    "type": "error",
                    "message": str(exc) or "豆包语音合成失败",
                },
            )
        except Exception:
            pass


@router.websocket("/ws/doubao/stream")
async def stream_doubao(ws: WebSocket) -> None:
    await ws.accept()
    send_lock = asyncio.Lock()
    client: DoubaoClient | None = None
    config: DoubaoConfig | None = None
    generation_task: asyncio.Task[None] | None = None
    text_sent = False

    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("text") is None:
                await _send_json(
                    ws, send_lock, {"type": "error", "message": "仅支持 JSON 文本消息"}
                )
                continue

            try:
                data = json.loads(message["text"])
            except json.JSONDecodeError:
                await _send_json(
                    ws, send_lock, {"type": "error", "message": "JSON 消息格式错误"}
                )
                continue
            if not isinstance(data, dict):
                await _send_json(
                    ws, send_lock, {"type": "error", "message": "消息必须是 JSON 对象"}
                )
                continue

            message_type = data.get("type")
            if message_type == "start":
                if generation_task is not None and not generation_task.done():
                    await _send_json(
                        ws,
                        send_lock,
                        {"type": "error", "message": "当前语音仍在生成，请稍候"},
                    )
                    continue
                generation_task = None
                text_sent = False

                await _send_json(
                    ws,
                    send_lock,
                    {"type": "connecting", "message": "正在准备豆包语音…"},
                )
                client, config, connect_ms, reused = await _open_doubao_client(
                    data, client
                )
                await _send_json(
                    ws,
                    send_lock,
                    {
                        "type": "ready",
                        "provider": "豆包语音",
                        "resource_id": config.resource_id,
                        "voice_type": config.voice_type,
                        "auth_mode": config.auth_mode,
                        "credential_source": (
                            "session" if _credentials_from_session(data) else "server"
                        ),
                        "format": "pcm_s16le",
                        "channels": 1,
                        "sample_rate": config.sample_rate,
                        "connect_ms": connect_ms,
                        "connection_reused": reused,
                        "connect_id": client.connect_id,
                        "log_id": client.log_id,
                    },
                )
                continue

            if message_type == "ping":
                await _send_json(ws, send_lock, {"type": "pong"})
                continue

            if client is None or config is None:
                await _send_json(
                    ws, send_lock, {"type": "error", "message": "请先开始生成"}
                )
                continue

            if message_type == "text":
                if generation_task is not None and not generation_task.done():
                    await _send_json(
                        ws,
                        send_lock,
                        {"type": "error", "message": "当前语音仍在生成，请稍候"},
                    )
                    continue
                if text_sent:
                    await _send_json(
                        ws,
                        send_lock,
                        {
                            "type": "error",
                            "message": "本次会话已收到文本，请重新开始生成",
                        },
                    )
                    continue
                text = validate_text(str(data.get("text") or ""))
                text_sent = True
                await _send_json(
                    ws,
                    send_lock,
                    {
                        "type": "processing",
                        "chars": len(text),
                        "message": "豆包正在生成首段音频…",
                    },
                )
                generation_task = asyncio.create_task(
                    _run_synthesis(ws, send_lock, client, config, text)
                )
                continue

            if message_type == "stop":
                if generation_task is not None and not generation_task.done():
                    await _send_json(ws, send_lock, {"type": "cancelling"})
                    await client.cancel_session()
                    await generation_task
                    generation_task = None
                continue

            await _send_json(
                ws,
                send_lock,
                {"type": "error", "message": f"未知消息类型: {message_type}"},
            )
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # noqa: BLE001
        try:
            await _send_json(
                ws,
                send_lock,
                {"type": "error", "message": str(exc) or "豆包流式连接失败"},
            )
        except Exception:
            pass
    finally:
        if client is not None:
            if generation_task is not None and not generation_task.done():
                try:
                    await client.cancel_session()
                except Exception:
                    pass
                try:
                    await asyncio.wait_for(
                        asyncio.shield(generation_task), timeout=8
                    )
                except Exception:
                    generation_task.cancel()
            await client.close()
        try:
            await ws.close()
        except Exception:
            pass
