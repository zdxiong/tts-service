import unittest

from fastapi.testclient import TestClient

from app.main import app


class DocsApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_docs_json_returns_markdown_source(self):
        response = self.client.get("/api/docs")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["title"], "声笺 HTTP / WebSocket 接口文档")
        self.assertIn("## 二、REST 接口", payload["markdown"])
        self.assertEqual(payload["raw_url"], "/api/docs/raw")
        self.assertEqual(payload["swagger_url"], "/docs")
        self.assertGreater(payload["line_count"], 100)

    def test_docs_raw_is_downloadable_markdown(self):
        response = self.client.get("/api/docs/raw")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/markdown"))
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertIn("# 声笺 HTTP / WebSocket 接口文档", response.text)


if __name__ == "__main__":
    unittest.main()
