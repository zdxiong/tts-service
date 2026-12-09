"""豆包语音 V3 WebSocket 双向流式协议客户端。

协议帧为二进制：4 字节头 + 可选 event/session 字段 + 长度前缀 payload。
本模块只依赖 websockets，并把服务端事件解码成应用内对象，便于
FastAPI 层转发给浏览器。
"""
from __future__ import annotations

import asyncio
import gzip
import json
import re
import struct
import uuid
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

import websockets
from websockets.exceptions import InvalidStatus

from app.config import DOUBAO_MAX_TEXT_CHARS


WS_BIDIRECTION = "wss://openspeech.bytedance.com/api/v3/tts/bidirection"
FULL_CLIENT = 0b0001
AUDIO_ONLY_CLIENT = 0b0010
FULL_SERVER = 0b1001
AUDIO_ONLY_SERVER = 0b1011
ERROR_FRAME = 0b1111
FLAG_WITH_EVENT = 0b0100
CONNECTION_EVENTS = {1, 2, 50, 51, 52}
SUPPORTED_SAMPLE_RATES = {8000, 16000, 22050, 24000, 32000, 44100, 48000}
DOUBAO_RESOURCE_LABELS = {
    "seed-tts-2.0": "豆包语音 2.0",
    "seed-tts-1.0": "豆包语音 1.0",
    "seed-tts-1.0-concurr": "豆包语音 1.0 并发版",
}
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class DoubaoProtocolError(ValueError):
    """豆包协议或参数错误。"""


class DoubaoEvent(IntEnum):
    START_CONNECTION = 1
    FINISH_CONNECTION = 2
    CONNECTION_STARTED = 50
    CONNECTION_FAILED = 51
    CONNECTION_FINISHED = 52
    START_SESSION = 100
    CANCEL_SESSION = 101
    FINISH_SESSION = 102
    SESSION_STARTED = 150
    SESSION_CANCELED = 151
    SESSION_FINISHED = 152
    SESSION_FAILED = 153
    TASK_REQUEST = 200
    TTS_SENTENCE_START = 350
    TTS_SENTENCE_END = 351
    TTS_RESPONSE = 352
    TTS_ENDED = 359


EVENT_NAMES = {
    1: "开始连接",
    2: "结束连接",
    50: "连接已建立",
    51: "连接失败",
    52: "连接已关闭",
    100: "开始会话",
    101: "取消会话",
    102: "结束会话",
    150: "会话已建立",
    151: "会话已取消",
    152: "会话已结束",
    153: "会话失败",
    200: "发送文本",
    350: "句子开始",
    351: "句子结束",
    352: "音频片段",
    359: "合成结束",
}


@dataclass(slots=True)
class DoubaoMessage:
    msg_type: int
    flags: int
    event: int = 0
    session_id: str = ""
    connect_id: str = ""
    sequence: int = 0
    error_code: int = 0
    payload: bytes = b""
    serialization: int = 1
    compression: int = 0

    @property
    def event_name(self) -> str:
        return EVENT_NAMES.get(self.event, f"事件 {self.event}")

    def json_payload(self) -> dict[str, Any]:
        return decode_json_payload(self.payload)


