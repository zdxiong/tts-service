import asyncio
import base64
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from app.api.stream import (
    StreamProtocolError,
    StreamSession,
    _create_session,
    _merge_recent_context,
    _synthesize_text,
)


class _FakeWebSocket:
    def __init__(self):
        self.json_messages = []
        self.binary_messages = []

    async def send_json(self, payload):
        self.json_messages.append(payload)

    async def send_bytes(self, payload):
        self.binary_messages.append(payload)


class StreamSessionTest(unittest.IsolatedAsyncioTestCase):
    async def test_clone_can_use_audio_library_file_without_deleting_it(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            library_path = Path(temp_dir) / "library.wav"
            library_path.write_bytes(b"library-audio")
            with patch("app.api.stream.storage.wav_path", return_value=library_path):
                session = await _create_session(
                    {
                        "mode": "clone",
                        "ref_audio_id": "library-id",
                        "ref_text": "参考原话",
                    }
                )

            self.assertEqual(session.ref_path, library_path)
            self.assertEqual(session.reference_source, "library")
            self.assertFalse(session.owns_ref_path)
            session.cleanup()
            self.assertTrue(library_path.is_file())

    async def test_clone_upload_still_uses_temporary_file_and_cleans_up(self):
        encoded = base64.b64encode(b"uploaded-audio").decode("ascii")
        session = await _create_session(
            {
                "mode": "clone",
                "ref_audio_b64": f"data:audio/wav;base64,{encoded}",
            }
        )

        self.assertIsNotNone(session.ref_path)
        self.assertEqual(session.reference_source, "upload")
        self.assertTrue(session.owns_ref_path)
        uploaded_path = session.ref_path
        self.assertTrue(uploaded_path.is_file())
        session.cleanup()
        self.assertFalse(uploaded_path.exists())

    async def test_session_keeps_context_and_style_out_of_spoken_text(self):
        session = await _create_session(
            {
                "mode": "custom",
                "context": "用户刚提出一个追问，希望回答简洁。",
                "style": "自然、克制的日常交流",
            }
        )
        session.text_parts.append("我会再补充一个例子。")

        self.assertEqual(session.context, "用户刚提出一个追问，希望回答简洁。")
        self.assertEqual(session.style, "自然、克制的日常交流")
        self.assertEqual(session.full_text(), "我会再补充一个例子。")

    async def test_session_rejects_context_over_limit(self):
        with self.assertRaisesRegex(StreamProtocolError, "上下文"):
            await _create_session(
                {"mode": "custom", "context": "背" * 2001}
            )

    def test_recent_context_uses_only_last_two_lines_and_respects_limit(self):
        context = _merge_recent_context(
            "今天的主题是产品使用说明。",
            ["第一段。", "第二段说明。", "第三段补充。", "第四段总结。"],
        )
        self.assertIn("最近已播报", context)
        self.assertNotIn("第一段", context)
        self.assertIn("第三段补充", context)
        self.assertIn("第四段总结", context)
        self.assertLessEqual(len(context), 2000)

    async def test_clone_rejects_missing_library_record(self):
        with patch("app.api.stream.storage.wav_path", return_value=None):
            with self.assertRaisesRegex(StreamProtocolError, "音频库素材不存在"):
                await _create_session(
                    {"mode": "clone", "ref_audio_id": "missing-id"}
                )

    async def test_clone_requires_library_id_or_upload(self):
        with self.assertRaisesRegex(StreamProtocolError, "ref_audio_id"):
            await _create_session({"mode": "clone"})

    async def test_session_has_fixed_seed_and_stability_defaults(self):
        session = await _create_session({"mode": "custom", "seed": 12345})
        self.assertEqual(session.seed, 12345)
        self.assertTrue(session.stabilize_short_sentences)

        random_session = await _create_session({"mode": "custom"})
        self.assertIsInstance(random_session.seed, int)
        self.assertGreaterEqual(random_session.seed, 0)

    async def test_session_rejects_invalid_seed(self):
        with self.assertRaisesRegex(StreamProtocolError, "seed"):
            await _create_session({"mode": "custom", "seed": -1})
        with self.assertRaisesRegex(StreamProtocolError, "seed"):
            await _create_session({"mode": "custom", "seed": "abc"})

    async def test_short_utterance_uses_previous_audio_prompt(self):
        session = StreamSession(
            mode="custom",
            language="Auto",
            speaker="natural_female",
            instruct="",
            seed=77,
        )
        ws = _FakeWebSocket()
        calls = []
        second_path = None

        def fake_stream_synthesize(**kwargs):
            if kwargs.get("prompt_path"):
                self.assertTrue(Path(kwargs["prompt_path"]).is_file())
            calls.append(kwargs)
            yield np.full(160, 0.05, dtype=np.float32), 16_000

        try:
            with patch(
                "app.api.stream.tts_service.stream_synthesize",
                side_effect=fake_stream_synthesize,
            ):
                await _synthesize_text(
                    ws,
                    asyncio.Lock(),
                    session,
                    "今天的天气不错。",
                    threading.Event(),
                )
                first_path = session.continuation_path
                self.assertIsNotNone(first_path)
                self.assertTrue(first_path.is_file())

                await _synthesize_text(
                    ws,
                    asyncio.Lock(),
                    session,
                    "适合出去走走。",
                    threading.Event(),
                )
                second_path = session.continuation_path

            self.assertIsNone(calls[0].get("prompt_path"))
            self.assertEqual(calls[1]["prompt_path"], str(first_path))
            self.assertEqual(calls[1]["prompt_text"], "今天的天气不错。")
            self.assertTrue(all(call["seed"] == 77 for call in calls))
            self.assertEqual(session.text_parts, ["今天的天气不错。", "适合出去走走。"])
            self.assertEqual(
                [item["continued"] for item in ws.json_messages if item.get("type") == "processing"],
                [False, True],
            )
            self.assertFalse(first_path.exists())
            self.assertIsNotNone(second_path)
            self.assertTrue(second_path.is_file())
        finally:
            session.cleanup()

        self.assertFalse(second_path.exists())

    async def test_long_utterance_does_not_use_short_prompt(self):
        session = StreamSession(
            mode="custom",
            language="Auto",
            speaker="natural_female",
            instruct="",
        )
        try:
            session.remember_utterance(
                [np.zeros(160, dtype=np.float32)],
                16_000,
                "今天的天气不错。",
            )
            prompt_path, prompt_text = session.continuation_prompt(
                "这是一条明显超过短句阈值的完整说明文本，需要保持正常的长句生成路径，不能错误沿用上一句的短句音频。"
            )
            self.assertIsNone(prompt_path)
            self.assertIsNone(prompt_text)
        finally:
            session.cleanup()

    async def test_emphatic_punctuation_resets_short_sentence_continuation(self):
        session = StreamSession(
            mode="custom",
            language="Auto",
            speaker="natural_female",
            instruct="",
        )
        try:
            session.remember_utterance(
                [np.zeros(160, dtype=np.float32)],
                16_000,
                "我先说明一下。",
            )
            self.assertEqual(session.continuation_prompt("太好了！"), (None, None))

            session.continuation_text = "太好了！"
            self.assertEqual(session.continuation_prompt("适合出去走走。"), (None, None))
        finally:
            session.cleanup()



if __name__ == "__main__":
    unittest.main()
