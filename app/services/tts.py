"""VoxCPM2 推理服务：声音锚点、文本组织、流式音频与 PCM 编码。"""
from __future__ import annotations

import hashlib
import io
import os
import re
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from app.config import (
    MAX_CONTEXT_CHARS,
    MAX_INSTRUCT_CHARS,
    MAX_TEXT_CHARS,
    STREAM_SAMPLE_RATE,
    VALID_MODES,
    VOICE_ANCHOR_DIR,
    VOICE_PRESETS,
)
from app.core.model_manager import manager

# 第一次使用某个音色时，先生成一段固定参考声音。后续无论分段流式还是重新
# 建立会话，都复用这段参考音色，避免每次 voice design 随机得到不同声线。
VOICE_ANCHOR_TEXT = (
    "你好，这是一段用于固定声音的参考。请保持自然、清晰、稳定的音色和说话方式。"
)
VOICE_ANCHOR_VERSION = "v2"

NATURAL_SPEECH_STYLE = (
    "像真人在自然交流中说话，口语清楚，语速中等；"
    "情绪随内容轻微变化，句尾自然收住，不要播音腔或夸张表演"
)
_SHORT_UTTERANCE_CHARS = 18
_SHORT_CONTROL_CHARS = 20


class TTSService:
    def __init__(self) -> None:
        # VoxCPM2 的生成缓存和模型状态不是线程安全的，GPU 推理串行执行。
        self._inference_lock = threading.Lock()

    @staticmethod
    def validate_mode(mode: str) -> str:
        if mode not in VALID_MODES:
            raise ValueError(f"不支持的合成模式: {mode}")
        return mode

    @property
    def sample_rate(self) -> int:
        if manager.resident_modes:
            model = manager.get()
            return int(model.tts_model.sample_rate)
        return STREAM_SAMPLE_RATE

    @staticmethod
    def _clean_text(text: str) -> str:
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("合成文本不能为空")
        if len(clean_text) > MAX_TEXT_CHARS:
            raise ValueError(f"合成文本不能超过 {MAX_TEXT_CHARS} 个字符")
        return clean_text

    @staticmethod
    def _clean_instruction(instruct: str | None) -> str:
        instruction = (instruct or "").strip()
        if len(instruction) > MAX_INSTRUCT_CHARS:
            raise ValueError(f"声音描述不能超过 {MAX_INSTRUCT_CHARS} 个字符")
        return instruction

    @staticmethod
    def clean_context(context: str | None) -> str:
        """清理不朗读的上下文，避免括号破坏控制段结构。"""
        clean_context = re.sub(r"\s+", " ", (context or "").strip())
        if len(clean_context) > MAX_CONTEXT_CHARS:
            raise ValueError(f"上下文不能超过 {MAX_CONTEXT_CHARS} 个字符")
        return clean_context.replace("(", "（").replace(")", "）")

    @staticmethod
    def clean_style(style: str | None) -> str:
        clean_style = (style or "").strip().rstrip("。！？；，,.;!?")
        if len(clean_style) > MAX_INSTRUCT_CHARS:
            raise ValueError(f"表达风格不能超过 {MAX_INSTRUCT_CHARS} 个字符")
        return clean_style.replace("(", "（").replace(")", "）")

    def _compose_performance_control(
        self, *, text: str, context: str, style: str
    ) -> str:
        """把通用上下文和风格转成不朗读的表演控制。"""
        if not (context or style):
            return ""

        controls: list[str] = []
        if len(text) <= _SHORT_UTTERANCE_CHARS:
            # 短句的控制段必须克制，避免提示词比正文更抢戏。
            if style:
                controls.append(f"风格:{style[:_SHORT_CONTROL_CHARS]}")
            if context:
                controls.append(f"背景:{context[:_SHORT_CONTROL_CHARS]}")
            controls.append("自然表达，句尾收稳，只读当前句，不读说明")
        else:
            controls.append(NATURAL_SPEECH_STYLE)
            if style:
                controls.append(f"表达风格:{style}")
            if context:
                controls.append(f"上下文（仅用于理解，不要朗读）:{context}")
            controls.append("只朗读括号后的当前文本，不要朗读控制说明或上下文")
        return "；".join(controls)

    def compose_text(
        self,
        *,
        mode: str,
        text: str,
        speaker: str | None = None,
        instruct: str | None = None,
    ) -> str:
        """兼容旧调用：把完整描述和文本转换为 VoxCPM2 的括号前缀格式。"""
        self.validate_mode(mode)
        clean_text = self._clean_text(text)
        instruction = self._clean_instruction(instruct)

        if mode == "custom":
            preset = VOICE_PRESETS.get(speaker or "")
            if preset is None:
                raise ValueError("请选择有效的预设音色")
            description = f"{preset}；{instruction}" if instruction else preset
            return f"({description}){clean_text}"

        if mode == "design":
            if not instruction:
                raise ValueError("音色设计需要填写声音描述")
            return f"({instruction}){clean_text}"

        return f"({instruction}){clean_text}" if instruction else clean_text

    def compose_anchor_text(
        self,
        *,
        mode: str,
        text: str,
        speaker: str | None = None,
        instruct: str | None = None,
    ) -> str:
        """生成声音锚点使用的文本，只描述音色身份，不混入语气控制。"""
        self.validate_mode(mode)
        clean_text = self._clean_text(text)
        instruction = self._clean_instruction(instruct)

        if mode == "custom":
            preset = VOICE_PRESETS.get(speaker or "")
            if preset is None:
                raise ValueError("请选择有效的预设音色")
            return f"({preset}){clean_text}"

        if mode == "design":
            if not instruction:
                raise ValueError("音色设计需要填写声音描述")
            return f"({instruction}){clean_text}"

        return clean_text

    def compose_target_text(
        self,
        *,
        mode: str,
        text: str,
        speaker: str | None = None,
        instruct: str | None = None,
        context: str | None = None,
        style: str | None = None,
    ) -> str:
        """生成实际播报文本；预设模式只保留语气指令，音色交给锚点。

        context 和 style 只进入括号内的表演控制，不进入朗读正文。
        """
        self.validate_mode(mode)
        clean_text = self._clean_text(text)
        instruction = self._clean_instruction(instruct)
        clean_context = self.clean_context(context)
        clean_style = self.clean_style(style)
        performance = self._compose_performance_control(
            text=clean_text,
            context=clean_context,
            style=clean_style,
        )

        if mode == "design" and not instruction:
            raise ValueError("音色设计需要填写声音描述")
        if mode == "custom" and speaker and speaker not in VOICE_PRESETS:
            raise ValueError("请选择有效的预设音色")

        control = "；".join(part for part in (instruction, performance) if part)
        return f"({control}){clean_text}" if control else clean_text

    def compose_generation_text(
        self,
        *,
        mode: str,
        text: str,
        speaker: str | None = None,
        instruct: str | None = None,
        context: str | None = None,
        style: str | None = None,
        prompt_path: str | None = None,
        prompt_text: str | None = None,
    ) -> str:
        """续写时使用纯正文，确保 prompt 音频和文本 token 严格对齐。"""
        if prompt_path and (prompt_text or "").strip():
            self.validate_mode(mode)
            return self._clean_text(text)
        return self.compose_target_text(
            mode=mode,
            text=text,
            speaker=speaker,
            instruct=instruct,
            context=context,
            style=style,
        )

    @staticmethod
    def voice_anchor_key(
        *,
        mode: str,
        speaker: str | None,
        instruct: str | None,
    ) -> str:
        # 预设音色只由 speaker 决定；语气指令变化不应导致重新设计声线。
        # 设计模式的描述本身决定音色，因此仍需纳入缓存键。
        speaker_part = (speaker or "").strip() if mode == "custom" else ""
        instruct_part = (instruct or "").strip() if mode == "design" else ""
        payload = "\x1f".join(
            [
                VOICE_ANCHOR_VERSION,
                mode,
                speaker_part,
                instruct_part,
            ]
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]

    def _ensure_voice_anchor(
        self,
        model: Any,
        *,
        mode: str,
        speaker: str | None,
        instruct: str | None,
    ) -> str | None:
        """为预设/设计音色生成并缓存固定参考音频。克隆模式直接使用用户音频。"""
        if mode == "clone":
            return None

        anchor_dir = Path(VOICE_ANCHOR_DIR)
        anchor_dir.mkdir(parents=True, exist_ok=True)
        key = self.voice_anchor_key(mode=mode, speaker=speaker, instruct=instruct)
        anchor_path = anchor_dir / f"{key}.wav"
        if anchor_path.is_file() and anchor_path.stat().st_size > 44:
            return str(anchor_path)

        anchor_text = self.compose_anchor_text(
            mode=mode,
            text=VOICE_ANCHOR_TEXT,
            speaker=speaker,
            instruct=instruct,
        )
        temp_path = anchor_path.with_name(
            f".{anchor_path.name}.{uuid.uuid4().hex}.tmp.wav"
        )
        try:
            wav = model.generate(
                text=anchor_text,
                cfg_value=2.0,
                inference_timesteps=10,
                max_len=2048,
                normalize=False,
                denoise=False,
                retry_badcase=True,
            )
            sample_rate = int(model.tts_model.sample_rate)
            sf.write(temp_path, np.asarray(wav, dtype=np.float32), sample_rate)
            os.replace(temp_path, anchor_path)
        finally:
            temp_path.unlink(missing_ok=True)
        return str(anchor_path)

    @staticmethod
    def _clone_kwargs(ref_path: str | None, ref_text: str | None) -> dict[str, Any]:
        if not ref_path:
            raise ValueError("克隆模式需要参考音频")
        transcript = (ref_text or "").strip()
        kwargs: dict[str, Any] = {"reference_wav_path": ref_path}
        if transcript:
            # 提供参考音频和原话时，VoxCPM2 使用 continuation prompt，
            # 克隆相似度和细节通常更好。
            kwargs["prompt_wav_path"] = ref_path
            kwargs["prompt_text"] = transcript
        return kwargs

    @staticmethod
    def _anchor_kwargs(ref_path: str | None) -> dict[str, Any]:
        # 使用 reference-only 模式：只固定音色，不把锚点文本继续当成上下文，
        # 避免目标文本被锚点内容带长或产生多余停顿。
        return {"reference_wav_path": ref_path} if ref_path else {}

    @staticmethod
    @contextmanager
    def _generation_rng(seed: int | None):
        """固定单次会话的扩散噪声，降低短句每次重新起句的随机跳变。"""
        if seed is None:
            yield
            return

        import torch

        devices: list[int] = []
        if torch.cuda.is_available():
            devices = [torch.cuda.current_device()]
        with torch.random.fork_rng(devices=devices):
            normalized_seed = int(seed) & 0x7FFFFFFF
            torch.manual_seed(normalized_seed)
            if devices:
                torch.cuda.manual_seed(normalized_seed)
            yield

    @staticmethod
    def _continuation_kwargs(
        *,
        prompt_path: str | None,
        prompt_text: str | None,
    ) -> dict[str, Any]:
        if not prompt_path or not (prompt_text or "").strip():
            return {}
        return {
            "prompt_wav_path": prompt_path,
            "prompt_text": prompt_text.strip(),
        }

    def synthesize(
        self,
        *,
        mode: str,
        text: str,
        language: str = "Auto",
        speaker: str | None = None,
        instruct: str | None = None,
        ref_path: str | None = None,
        ref_text: str | None = None,
        context: str | None = None,
        style: str | None = None,
        prompt_path: str | None = None,
        prompt_text: str | None = None,
        seed: int | None = None,
        clone_prompt: Any | None = None,
    ) -> tuple[np.ndarray, int]:
        del language, clone_prompt  # VoxCPM2 自动识别语言；保留参数兼容旧接口。
        self.validate_mode(mode)
        target_text = self.compose_generation_text(
            mode=mode,
            text=text,
            speaker=speaker,
            instruct=instruct,
            context=context,
            style=style,
            prompt_path=prompt_path,
            prompt_text=prompt_text,
        )

        with self._inference_lock:
            model = manager.get(mode)
            if mode == "clone":
                extra = self._clone_kwargs(ref_path, ref_text)
            else:
                anchor = self._ensure_voice_anchor(
                    model,
                    mode=mode,
                    speaker=speaker,
                    instruct=instruct,
                )
                extra = self._anchor_kwargs(anchor)
            extra.update(
                self._continuation_kwargs(
                    prompt_path=prompt_path,
                    prompt_text=prompt_text,
                )
            )

            with self._generation_rng(seed):
                wav = model.generate(
                    text=target_text,
                    cfg_value=2.0,
                    inference_timesteps=10,
                    max_len=4096,
                    normalize=False,
                    denoise=False,
                    retry_badcase=True,
                    **extra,
                )
            sample_rate = int(model.tts_model.sample_rate)

        return np.asarray(wav, dtype=np.float32).reshape(-1), sample_rate

    def stream_synthesize(
        self,
        *,
        mode: str,
        text: str,
        language: str = "Auto",
        speaker: str | None = None,
        instruct: str | None = None,
        ref_path: str | None = None,
        ref_text: str | None = None,
        context: str | None = None,
        style: str | None = None,
        prompt_path: str | None = None,
        prompt_text: str | None = None,
        seed: int | None = None,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[tuple[np.ndarray, int]]:
        """真正增量生成；预设/设计模式统一使用固定声音锚点。"""
        del language
        self.validate_mode(mode)
        target_text = self.compose_generation_text(
            mode=mode,
            text=text,
            speaker=speaker,
            instruct=instruct,
            context=context,
            style=style,
            prompt_path=prompt_path,
            prompt_text=prompt_text,
        )

        with self._inference_lock:
            model = manager.get(mode)
            if mode == "clone":
                extra = self._clone_kwargs(ref_path, ref_text)
            else:
                anchor = self._ensure_voice_anchor(
                    model,
                    mode=mode,
                    speaker=speaker,
                    instruct=instruct,
                )
                extra = self._anchor_kwargs(anchor)
            extra.update(
                self._continuation_kwargs(
                    prompt_path=prompt_path,
                    prompt_text=prompt_text,
                )
            )

            with self._generation_rng(seed):
                generator = model.generate_streaming(
                    text=target_text,
                    cfg_value=2.0,
                    inference_timesteps=10,
                    max_len=4096,
                    normalize=False,
                    denoise=False,
                    retry_badcase=False,
                    **extra,
                )
                try:
                    for chunk in generator:
                        if cancel_event is not None and cancel_event.is_set():
                            break
                        wav = np.asarray(chunk, dtype=np.float32).reshape(-1)
                        if wav.size:
                            yield wav, int(model.tts_model.sample_rate)
                finally:
                    close = getattr(generator, "close", None)
                    if close is not None:
                        close()

    @staticmethod
    def wav_bytes(wav: np.ndarray, sample_rate: int) -> bytes:
        buffer = io.BytesIO()
        sf.write(buffer, wav, sample_rate, format="WAV")
        return buffer.getvalue()

    @staticmethod
    def pcm_bytes(wav: np.ndarray) -> bytes:
        """转成浏览器可直接调度的单声道 PCM s16le。"""
        pcm = np.clip(np.asarray(wav, dtype=np.float32).reshape(-1), -1.0, 1.0)
        return (pcm * 32767.0).astype("<i2", copy=False).tobytes()


tts_service = TTSService()