@dataclass(slots=True)
class DoubaoConfig:
    voice_type: str
    resource_id: str = "seed-tts-2.0"
    sample_rate: int = 24000
    speech_rate: int = 0
    context_text: str = ""
    api_key: str = ""
    app_id: str = ""
    access_token: str = ""
    endpoint: str = WS_BIDIRECTION
    user_id: str = ""

    @classmethod
    def from_payload(
        cls,
        payload: dict[str, Any],
        *,
        fallback_api_key: str = "",
        fallback_app_id: str = "",
        fallback_access_token: str = "",
        fallback_resource_id: str = "seed-tts-2.0",
        fallback_voice_type: str = "",
        fallback_sample_rate: int = 24000,
        endpoint: str = WS_BIDIRECTION,
    ) -> "DoubaoConfig":
        # 当前会话只要显式传了任一凭证字段，就视为用户要覆盖服务端配置。
        # 避免用户填写旧版凭证时，仍被服务端 API Key 静默抢先使用。
        provided_credentials = any(
            key in payload and str(payload.get(key) or "").strip()
            for key in ("api_key", "app_id", "access_token")
        )
        if provided_credentials:
            api_key = str(payload.get("api_key") or "").strip()
            app_id = str(payload.get("app_id") or "").strip()
            access_token = str(payload.get("access_token") or "").strip()
        else:
            api_key = fallback_api_key.strip()
            app_id = fallback_app_id.strip()
            access_token = fallback_access_token.strip()
        if not api_key and not (app_id and access_token):
            if provided_credentials:
                raise DoubaoProtocolError(
                    "请填写完整的 API Key，或同时填写旧版 App ID 和 Access Token"
                )
            raise DoubaoProtocolError(
                "服务端未配置豆包凭证，请填写 API Key，或填写旧版 App ID 和 Access Token"
            )

        voice_type = str(
            payload.get("voice_type") or fallback_voice_type
        ).strip()
        if not voice_type:
            raise DoubaoProtocolError("请填写豆包音色 ID")
        _validate_token("音色 ID", voice_type, 200)

        resource_id = str(
            payload.get("resource_id") or fallback_resource_id or "seed-tts-2.0"
        ).strip()
        _validate_token("Resource ID", resource_id, 120)

        raw_sample_rate = payload.get("sample_rate")
        if raw_sample_rate is None or raw_sample_rate == "":
            raw_sample_rate = fallback_sample_rate
        try:
            sample_rate = int(raw_sample_rate)
        except (TypeError, ValueError) as exc:
            raise DoubaoProtocolError("采样率必须是数字") from exc
        if sample_rate not in SUPPORTED_SAMPLE_RATES:
            raise DoubaoProtocolError("采样率不在豆包接口支持范围内")

        try:
            speech_rate = int(payload.get("speech_rate") or 0)
        except (TypeError, ValueError) as exc:
            raise DoubaoProtocolError("语速必须是数字") from exc
        if not -50 <= speech_rate <= 100:
            raise DoubaoProtocolError("语速取值范围为 -50 到 100")

        context_text = str(payload.get("context") or "").strip()
        if len(context_text) > 500:
            raise DoubaoProtocolError("语气说明不能超过 500 字")
        _validate_token("API Key", api_key, 4096, allow_empty=True)
        _validate_token("App ID", app_id, 200, allow_empty=True)
        _validate_token("Access Token", access_token, 4096, allow_empty=True)

        return cls(
            voice_type=voice_type,
            resource_id=resource_id,
            sample_rate=sample_rate,
            speech_rate=speech_rate,
            context_text=context_text,
            api_key=api_key,
            app_id=app_id,
            access_token=access_token,
            endpoint=endpoint,
            user_id=str(payload.get("user_id") or uuid.uuid4()).strip()[:128],
        )

    @property
    def auth_mode(self) -> str:
        return "api_key" if self.api_key else "legacy"

    def headers(self) -> dict[str, str]:
        connect_id = str(uuid.uuid4())
        headers = {
            "X-Api-Resource-Id": self.resource_id,
            "X-Api-Connect-Id": connect_id,
            "X-Control-Require-Usage-Tokens-Return": "*",
        }
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
        else:
            # 官方新版文档使用 App-Id，旧版示例使用 App-Key，同时发送以兼容两套控制台。
            headers["X-Api-App-Id"] = self.app_id
            headers["X-Api-App-Key"] = self.app_id
            headers["X-Api-Access-Key"] = self.access_token
        return headers


def _validate_token(
    label: str,
    value: str,
    max_length: int,
    *,
    allow_empty: bool = False,
) -> None:
    if not allow_empty and not value:
        raise DoubaoProtocolError(f"{label}不能为空")
    if len(value) > max_length:
        raise DoubaoProtocolError(f"{label}过长")
    if CONTROL_CHARS.search(value):
        raise DoubaoProtocolError(f"{label}包含非法控制字符")


def validate_text(text: str) -> str:
    normalized = str(text or "").strip()
    if not normalized:
        raise DoubaoProtocolError("合成文本不能为空")
    if len(normalized) > DOUBAO_MAX_TEXT_CHARS:
        raise DoubaoProtocolError(f"合成文本不能超过 {DOUBAO_MAX_TEXT_CHARS} 字")
    return normalized


