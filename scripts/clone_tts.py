#!/usr/bin/env python
"""VoxCPM2 声音克隆示例。

可通过环境变量覆盖：
  VOXCPM_REF_AUDIO  参考音频路径
  VOXCPM_REF_TEXT   参考音频原话（可选，提供后还原度更高）
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import soundfile as sf

from app.services.tts import tts_service

REF_AUDIO = Path(os.environ.get("VOXCPM_REF_AUDIO", ROOT / "outputs" / "voxcpm2_test.wav"))
REF_TEXT = os.environ.get("VOXCPM_REF_TEXT", "")
TARGET_TEXT = "这是使用 VoxCPM2 克隆声音朗读的新内容，语气自然，像平时交流一样。"
OUT = ROOT / "outputs" / "voxcpm2_clone_test.wav"


def main() -> None:
    if not REF_AUDIO.is_file():
        raise SystemExit(
            f"参考音频不存在：{REF_AUDIO}\n"
            "请设置 VOXCPM_REF_AUDIO，例如：VOXCPM_REF_AUDIO=/path/ref.wav"
        )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    wav, sample_rate = tts_service.synthesize(
        mode="clone",
        text=TARGET_TEXT,
        ref_path=str(REF_AUDIO),
        ref_text=REF_TEXT or None,
    )
    sf.write(OUT, wav, sample_rate)
    print(f"OK  {time.perf_counter() - started:.2f}s  {sample_rate} Hz")
    print(OUT)


if __name__ == "__main__":
    main()
