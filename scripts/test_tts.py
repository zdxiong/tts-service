#!/usr/bin/env python
"""VoxCPM2 预设音色快速验证。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import soundfile as sf

from app.services.tts import tts_service

OUT = ROOT / "outputs" / "voxcpm2_smoke_test.wav"


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    wav, sample_rate = tts_service.synthesize(
        mode="custom",
        text="你好，这是 VoxCPM2 的中文语音验证。语气保持自然，像日常聊天一样。",
        speaker="natural_female",
        instruct="语速适中，表达平稳，不要夸张起伏",
    )
    sf.write(OUT, wav, sample_rate)
    print(f"OK  {time.perf_counter() - started:.2f}s  {sample_rate} Hz")
    print(OUT)


if __name__ == "__main__":
    main()