def chunk_text(text: str, max_chars: int = 72) -> list[str]:
    """在不丢字符的前提下按标点优先切成文本碎片。"""
    normalized = str(text or "")
    if not normalized:
        return []
    max_chars = max(1, int(max_chars))
    units = re.findall(r".+?(?:[。！？!?；;\n]|$)", normalized, re.S)
    chunks: list[str] = []
    buffer = ""
    for unit in units:
        if not unit:
            continue
        if len(unit) > max_chars:
            if buffer:
                chunks.append(buffer)
                buffer = ""
            chunks.extend(
                unit[index : index + max_chars]
                for index in range(0, len(unit), max_chars)
            )
            continue
        if buffer and len(buffer) + len(unit) > max_chars:
            chunks.append(buffer)
            buffer = unit
        else:
            buffer += unit
    if buffer:
        chunks.append(buffer)
    return chunks


def encode_event(
    event: int | DoubaoEvent,
    *,
    session_id: str = "",
    payload: dict[str, Any] | bytes | None = None,
) -> bytes:
    event_value = int(event)
    if session_id and event_value in CONNECTION_EVENTS:
        raise DoubaoProtocolError("连接事件不能携带 session_id")
    if event_value not in CONNECTION_EVENTS and not session_id:
        raise DoubaoProtocolError("会话事件必须携带 session_id")

    if payload is None:
        body = b"{}"
    elif isinstance(payload, bytes):
        body = payload
    else:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )

    frame = bytearray(
        [
            0x11,
            (FULL_CLIENT << 4) | FLAG_WITH_EVENT,
            0x10,
            0x00,
        ]
    )
    frame.extend(struct.pack(">i", event_value))
    if event_value not in CONNECTION_EVENTS:
        session_bytes = session_id.encode("utf-8")
        frame.extend(struct.pack(">I", len(session_bytes)))
        frame.extend(session_bytes)
    frame.extend(struct.pack(">I", len(body)))
    frame.extend(body)
    return bytes(frame)


def decode_message(data: bytes) -> DoubaoMessage:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise DoubaoProtocolError("豆包返回了非二进制帧")
    raw = bytes(data)
    if len(raw) < 4:
        raise DoubaoProtocolError("豆包返回帧长度不足")

    header_size = (raw[0] & 0x0F) * 4
    if header_size < 4 or header_size > len(raw):
        raise DoubaoProtocolError("豆包返回帧头长度非法")
    msg_type = raw[1] >> 4
    flags = raw[1] & 0x0F
    serialization = raw[2] >> 4
    compression = raw[2] & 0x0F
    offset = header_size
    event = 0
    session_id = ""
    connect_id = ""
    sequence = 0
    error_code = 0

    def read_u32() -> int:
        nonlocal offset
        if offset + 4 > len(raw):
            raise DoubaoProtocolError("豆包返回帧字段不完整")
        value = struct.unpack_from(">I", raw, offset)[0]
        offset += 4
        return value

    def read_i32() -> int:
        nonlocal offset
        if offset + 4 > len(raw):
            raise DoubaoProtocolError("豆包返回帧字段不完整")
        value = struct.unpack_from(">i", raw, offset)[0]
        offset += 4
        return value

    def read_bytes() -> bytes:
        nonlocal offset
        size = read_u32()
        if offset + size > len(raw):
            raise DoubaoProtocolError("豆包返回帧 payload 不完整")
        value = raw[offset : offset + size]
        offset += size
        return value

    if flags & FLAG_WITH_EVENT:
        event = read_i32()
        if event in CONNECTION_EVENTS:
            connect_id = read_bytes().decode("utf-8", "replace")
        else:
            session_id = read_bytes().decode("utf-8", "replace")

    if msg_type == ERROR_FRAME:
        error_code = read_u32()
    elif flags in (0b0001, 0b0011):
        sequence = read_i32()

    payload = read_bytes()
    if compression == 1 and payload:
        try:
            payload = gzip.decompress(payload)
        except OSError as exc:
            raise DoubaoProtocolError("豆包返回 gzip payload 解压失败") from exc

    return DoubaoMessage(
        msg_type=msg_type,
        flags=flags,
        event=event,
        session_id=session_id,
        connect_id=connect_id,
        sequence=sequence,
        error_code=error_code,
        payload=payload,
        serialization=serialization,
        compression=compression,
    )


