import tempfile
import unittest
from pathlib import Path

import numpy as np

from app.services import storage


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_audio_dir = storage.AUDIO_DIR
        self.original_index_path = storage.INDEX_PATH
        storage.AUDIO_DIR = Path(self.temp_dir.name)
        storage.INDEX_PATH = storage.AUDIO_DIR / "index.json"

    def tearDown(self):
        storage.AUDIO_DIR = self.original_audio_dir
        storage.INDEX_PATH = self.original_index_path
        self.temp_dir.cleanup()

    def test_record_lifecycle(self):
        wav = np.zeros(2400, dtype=np.float32)
        filename, duration = storage.save_wav(wav, 48000)
        record = storage.add_record(
            filename,
            duration,
            {
                "name": "测试音频",
                "mode": "custom",
                "text": "你好",
                "speaker": "natural_female",
                "language": "Auto",
                "instruct": "",
            },
        )

        self.assertEqual(record["name"], "测试音频")
        self.assertEqual(record["model"], "VoxCPM2")
        self.assertTrue(storage.wav_path(record["id"]).is_file())
        self.assertEqual(storage.list_records("你好")["total"], 1)
        self.assertEqual(storage.list_records(mode="clone")["total"], 0)

        renamed = storage.rename(record["id"], "新名称")
        self.assertEqual(renamed["name"], "新名称")
        self.assertTrue(storage.delete(record["id"]))
        self.assertIsNone(storage.get_record(record["id"]))

    def test_delete_batch_is_single_operation(self):
        records = []
        for index in range(3):
            filename, duration = storage.save_wav(
                np.zeros(240, dtype=np.float32), 48000
            )
            records.append(
                storage.add_record(
                    filename,
                    duration,
                    {"name": f"音频 {index}", "mode": "custom", "text": "文本"},
                )
            )

        deleted = storage.delete_batch([records[0]["id"], records[2]["id"]])
        self.assertEqual(deleted, 2)
        remaining = storage.list_records()["items"]
        self.assertEqual([item["id"] for item in remaining], [records[1]["id"]])

    def test_missing_name_is_extracted_from_text(self):
        filename, duration = storage.save_wav(
            np.zeros(240, dtype=np.float32), 48000
        )
        record = storage.add_record(
            filename,
            duration,
            {
                "mode": "custom",
                "text": "欢迎使用本地语音工作室。后面还有一句。",
            },
        )
        self.assertEqual(record["name"], "欢迎使用本地语音工作室")
if __name__ == "__main__":
    unittest.main()