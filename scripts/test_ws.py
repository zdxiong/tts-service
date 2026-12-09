#!/usr/bin/env python
"""VoxCPM2 WebSocket PCM 流式接口冒烟测试。"""
from __future__ import annotations

import argparse
import asyncio
import json
import wave
from pathlib import Path

import websockets


async def recv_json(ws, timeout: float = 120) -> dict:
    message = await asyncio.wait_for(ws.recv(), timeout=timeout)
    if isinstance(message, bytes):
        raise RuntimeError(f"预期控制消息，实际收到 {len(message)} 字节二进制帧")
    return json.loads(message)


async def send_and_wait(
    ws,
    text: str,
    counters: dict,
    context: str = "",
    style: str = "",
) -> bytes:
    batch_seconds = 0.0
    batch_pcm = bytearray()
    payload = {"type": "text", "text": text}
    if context:
        payload["context"] = context
    if style:
        payload["style"] = style
    await ws.send(json.dumps(payload))
    text_id = None
    while True:
        message = await asyncio.wait_for(ws.recv(), timeout=120)
        if isinstance(message, bytes):
            if not text_id:
                raise RuntimeError("收到 PCM 帧前没有 audio_chunk 元数据")
            counters["frames"] += 1
            batch_pcm.extend(message)
            print(f"PCM 帧 {counters['frames']}: {len(message)} bytes")
            continue

        data = json.loads(message)
        kind = data.get("type")
        print("控制消息:", kind)
        if kind == "audio_chunk":
            text_id = data.get("text_id")
            duration = float(data.get("duration") or 0)
            counters["seconds"] += duration
            batch_seconds += duration
        elif kind == "batch_done":
            print(f"batch {text!r}: {batch_seconds:.2f}s, continued={data.get('continued')}")
            return bytes(batch_pcm)
        elif kind == "error":
            raise RuntimeError(data.get("message") or "流式合成失败")


async def main(
    ref_audio_id: str | None = None,
    context: str = "",
    style: str = "",
    stability: bool = True,
    texts: list[str] | None = None,
    output: str = "",
    seed: int | None = None,
) -> None:
    uri = "ws://127.0.0.1:8010/ws/tts/stream"
    async with websockets.connect(uri, max_size=None) as ws:
        start = {
            "type": "start",
            "mode": "clone" if ref_audio_id else "custom",
            "language": "Auto",
            "speaker": "natural_female",
            "instruct": "" if ref_audio_id else "语速适中，像日常交流，不要夸张起伏",
            "stabilize_short_sentences": stability,
        }
        if ref_audio_id:
            start["ref_audio_id"] = ref_audio_id
        if seed is not None:
            start["seed"] = seed
        if context:
            start["context"] = context
        if style:
            start["style"] = style
        await ws.send(json.dumps(start))
        ready = await recv_json(ws)
        print("ready:", ready)
        if ready.get("type") != "ready":
            raise RuntimeError(f"会话未就绪: {ready}")

        counters = {"frames": 0, "seconds": 0.0}
        test_texts = texts or [
            "今天的天气不错。",
            "适合出去走走。",
        ]
        full_pcm = bytearray()
        for text in test_texts:
            full_pcm.extend(
                await send_and_wait(
                    ws,
                    text,
                    counters,
                    context=context,
                    style=style,
                )
            )

        await ws.send(json.dumps({
            "type": "stop",
            "save": False,
            "full_text": chr(10).join(test_texts),
        }))
        while True:
            done = await recv_json(ws)
            if done.get("type") == "done":
                print("done:", done)
                break
            if done.get("type") == "error":
                raise RuntimeError(done.get("message") or "结束会话失败")

        print(f"PCM 帧总数: {counters['frames']}，音频时长: {counters['seconds']:.2f}s")
        if output:
            output_path = Path(output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(output_path), "wb") as wav_file:
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(int(ready["sample_rate"]))
                wav_file.writeframes(full_pcm)
            print(f"音频已保存: {output_path.resolve()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="VoxCPM2 WebSocket 流式冒烟测试")
    parser.add_argument(
        "--ref-audio-id",
        default="",
        help="使用音频库中的指定记录作为流式克隆参考音频",
    )
    parser.add_argument("--context", default="", help="不朗读的背景上下文")
    parser.add_argument("--style", default="", help="表达风格")
    parser.add_argument(
        "--no-stability",
        action="store_true",
        help="关闭短句续写，用于 A/B 对比",
    )
    parser.add_argument(
        "--text",
        action="append",
        default=None,
        help="按顺序发送的短句，可重复指定",
    )
    parser.add_argument("--output", default="", help="可选：保存合并后的 WAV 路径")
    parser.add_argument("--seed", type=int, default=None, help="固定会话随机种子")
    args = parser.parse_args()
    asyncio.run(
        main(
            args.ref_audio_id.strip() or None,
            context=args.context.strip(),
            style=args.style.strip(),
            stability=not args.no_stability,
            texts=[text.strip() for text in args.text if text.strip()] if args.text else None,
            output=args.output.strip(),
            seed=args.seed,
        )
    )
