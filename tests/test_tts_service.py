import unittest
from unittest.mock import patch

import numpy as np
import torch

from app.services.tts import TTSService


class TTSServiceComposeTest(unittest.TestCase):
    def setUp(self):
        self.service = TTSService()

    def test_custom_prompt_includes_preset_and_instruction(self):
        text = self.service.compose_text(
            mode="custom",
            text="你好。",
            speaker="natural_female",
            instruct="语速稍慢",
        )
        self.assertTrue(text.startswith("(自然、亲切的年轻女声"))
        self.assertIn("语速稍慢", text)
        self.assertTrue(text.endswith(")你好。"))

    def test_design_requires_description(self):
        with self.assertRaisesRegex(ValueError, "声音描述"):
            self.service.compose_text(mode="design", text="测试")

    def test_clone_prompt_is_plain_without_instruction(self):
        self.assertEqual(
            self.service.compose_text(mode="clone", text="测试"),
            "测试",
        )

    def test_custom_anchor_is_identity_only_and_target_keeps_style(self):
        anchor = self.service.compose_anchor_text(
            mode="custom",
            text="你好。",
            speaker="natural_female",
            instruct="语速稍慢",
        )
        target = self.service.compose_target_text(
            mode="custom",
            text="你好。",
            speaker="natural_female",
            instruct="语速稍慢",
        )
        self.assertTrue(anchor.startswith("(自然、亲切的年轻女声"))
        self.assertNotIn("语速稍慢", anchor)
        self.assertEqual(target, "(语速稍慢)你好。")

    def test_custom_anchor_reuses_voice_when_style_changes(self):
        first = self.service.voice_anchor_key(
            mode="custom",
            speaker="natural_female",
            instruct="语速稍慢",
        )
        second = self.service.voice_anchor_key(
            mode="custom",
            speaker="natural_female",
            instruct="语气更轻快",
        )
        self.assertEqual(first, second)

    def test_design_anchor_changes_with_voice_description(self):
        first = self.service.voice_anchor_key(
            mode="design",
            speaker="natural_female",
            instruct="温柔女声",
        )
        second = self.service.voice_anchor_key(
            mode="design",
            speaker="natural_female",
            instruct="沉稳男声",
        )
        self.assertNotEqual(first, second)

    def test_anchor_kwargs_use_reference_only(self):
        kwargs = self.service._anchor_kwargs("/tmp/voice.wav")
        self.assertEqual(kwargs, {"reference_wav_path": "/tmp/voice.wav"})

    def test_voice_anchor_key_is_stable_and_mode_specific(self):
        first = self.service.voice_anchor_key(
            mode="custom",
            speaker="natural_female",
            instruct="自然交流",
        )
        second = self.service.voice_anchor_key(
            mode="custom",
            speaker="natural_female",
            instruct="自然交流",
        )
        design = self.service.voice_anchor_key(
            mode="design",
            speaker="natural_female",
            instruct="自然交流",
        )
        self.assertEqual(first, second)
        self.assertNotEqual(first, design)

    def test_context_is_control_only_and_not_spoken(self):
        text = "这段话只应该朗读正文，不应该朗读背景说明。"
        context = "用户正在询问一个需要认真解释的问题。"
        target = self.service.compose_target_text(
            mode="custom",
            text=text,
            context=context,
        )
        control, spoken = target.rsplit(")", 1)
        self.assertIn(context, control)
        self.assertIn("不要朗读", control)
        self.assertEqual(spoken, text)
        self.assertNotIn(context, spoken)

    def test_style_is_control_only_and_not_spoken(self):
        text = "这段回答应该保持自然、清晰，并且容易被听众理解。"
        style = "像日常交流一样自然，重点处稍微停顿，不要夸张。"
        target = self.service.compose_target_text(
            mode="custom",
            text=text,
            style=style,
        )
        control, spoken = target.rsplit(")", 1)
        self.assertIn(style.rstrip("。！？；，,.;!?"), control)
        self.assertEqual(spoken, text)
        self.assertNotIn(style, spoken)

    def test_context_length_is_limited(self):
        with self.assertRaisesRegex(ValueError, "上下文"):
            self.service.compose_target_text(
                mode="custom",
                text="测试",
                context="背" * 2001,
            )

    def test_pcm_is_16_bit_little_endian_mono(self):
        wav = np.array([-1.0, 0.0, 1.0], dtype=np.float32)
        pcm = self.service.pcm_bytes(wav)
        self.assertEqual(len(pcm), 6)
        self.assertEqual(np.frombuffer(pcm, dtype="<i2").tolist(), [-32767, 0, 32767])

    def test_short_control_is_compact(self):
        context = "用户希望得到简洁、直接的回答。"
        style = "自然、克制，像日常交流；重点处稍作停顿，不要夸张。"
        short = self.service.compose_target_text(
            mode="custom",
            text="好的！",
            context=context,
            style=style,
        )
        long = self.service.compose_target_text(
            mode="custom",
            text="这是一段明显更长的文本，用来确认长句会使用完整的自然表达控制。",
            context=context,
            style=style,
        )
        short_control = short.rsplit(")", 1)[0] + ")"
        long_control = long.rsplit(")", 1)[0] + ")"
        self.assertLess(len(short_control), len(long_control) / 2)
        self.assertIn("风格:", short_control)
        self.assertIn("只读当前句", short_control)

    def test_continuation_kwargs_require_audio_and_matching_text(self):
        self.assertEqual(
            self.service._continuation_kwargs(
                prompt_path="/tmp/previous.wav",
                prompt_text="上一句。",
            ),
            {
                "prompt_wav_path": "/tmp/previous.wav",
                "prompt_text": "上一句。",
            },
        )
        self.assertEqual(
            self.service._continuation_kwargs(
                prompt_path="/tmp/previous.wav",
                prompt_text="",
            ),
            {},
        )

    def test_generation_rng_replays_the_same_seed(self):
        with patch("torch.cuda.is_available", return_value=False):
            with self.service._generation_rng(1234):
                first = torch.randn(8)
            with self.service._generation_rng(1234):
                second = torch.randn(8)
        torch.testing.assert_close(first, second)

    def test_continuation_target_uses_plain_text_to_match_prompt_audio(self):
        target = self.service.compose_generation_text(
            mode="custom",
            text="好的！",
            context="用户希望回答简洁、明确。",
            style="自然但稍微克制",
            prompt_path="/tmp/previous.wav",
            prompt_text="今天的天气不错。",
        )
        self.assertEqual(target, "好的！")


if __name__ == "__main__":
    unittest.main()