def decode_json_payload(payload: bytes) -> dict[str, Any]:
    if not payload:
        return {}
    try:
        value = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"raw": payload.decode("utf-8", "replace")}
    return value if isinstance(value, dict) else {"value": value}


def connection_error_message(status_code: int, detail: str = "") -> str:
    """把上游 HTTP 握手错误转换成可执行的中文提示。"""
    if status_code == 401:
        message = (
            "豆包语音鉴权失败（HTTP 401）：API Key 无效，或使用了火山方舟"
            "（ark-）密钥。请到火山引擎「语音技术 → API Key 管理」获取语音合成 API Key。"
        )
    elif status_code == 403:
        message = (
            "豆包语音鉴权失败（HTTP 403）：当前凭证没有语音合成权限，"
            "请检查服务开通状态、资源 ID 和密钥权限。"
        )
    elif status_code == 429:
        message = "豆包语音请求过于频繁或额度不足（HTTP 429），请稍后再试。"
    else:
        message = f"豆包语音连接失败（HTTP {status_code}）"

    normalized = " ".join(str(detail or "").split())
    if normalized:
        message += f" 服务端返回：{normalized[:180]}"
    return message


def message_error(message: DoubaoMessage) -> str:
    payload = message.json_payload()
    detail = (
        payload.get("message")
        or payload.get("error")
        or payload.get("raw")
        or payload.get("value")
    )
    if detail:
        return str(detail)
    if message.error_code:
        return f"豆包返回错误码 {message.error_code}"
    return message.event_name


