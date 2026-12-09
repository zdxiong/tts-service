#!/usr/bin/env python
"""VoxCPM2 统一命令行入口。

示例：
  python scripts/tts.py custom --text "你好，这是测试" --speaker natural_female
  python scripts/tts.py clone --text "新内容" --ref-audio ref.wav --ref-text "参考原话"
  python scripts/tts.py design --text "新内容" --voice-desc "沉稳自然的中年男声"
  python scripts/tts.py custom --text "流式测试" --stream
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import soundfile as sf

from app.config import VOICE_PRESETS
from app.services.tts import tts_service

OUT_DIR = ROOT / "outputs"


def read_text(args: argparse.Namespace) -> str:
    if args.text_file:
        return Path(args.text_file).read_text(encoding="utf-8").strip()
    return (args.text or "").strip()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="VoxCPM2 本地语音合成")
    parser.add_argument("mode", choices=["custom", "clone", "design"])
    parser.add_argument("--text", help="要合成的文本")
    parser.add_argument("--text-file", help="从 UTF-8 文本文件读取长文本")
    parser.add_argument("--out", help="输出 WAV 路径；默认保存到 outputs/")
    parser.add_argument("--stream", action="store_true", help="使用模型原生流式接口")
    parser.add_argument(
        "--language",
        default="Auto",
        help="兼容旧参数；VoxCPM2 会自动识别文本语言",
    )
    parser.add_argument(
        "--speaker",
        default="natural_female",
        choices=sorted(VOICE_PRESETS),
        help="预设音色 ID",
    )
    parser.add_argument("--instruct", help="表达方式或补充声音描述")
    parser.add_argument("--ref-audio", help="克隆模式参考音频")
    parser.add_argument("--ref-text", help="参考音频对应的原话")
    parser.add_argument("--voice-desc", dest="voice_desc", help="设计模式的声音描述")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    text = read_text(args)
    if not text:
        parser.error("需要 --text 或 --text-file")
    if args.mode == "clone" and not args.ref_audio:
        parser.error("clone 模式需要 --ref-audio")
    if args.mode == "design" and not args.voice_desc:
        parser.error("design 模式需要 --voice-desc")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = Path(args.out) if args.out else OUT_DIR / (
        f"{args.mode}_{time.strftime('%Y%m%d_%H%M%S')}.wav"
    )
    out.parent.mkdir(parents=True, exist_ok=True)

    kwargs = {
        "mode": args.mode,
        "text": text,
        "language": args.language,
        "speaker": args.speaker if args.mode == "custom" else None,
        "instruct": args.voice_desc if args.mode == "design" else args.instruct,
        "ref_path": args.ref_audio,
        "ref_text": args.ref_text,
    }

    started = time.perf_counter()
    if args.stream:
        chunks: list[np.ndarray] = []
        sample_rate = 0
        first_chunk_at: float | None = None
        for chunk, sample_rate in tts_service.stream_synthesize(**kwargs):
            if first_chunk_at is None:
                first_chunk_at = time.perf_counter() - started
            chunks.append(np.asarray(chunk, dtype=np.float32).reshape(-1))
        if not chunks:
            raise RuntimeError("流式生成没有返回音频")
        wav = np.concatenate(chunks)
        elapsed = time.perf_counter() - started
        audio_seconds = len(wav) / sample_rate
        print(f"首块延迟 {first_chunk_at or 0:.3f}s")
        print(f"分块 {len(chunks)} 个，音频 {audio_seconds:.2f}s，总耗时 {elapsed:.2f}s")
    else:
        wav, sample_rate = tts_service.synthesize(**kwargs)
        elapsed = time.perf_counter() - started
        print(f"合成耗时 {elapsed:.2f}s，音频 {len(wav) / sample_rate:.2f}s")

    sf.write(out, wav, sample_rate)
    print(f"采样率 {sample_rate} Hz")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
