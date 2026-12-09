import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

from app.main import app
from app.services.dify_llm import (
    DifyConfig,
    DifyError,
    generate_speech_script,
)


def _config(api_key: str = "test-dify-key") -> DifyConfig:
    return DifyConfig(
        base_url="http://dify.test/v1",
        api_key=api_key,
        user="shengjian-test",
        timeout=5,
    )


class DifyServiceTest(unittest.IsolatedAsyncioTestCase):
    async def test_success_cleans_markdown_and_preserves_conversation(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["authorization"] = request.headers.get("authorization")
            captured["payload"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "answer": "# 今日声音\n\n**你好**，[世界](https://example.com)。",
                    "conversation_id": "conversation-1",
                    "message_id": "message-1",
                },
            )

        result = await generate_speech_script(
            "写一段自然问候",
            max_chars=500,
            config=_config(),
            transport=httpx.MockTransport(handler),
        )

        self.assertEqual(captured["authorization"], "Bearer test-dify-key")
        self.assertEqual(captured["payload"]["response_mode"], "blocking")
        self.assertEqual(captured["payload"]["user"], "shengjian-test")
        self.assertEqual(captured["payload"]["query"], "写一段自然问候")
        self.assertEqual(result["text"], "今日声音\n\n你好，世界。")
        self.assertEqual(result["conversation_id"], "conversation-1")
        self.assertEqual(result["message_id"], "message-1")
        self.assertFalse(result["truncated"])

    async def test_long_answer_is_trimmed_at_sentence_boundary(self):
        answer = "第一段完整内容。" + "第二段内容很长" * 100

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"answer": answer})

        result = await generate_speech_script(
            "写长文",
            max_chars=120,
            config=_config(),
            transport=httpx.MockTransport(handler),
        )

        self.assertTrue(result["truncated"])
        self.assertLessEqual(len(result["text"]), 120)
        self.assertTrue(result["text"].endswith("。"))

    async def test_auth_error_does_not_echo_key_or_upstream_body(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                401,
                json={"message": "invalid key test-dify-key"},
            )

        with self.assertRaises(DifyError) as context:
            await generate_speech_script(
                "测试",
                max_chars=200,
                config=_config(),
                transport=httpx.MockTransport(handler),
            )

        self.assertEqual(context.exception.status_code, 503)
        self.assertIn("鉴权失败", str(context.exception))
        self.assertNotIn("test-dify-key", str(context.exception))

    async def test_timeout_has_readable_message(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("upstream timeout", request=request)

        with self.assertRaises(DifyError) as context:
            await generate_speech_script(
                "测试",
                max_chars=200,
                config=_config(),
                transport=httpx.MockTransport(handler),
            )

        self.assertEqual(context.exception.status_code, 504)
        self.assertIn("超时", str(context.exception))

    async def test_unconfigured_key_is_rejected_before_network(self):
        with self.assertRaises(DifyError) as context:
            await generate_speech_script(
                "测试",
                max_chars=200,
                config=_config(api_key=""),
            )

        self.assertEqual(context.exception.code, "dify_not_configured")
        self.assertIn("DIFY_API_KEY", str(context.exception))


class CreationApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_config_reports_status_without_key(self):
        with patch(
            "app.api.creation.DifyConfig.from_env",
            return_value=_config(api_key="secret-not-returned"),
        ):
            response = self.client.get("/api/creation/config")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["configured"])
        self.assertEqual(payload["workflow"], "dify_script_then_tts")
        self.assertNotIn("secret-not-returned", response.text)

    def test_script_returns_generated_text(self):
        generated = {
            "text": "这是由 Dify 生成的朗读正文。",
            "conversation_id": "conversation-2",
            "message_id": "message-2",
            "elapsed_ms": 88,
            "truncated": False,
            "char_count": 14,
        }
        with patch(
            "app.api.creation.generate_speech_script",
            new=AsyncMock(return_value=generated),
        ) as generate:
            response = self.client.post(
                "/api/creation/script",
                json={"prompt": "写一段问候", "max_chars": 600},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), generated)
        generate.assert_awaited_once()
        self.assertEqual(generate.await_args.args[0], "写一段问候")

    def test_script_rejects_whitespace_prompt(self):
        response = self.client.post(
            "/api/creation/script",
            json={"prompt": "   ", "max_chars": 600},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("创作要求", response.json()["detail"])

    def test_dify_error_is_mapped_without_upstream_details(self):
        with patch(
            "app.api.creation.generate_speech_script",
            new=AsyncMock(
                side_effect=DifyError(
                    "Dify 请求过于频繁，请稍后再试",
                    status_code=429,
                    code="dify_rate_limited",
                )
            ),
        ):
            response = self.client.post(
                "/api/creation/script",
                json={"prompt": "写一段问候", "max_chars": 600},
            )

        self.assertEqual(response.status_code, 429)
        self.assertIn("过于频繁", response.json()["detail"])
        self.assertNotIn("Bearer", response.text)


if __name__ == "__main__":
    unittest.main()