class DoubaoClient:
    """单连接、单会话的豆包双向流式客户端。"""

    def __init__(self, config: DoubaoConfig, session_id: str | None = None):
        self.config = config
        self.session_id = session_id or str(uuid.uuid4())
        self.websocket: Any = None
        self.connect_id = ""
        self.log_id = ""
        self.session_started = False
        self.cancel_requested = False
        self._send_lock = asyncio.Lock()
        self._session_base: dict[str, Any] = {}

    @property
    def is_connected(self) -> bool:
        websocket = self.websocket
        if websocket is None:
            return False
        state = getattr(websocket, "state", None)
        if state is None:
            return True
        return getattr(state, "name", str(state)).upper() == "OPEN"

    async def connect(self) -> None:
        try:
            self.websocket = await websockets.connect(
                self.config.endpoint,
                additional_headers=self.config.headers(),
                max_size=16 * 1024 * 1024,
                open_timeout=15,
                close_timeout=5,
                ping_interval=20,
                ping_timeout=20,
            )
        except InvalidStatus as exc:
            response = exc.response
            headers = getattr(response, "headers", None)
            if headers:
                try:
                    self.log_id = str(headers.get("x-tt-logid") or "")
                except Exception:
                    self.log_id = ""
            body = getattr(response, "body", b"")
            detail = (
                bytes(body).decode("utf-8", "replace")
                if isinstance(body, (bytes, bytearray))
                else str(body or "")
            )
            raise DoubaoProtocolError(
                connection_error_message(int(response.status_code), detail)
            ) from exc
        response = getattr(self.websocket, "response", None)
        headers = getattr(response, "headers", None)
        if headers:
            try:
                self.log_id = str(headers.get("x-tt-logid") or "")
            except Exception:
                self.log_id = ""

    async def _send(self, frame: bytes) -> None:
        if self.websocket is None:
            raise DoubaoProtocolError("豆包连接尚未建立")
        async with self._send_lock:
            await self.websocket.send(frame)

    async def send_start_connection(self) -> None:
        await self._send(encode_event(DoubaoEvent.START_CONNECTION))

    async def wait_for_connection(self) -> DoubaoMessage:
        while True:
            message = await self.receive()
            if message.event == DoubaoEvent.CONNECTION_STARTED:
                self.connect_id = message.connect_id
                return message
            if message.event == DoubaoEvent.CONNECTION_FAILED:
                raise DoubaoProtocolError(message_error(message))
            if message.msg_type == ERROR_FRAME:
                raise DoubaoProtocolError(message_error(message))

    async def send_start_session(self, text: str = "") -> None:
        # 同一条 WebSocket 连接可承载多个串行会话。每次生成都创建新的
        # session_id，避免上一段音频的取消状态、上下文或会话参数串入下一段。
        self.session_id = str(uuid.uuid4())
        self.session_started = False
        self.cancel_requested = False
        self._session_base = self._build_session_base()
        payload = json.loads(json.dumps(self._session_base, ensure_ascii=False))
        payload["event"] = int(DoubaoEvent.START_SESSION)
        if text:
            payload["req_params"]["text"] = text
        await self._send(
            encode_event(
                DoubaoEvent.START_SESSION,
                session_id=self.session_id,
                payload=payload,
            )
        )

    async def wait_for_session(self) -> DoubaoMessage:
        while True:
            message = await self.receive()
            if message.event == DoubaoEvent.SESSION_STARTED:
                self.session_started = True
                return message
            if message.event == DoubaoEvent.SESSION_FAILED:
                raise DoubaoProtocolError(message_error(message))
            if message.msg_type == ERROR_FRAME:
                raise DoubaoProtocolError(message_error(message))

    async def send_text_chunks(self, text: str, *, max_chars: int = 72) -> None:
        for chunk in chunk_text(text, max_chars=max_chars):
            if self.cancel_requested:
                return
            payload = json.loads(json.dumps(self._session_base, ensure_ascii=False))
            payload["event"] = int(DoubaoEvent.TASK_REQUEST)
            payload["req_params"]["text"] = chunk
            await self._send(
                encode_event(
                    DoubaoEvent.TASK_REQUEST,
                    session_id=self.session_id,
                    payload=payload,
                )
            )
            await asyncio.sleep(0.012)

    async def finish_session(self) -> None:
        await self._send(
            encode_event(DoubaoEvent.FINISH_SESSION, session_id=self.session_id)
        )

    async def cancel_session(self) -> None:
        self.cancel_requested = True
        if self.websocket is not None and self.session_started:
            try:
                await self._send(
                    encode_event(
                        DoubaoEvent.CANCEL_SESSION,
                        session_id=self.session_id,
                    )
                )
            except Exception:
                pass

    async def finish_connection(self) -> None:
        if self.websocket is not None:
            try:
                await self._send(encode_event(DoubaoEvent.FINISH_CONNECTION))
            except Exception:
                pass

    async def receive(self) -> DoubaoMessage:
        if self.websocket is None:
            raise DoubaoProtocolError("豆包连接尚未建立")
        data = await self.websocket.recv()
        return decode_message(data)

    async def close(self) -> None:
        self.session_started = False
        self.cancel_requested = False
        if self.websocket is None:
            return
        websocket = self.websocket
        self.websocket = None
        try:
            await websocket.close()
        except Exception:
            pass

    def _build_session_base(self) -> dict[str, Any]:
        additions: dict[str, Any] = {
            "disable_markdown_filter": False,
            "disable_emoji_filter": True,
        }
        # context_texts 只支持 2.0 系列；1.0 传入会被接口拒绝。
        if self.config.context_text and self.config.resource_id.endswith("2.0"):
            additions["context_texts"] = [self.config.context_text]
            additions["section_id"] = self.session_id

        return {
            "user": {"uid": self.config.user_id or str(uuid.uuid4())},
            "namespace": "BidirectionalTTS",
            "req_params": {
                "speaker": self.config.voice_type,
                "audio_params": {
                    "format": "pcm",
                    "sample_rate": self.config.sample_rate,
                    "enable_timestamp": False,
                },
                "speech_rate": self.config.speech_rate,
                "additions": json.dumps(additions, ensure_ascii=False),
            },
        }


def is_audio_message(message: DoubaoMessage) -> bool:
    return message.msg_type == AUDIO_ONLY_SERVER and message.event == DoubaoEvent.TTS_RESPONSE
