import asyncio
import gzip
import json
import struct
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.api.doubao import _persist_doubao_audio, _synthesize_doubao
from app.main import app
from app.services.doubao_tts import (
    AUDIO_ONLY_SERVER,
    FULL_SERVER,
    DoubaoConfig,
    DoubaoEvent,
    DoubaoMessage,
    DoubaoProtocolError,
    chunk_text,
    connection_error_message,
    decode_message,
    encode_event,
)


class _FakeWebSocket:
    def __init__(self):
        self.json_messages = []
        self.binary_messages = []

    async def send_json(self, payload):
        self.json_messages.append(payload)

    async def send_bytes(self, payload):
        self.binary_messages.append(payload)


class _FakeDoubaoClient:
    def __init__(self, messages):
        self.messages = list(messages)
        self.log_id = "log-test-123"
        self.cancel_requested = False
        self.sent_text = ""
        self.finished = False
        self.cancelled = False

    async def send_text_chunks(self, text):
        self.sent_text = text

    async def finish_session(self):
        self.finished = True

    async def receive(self):
        if not self.messages:
            await asyncio.sleep(0.01)
            raise DoubaoProtocolError("没有更多测试消息")
        return self.messages.pop(0)

    async def cancel_session(self):
        self.cancelled = True
        self.cancel_requested = True

    async def close(self):
        return None


def _message(event, payload=None, *, msg_type=FULL_SERVER, sequence=0):
    body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return DoubaoMessage(
        msg_type=msg_type,
        flags=4,
        event=int(event),
        session_id="session-test",
        sequence=sequence,
        payload=body,
    )


def _server_frame(event, payload, *, msg_type=FULL_SERVER, compressed=False):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    compression = 1 if compressed else 0
    if compressed:
        body = gzip.compress(body)
    session = b"session-test"
    return (
        bytes([0x11, (msg_type << 4) | 0x04, 0x10 | compression, 0])
        + struct.pack(">i", event)
        + struct.pack(">I", len(session))
        + session
        + struct.pack(">I", len(body))
        + body
    )


class DoubaoConnectionErrorTest(unittest.TestCase):
    def test_401_points_to_speech_console_without_leaking_credentials(self):
        message = connection_error_message(401, "Invalid X-Api-Key")
        self.assertIn("语音技术", message)
        self.assertIn("方舟", message)
        self.assertIn("Invalid X-Api-Key", message)
        self.assertNotIn("Bearer ", message)

    def test_unexpected_status_includes_code_and_compact_detail(self):
        message = connection_error_message(502, "bad gateway\nfrom upstream")
        self.assertIn("HTTP 502", message)
        self.assertIn("bad gateway from upstream", message)


class DoubaoConfigTest(unittest.TestCase):
    def test_api_key_configuration(self):
        config = DoubaoConfig.from_payload(
            {
                "api_key": "test-key",
                "voice_type": "voice-a",
                "sample_rate": 24000,
                "speech_rate": -10,
            }
        )
        self.assertEqual(config.auth_mode, "api_key")
        self.assertEqual(config.sample_rate, 24000)
        self.assertEqual(config.speech_rate, -10)
        self.assertEqual(config.headers()["X-Api-Key"], "test-key")

    def test_explicit_legacy_credentials_override_server_api_key(self):
        config = DoubaoConfig.from_payload(
            {
                "app_id": "app-id",
                "access_token": "access-token",
                "voice_type": "voice-a",
            },
            fallback_api_key="server-key",
        )
        self.assertEqual(config.auth_mode, "legacy")
        headers = config.headers()
        self.assertEqual(headers["X-Api-App-Id"], "app-id")
        self.assertEqual(headers["X-Api-Access-Key"], "access-token")
        self.assertNotIn("X-Api-Key", headers)

    def test_empty_session_credentials_use_server_fallback(self):
        config = DoubaoConfig.from_payload(
            {"api_key": "", "app_id": "", "access_token": "", "voice_type": "voice-a"},
            fallback_api_key="server-key",
        )
        self.assertEqual(config.api_key, "server-key")

    def test_missing_credentials_are_rejected(self):
        with self.assertRaisesRegex(DoubaoProtocolError, "未配置豆包凭证"):
            DoubaoConfig.from_payload({"voice_type": "voice-a"})

    def test_partial_legacy_credentials_are_rejected(self):
        with self.assertRaisesRegex(DoubaoProtocolError, "完整"):
            DoubaoConfig.from_payload(
                {"app_id": "app-id", "voice_type": "voice-a"},
                fallback_api_key="server-key",
            )

    def test_invalid_audio_parameters_are_rejected(self):
        with self.assertRaisesRegex(DoubaoProtocolError, "采样率"):
            DoubaoConfig.from_payload(
                {"api_key": "key", "voice_type": "voice", "sample_rate": 12345}
            )
        with self.assertRaisesRegex(DoubaoProtocolError, "语速"):
            DoubaoConfig.from_payload(
                {"api_key": "key", "voice_type": "voice", "speech_rate": 101}
            )

    def test_context_limit_is_enforced(self):
        with self.assertRaisesRegex(DoubaoProtocolError, "语气说明"):
            DoubaoConfig.from_payload(
                {
                    "api_key": "key",
                    "voice_type": "voice",
                    "context": "语气" * 251,
                }
            )


