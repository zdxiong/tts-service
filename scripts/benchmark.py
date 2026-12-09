#!/usr/bin/env python
"""VoxCPM2 非流式与原生流式性能测试。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.model_manager import manager
from app.services.tts import tts_service

CASES = [
    ("短句", "你好，这是测试。"),
    ("中句", "这是一句中等长度的句子，用来测量正常语音合成的耗时表现。"),
    (
        "长句",
        "语音技术正在快速发展，通过一段较长的文本，可以检验模型在多句子场景下的合成速度、稳定性以及实时因子。",
    ),
]


def main() -> None:
    started = time.perf_counter()
    manager.get()
    print(f"模型加载耗时: {time.perf_counter() - started:.2f}s\n")
    print(f"{'类型':<4}{'字数':>4}  {'合成耗时':>8}  {'音频时长':>8}  {'RTF':>6}")
    for name, text in CASES:
        started = time.perf_counter()
        wav, sample_rate = tts_service.synthesize(
            mode="custom",
            text=text,
            speaker="natural_female",
        )
        cost = time.perf_counter() - started
        audio_seconds = len(wav) / sample_rate
        print(f"{name:<4}{len(text):>4}  {cost:>7.2f}s  {audio_seconds:>7.2f}s  {cost / audio_seconds:>6.3f}")

    started = time.perf_counter()
    generator = tts_service.stream_synthesize(
        mode="custom",
        text="这是 VoxCPM2 原生流式首包延迟测试。",
        speaker="natural_female",
    )
    first_chunk, sample_rate = next(generator)
    first_latency = time.perf_counter() - started
    generator.close()
    print(
        f"\n原生流式首块延迟: {first_latency:.3f}s，"
        f"首块 {len(first_chunk) / sample_rate:.3f}s"
    )


if __name__ == "__main__":
    main()
