import unittest

from fastapi.testclient import TestClient

from app.main import app


def flatten(nodes):
    for node in nodes:
        yield node
        yield from flatten(node.get("children", []))


class ProjectApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_tree_preserves_project_hierarchy(self):
        response = self.client.get("/api/project/tree")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["project"]["name"], "声笺")
        self.assertTrue(payload["project"]["read_only"])
        self.assertEqual(payload["project"]["root"], "声笺")

        nodes = list(flatten(payload["tree"]["children"]))
        paths = {node["path"] for node in nodes}
        self.assertIn("app/api/project.py", paths)
        self.assertIn("web/js/features/project-files.js", paths)
        self.assertIn("docs/API.md", paths)
        self.assertIn("README.md", paths)

        models = next(node for node in nodes if node["path"] == "models")
        self.assertTrue(models["excluded"])
        self.assertNotIn("children", models)

    def test_file_preview_returns_utf8_source(self):
        response = self.client.get(
            "/api/project/file",
            params={"path": "web/js/app.js"},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["path"], "web/js/app.js")
        self.assertEqual(payload["language"], "JavaScript")
        self.assertIn("initProjectFiles", payload["content"])
        self.assertGreater(payload["line_count"], 10)

    def test_file_preview_rejects_unsafe_paths(self):
        traversal = self.client.get(
            "/api/project/file",
            params={"path": "../etc/passwd"},
        )
        self.assertEqual(traversal.status_code, 400)

        sensitive = self.client.get(
            "/api/project/file",
            params={"path": ".env"},
        )
        self.assertEqual(sensitive.status_code, 403)

        runtime_data = self.client.get(
            "/api/project/file",
            params={"path": "models/VoxCPM2/config.json"},
        )
        self.assertEqual(runtime_data.status_code, 403)


if __name__ == "__main__":
    unittest.main()