class DoubaoProtocolTest(unittest.TestCase):
    def test_encode_and_decode_session_event(self):
        payload = {"event": 100, "req_params": {"text": "你好"}}
        frame = encode_event(
            DoubaoEvent.TASK_REQUEST,
            session_id="session-test",
            payload=payload,
        )
        message = decode_message(frame)
        self.assertEqual(message.msg_type, 1)
        self.assertEqual(message.event, DoubaoEvent.TASK_REQUEST)
        self.assertEqual(message.session_id, "session-test")
        self.assertEqual(message.json_payload(), payload)

    def test_decode_compressed_server_frame(self):
        frame = _server_frame(
            DoubaoEvent.TTS_SENTENCE_START,
            {"text": "第一句"},
            compressed=True,
        )
        message = decode_message(frame)
        self.assertEqual(message.event, DoubaoEvent.TTS_SENTENCE_START)
        self.assertEqual(message.json_payload()["text"], "第一句")

    def test_chunk_text_preserves_all_characters(self):
        text = "第一句。第二句！第三句没有标点\n第四句？最后"
        chunks = chunk_text(text, max_chars=5)
        self.assertEqual("".join(chunks), text)
        self.assertTrue(all(0 < len(chunk) <= 5 for chunk in chunks))


class DoubaoSynthesisTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.record = {
            "id": "audio-test",
            "name": "你好",
            "audio_url": "/api/audio/audio-test/file",
        }
        self.persist = AsyncMock(return_value=self.record)
        patcher = patch("app.api.doubao._persist_doubao_audio", new=self.persist)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_audio_chunks_are_forwarded_before_done(self):
        pcm = b"\x00\x00\x01\x00" * 240
        client = _FakeDoubaoClient(
            [
                _message(DoubaoEvent.TTS_SENTENCE_START, {"text": "你好。"}),
                _message(
                    DoubaoEvent.TTS_RESPONSE,
                    msg_type=AUDIO_ONLY_SERVER,
                ),
                _message(
                    DoubaoEvent.SESSION_FINISHED,
                    {"usage": {"text_words": 3}},
                ),
            ]
        )
        client.messages[1].payload = pcm
        ws = _FakeWebSocket()
        config = DoubaoConfig(voice_type="voice", api_key="key", sample_rate=24000)

        await _synthesize_doubao(ws, asyncio.Lock(), client, config, "你好。")
        await asyncio.sleep(0)

        self.assertEqual(client.sent_text, "你好。")
        self.assertTrue(client.finished)
        audio_meta = next(item for item in ws.json_messages if item["type"] == "audio_chunk")
        self.assertEqual(audio_meta["sample_rate"], 24000)
        self.assertEqual(audio_meta["bytes"], len(pcm))
        self.assertEqual(ws.binary_messages, [pcm])
        done = next(item for item in ws.json_messages if item["type"] == "done")
        self.assertEqual(done["usage"], {"text_words": 3})
        self.assertEqual(done["chunks"], 1)
        self.assertEqual(done["log_id"], "log-test-123")
        self.assertAlmostEqual(done["duration"], 0.02)

    async def test_cancelled_event_finishes_without_done(self):
        client = _FakeDoubaoClient(
            [_message(DoubaoEvent.SESSION_CANCELED, {})]
        )
        ws = _FakeWebSocket()
        config = DoubaoConfig(voice_type="voice", api_key="key", sample_rate=24000)

        await _synthesize_doubao(ws, asyncio.Lock(), client, config, "测试")
        types = [item["type"] for item in ws.json_messages]
        self.assertIn("cancelled", types)
        self.assertNotIn("done", types)

    async def test_empty_audio_is_reported_as_error(self):
        client = _FakeDoubaoClient(
            [_message(DoubaoEvent.SESSION_FINISHED, {"usage": {"text_words": 2}})]
        )
        ws = _FakeWebSocket()
        config = DoubaoConfig(voice_type="voice", api_key="key", sample_rate=24000)

        with self.assertRaisesRegex(DoubaoProtocolError, "没有返回音频"):
            await _synthesize_doubao(ws, asyncio.Lock(), client, config, "测试")


