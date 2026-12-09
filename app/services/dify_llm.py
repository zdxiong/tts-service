"""Dify 对话应用客户端：把用户输入原样提交给 Dify 并返回可朗读正文。"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import DIFY_MAX_QUERY_CHARS


@dataclass(frozen=True)
class DifyConfig:
    base_url: str
    api_key: str
    user: str
    timeout: float
    verify_ssl: bool = True

    @classmethod
    def from_env(cls) -> "DifyConfig":
        return cls(
            base_url=os.environ.get("DIFY_BASE_URL", "http://127.0.0.1/v1").strip(),
            api_key=os.environ.get("DIFY_API_KEY", "").strip(),
            user=os.environ.get("DIFY_USER", "shengjian-tts").strip() or "shengjian-tts",
            timeout=_float_env("DIFY_TIMEOUT", 60.0, minimum=1.0, maximum=300.0),
            verify_ssl=_bool_env("DIFY_VERIFY_SSL", True),
        )

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.base_url)

    def validate(self) -> None:
        if not self.api_key:
            raise DifyError(
                "服务端尚未配置 Dify API Key，请在 .env 中设置 DIFY_API_KEY 后重启服务",
                status_code=503,
                code="dify_not_configured",
            )
        if not self.base_url:
            raise DifyError(
                "服务端尚未配置 Dify 地址，请检查 DIFY_BASE_URL",
                status_code=503,
                code="dify_not_configured",
            )
        parsed = urlparse(self.base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise DifyError(
                "DIFY_BASE_URL 格式不正确，需要 http:// 或 https:// 地址",
                status_code=503,
                code="dify_invalid_config",
            )


class DifyError(RuntimeError):
    """可安全返回给前端的 Dify 错误。"""

    def __init__(self, message: str, *, status_code: int = 502, code: str = "dify_error"):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _float_env(name: str, default: float, *, minimum: float, maximum: float) -> float:
    try:
        value = float(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default
    return min(max(value, minimum), maximum)


def _bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def _chat_endpoint(base_url: str) -> str:
    normalized = base_url.strip().rstrip("/")
    if normalized.endswith("/chat-messages"):
        return normalized
    return normalized + "/chat-messages"


def _plain_speech_text(answer: str) -> str:
    """清理常见 Markdown 外观，保留正文、段落和可朗读标点。"""
    text = str(answer or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return ""

    fence = chr(96) * 3
    text = chr(10).join(
        line for line in text.splitlines() if not line.strip().startswith(fence)
    )
    text = text.replace(fence, "")
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)

    lines: list[str] = []
    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        line = re.sub(r"^\s{0,3}#{1,6}\s*", "", line)
        line = re.sub(r"^\s*>\s?", "", line)
        line = re.sub(r"^\s*[-*+]\s+", "", line)
        line = re.sub(r"^\s*\d+[.)、]\s+", "", line)
        line = re.sub(r"(?<!\w)[*_]{1,3}(?=\S)|(?<=\S)[*_]{1,3}(?!\w)", "", line)
        line = re.sub(r"\s+", " ", line).strip()
        if line and not re.fullmatch(r"[-–—*_]{3,}", line):
            lines.append(line)

    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines).strip()


def _limit_script(text: str, max_chars: int) -> tuple[str, bool]:
    if len(text) <= max_chars:
        return text, False

    window = text[:max_chars]
    minimum_boundary = max(1, int(max_chars * 0.6))
    strong_candidates = [
        window.rfind(mark)
        for mark in ("。", "！", "？", "!", "?", "；", ";", chr(10))
    ]
    boundary = max(strong_candidates)
    if boundary >= minimum_boundary:
        return window[: boundary + 1].rstrip(), True

    weak_boundary = max(window.rfind(mark) for mark in ("，", ","))
    if weak_boundary >= minimum_boundary:
        return window[:weak_boundary].rstrip(" 	，,、：:；;") + "。", True

    return window[: max_chars - 1].rstrip(" 	，,、：:；;") + "。", True


def _error_for_status(status_code: int) -> DifyError:
    if status_code in {401, 403}:
        return DifyError(
            "Dify 鉴权失败，请检查 DIFY_API_KEY 是否属于当前 Dify 应用",
            status_code=503,
            code="dify_auth_failed",
        )
    if status_code == 404:
        return DifyError(
            "未找到 Dify 对话接口，请检查 DIFY_BASE_URL 是否为应用的 /v1 地址",
            status_code=502,
            code="dify_endpoint_not_found",
        )
    if status_code == 429:
        return DifyError(
            "Dify 请求过于频繁，请稍后再试",
            status_code=429,
            code="dify_rate_limited",
        )
    if status_code >= 500:
        return DifyError(
            "Dify 服务暂时不可用，请稍后再试",
            status_code=502,
            code="dify_upstream_error",
        )
    return DifyError(
        "Dify 未能完成文案生成，请检查应用配置后重试",
        status_code=502,
        code="dify_request_failed",
    )


def _response_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise DifyError(
            "Dify 返回了无法解析的响应",
            status_code=502,
            code="dify_invalid_response",
        ) from exc
    if not isinstance(payload, dict):
        raise DifyError(
            "Dify 返回格式不正确",
            status_code=502,
            code="dify_invalid_response",
        )
    return payload


async def generate_speech_script(
    prompt: str,
    *,
    max_chars: int,
    conversation_id: str = "",
    config: DifyConfig | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """调用 Dify blocking chat-messages，并返回清理后的朗读正文。"""
    normalized_prompt = str(prompt or "").strip()
    if not normalized_prompt:
        raise DifyError("创作要求不能为空", status_code=400, code="empty_prompt")
    if len(normalized_prompt) > DIFY_MAX_QUERY_CHARS:
        raise DifyError(
            f"创作要求不能超过 {DIFY_MAX_QUERY_CHARS} 字",
            status_code=400,
            code="prompt_too_long",
        )

    try:
        max_chars = int(max_chars)
    except (TypeError, ValueError) as exc:
        raise DifyError("文案长度限制无效", status_code=400, code="invalid_max_chars") from exc
    if max_chars < 100:
        raise DifyError("文案长度至少为 100 字", status_code=400, code="invalid_max_chars")

    settings = config or DifyConfig.from_env()
    settings.validate()

    payload: dict[str, Any] = {
        "inputs": {},
        "query": normalized_prompt,
        "response_mode": "blocking",
        "user": settings.user,
    }
    conversation_id = str(conversation_id or "").strip()
    if conversation_id:
        payload["conversation_id"] = conversation_id

    started_at = time.perf_counter()
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(settings.timeout),
            verify=settings.verify_ssl,
            transport=transport,
        ) as client:
            response = await client.post(
                _chat_endpoint(settings.base_url),
                headers={
                    "Authorization": f"Bearer {settings.api_key}",
                    "Accept": "application/json",
                },
                json=payload,
            )
    except httpx.TimeoutException as exc:
        raise DifyError(
            "等待 Dify 文案生成超时，请缩短要求后重试",
            status_code=504,
            code="dify_timeout",
        ) from exc
    except httpx.RequestError as exc:
        raise DifyError(
            "无法连接 Dify 服务，请检查 DIFY_BASE_URL 和服务状态",
            status_code=503,
            code="dify_unreachable",
        ) from exc

    if response.status_code != 200:
        raise _error_for_status(response.status_code)

    data = _response_json(response)
    answer = _plain_speech_text(str(data.get("answer") or ""))
    if not answer:
        raise DifyError(
            "Dify 没有返回可朗读的正文，请检查应用提示词",
            status_code=502,
            code="dify_empty_answer",
        )

    text, truncated = _limit_script(answer, max_chars)
    elapsed_ms = round((time.perf_counter() - started_at) * 1000)
    return {
        "text": text,
        "conversation_id": str(data.get("conversation_id") or ""),
        "message_id": str(data.get("message_id") or ""),
        "elapsed_ms": elapsed_ms,
        "truncated": truncated,
        "char_count": len(text),
    }
