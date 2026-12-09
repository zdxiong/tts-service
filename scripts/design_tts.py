#!/usr/bin/env python
"""VoxCPM2 文字设计音色示例。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import soundfile as sf

from app.services.tts import tts_service

OUT = ROOT / "outputs" / "voxcpm2_design_test.wav"


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    wav, sample_rate = tts_service.synthesize(
        mode="design",
        text="今天的天气不错，我们像平时聊天一样，慢慢聊几句。",
        instruct="自然、克制的年轻男声，语速适中，交流感强，不要夸张情绪",
    )
    sf.write(OUT, wav, sample_rate)
    print(f"OK  {time.perf_counter() - started:.2f}s  {sample_rate} Hz")
    print(OUT)


if __name__ == "__main__":
    main()