class DoubaoPersistenceTest(unittest.IsolatedAsyncioTestCase):
    async def test_pcm_is_saved_as_doubao_library_record(self):
        config = DoubaoConfig(
            voice_type="zh_female_xiaohe_uranus_bigtts",
            api_key="key",
            resource_id="seed-tts-2.0",
            sample_rate=24000,
            context_text="自然交流",
        )
        record = {
            "id": "saved-audio",
            "name": "你好",
            "audio_url": "/api/audio/saved-audio/file",
        }
        with patch(
            "app.api.doubao.storage.save_wav",
            return_value=("saved-audio.wav", 0.5),
        ) as save_wav, patch(
            "app.api.doubao.storage.add_record",
            return_value=record,
        ) as add_record:
            result = await _persist_doubao_audio(
                [b"\x00\x00\x00"],
                24000,
                "你好。",
                config,
            )

        self.assertEqual(result["id"], "saved-audio")
        samples, sample_rate = save_wav.call_args.args
        self.assertEqual(sample_rate, 24000)
        self.assertEqual(len(samples), 2)
        metadata = add_record.call_args.args[2]
        self.assertEqual(metadata["mode"], "doubao")
        self.assertEqual(metadata["speaker"], config.voice_type)
        self.assertEqual(metadata["model"], "seed-tts-2.0")

    async def test_empty_pcm_does_not_create_library_record(self):
        config = DoubaoConfig(voice_type="voice", api_key="key")
        self.assertIsNone(await _persist_doubao_audio([], 24000, "你好", config))


class DoubaoWebSocketRouteTest(unittest.TestCase):
    def setUp(self):
        self.record = {
            "id": "audio-route-test",
            "name": "你好",
            "audio_url": "/api/audio/audio-route-test/file",
        }
        self.persist = AsyncMock(return_value=self.record)
        patcher = patch("app.api.doubao._persist_doubao_audio", new=self.persist)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_route_reuses_connection_for_a_second_generation(self):
        pcm = b"pcm-audio" * 20
        generation_messages = [
            _message(DoubaoEvent.TTS_SENTENCE_START, {"text": "你好。"}),
            _message(DoubaoEvent.TTS_RESPONSE, msg_type=AUDIO_ONLY_SERVER),
            _message(
                DoubaoEvent.SESSION_FINISHED,
                {"usage": {"text_words": 3}},
            ),
        ]
        client = _FakeDoubaoClient(generation_messages + generation_messages)
        client.messages[1].payload = pcm
        client.messages[4].payload = pcm
        client.connect_id = "connect-test"
        config = DoubaoConfig(
            voice_type="voice",
            api_key="session-key",
            sample_rate=24000,
        )
        opens = 0

        async def fake_open(_data, existing=None):
            nonlocal opens
            opens += 1
            return client, config, 123.0, opens > 1

        with patch("app.api.doubao._open_doubao_client", new=fake_open):
            with TestClient(app) as http:
                with http.websocket_connect("/ws/doubao/stream") as ws:
                    for index in range(2):
                        ws.send_json(
                            {
                                "type": "start",
                                "api_key": "session-key",
                                "voice_type": "voice",
                                "resource_id": "seed-tts-2.0",
                                "sample_rate": 24000,
                            }
                        )
                        self.assertEqual(ws.receive_json()["type"], "connecting")
                        ready = ws.receive_json()
                        self.assertEqual(ready["type"], "ready")
                        self.assertEqual(ready["connect_ms"], 123.0)
                        self.assertEqual(ready["connection_reused"], index == 1)
                        self.assertEqual(ready["credential_source"], "session")

                        ws.send_json({"type": "text", "text": "你好。"})
                        processing = ws.receive_json()
                        self.assertEqual(processing["type"], "processing")
                        sentence = ws.receive_json()
                        self.assertEqual(sentence["type"], "sentence_start")
                        audio_meta = ws.receive_json()
                        self.assertEqual(audio_meta["type"], "audio_chunk")
                        self.assertEqual(ws.receive_bytes(), pcm)
                        done = ws.receive_json()
                        self.assertEqual(done["type"], "done")
                        self.assertEqual(done["record"]["id"], self.record["id"])
                        self.assertEqual(done["usage"], {"text_words": 3})
        self.assertEqual(opens, 2)


if __name__ == "__main__":
    unittest.main()
