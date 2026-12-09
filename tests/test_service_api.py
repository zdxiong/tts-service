import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


class ServiceProxyApiTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, client=("127.0.0.1", 50000))
        self.headers = {"X-Service-Manager": "1"}

    def test_status_is_proxied_for_local_request(self):
        payload = {"audio": {"phase": "running"}, "manager": {"active": True}}
        with patch("app.api.service._manager_request", return_value=payload) as request:
            response = self.client.get("/api/service/status", headers=self.headers)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), payload)
        request.assert_called_once_with("GET", "/api/service/status", timeout=15)

    def test_manager_header_is_required(self):
        response = self.client.get("/api/service/status")

        self.assertEqual(response.status_code, 403)
        self.assertIn("请求标识", response.json()["detail"])

    def test_non_loopback_client_cannot_manage_service(self):
        remote = TestClient(app, client=("192.168.1.50", 50000))
        response = remote.get("/api/service/status", headers=self.headers)

        self.assertEqual(response.status_code, 403)
        self.assertIn("仅允许本机", response.json()["detail"])

    def test_stop_is_accepted_before_background_action(self):
        with patch("app.api.service._manager_request", return_value={}) as request:
            response = self.client.post("/api/service/stop", headers=self.headers)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["accepted"])
        request.assert_called_once_with("POST", "/api/service/stop")

    def test_start_waits_for_manager_result(self):
        payload = {"message": "服务已开启。", "status": {"audio": {"phase": "running"}}}
        with patch("app.api.service._manager_request", return_value=payload) as request:
            response = self.client.post("/api/service/start", headers=self.headers)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), payload)
        request.assert_called_once_with("POST", "/api/service/start", timeout=120)

    def test_services_dashboard_is_proxied(self):
        payload = {"services": [], "summary": {"total": 0}}
        with patch("app.api.service._manager_request", return_value=payload) as request:
            response = self.client.get("/api/services", headers=self.headers)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), payload)
        request.assert_called_once_with("GET", "/api/services", timeout=30)

    def test_service_detail_encodes_service_id(self):
        payload = {"id": "compose:docker/api"}
        with patch("app.api.service._manager_request", return_value=payload) as request:
            response = self.client.get(
                "/api/services/detail",
                params={"service_id": "compose:docker/api"},
                headers=self.headers,
            )

        self.assertEqual(response.status_code, 200)
        request.assert_called_once_with(
            "GET",
            "/api/services/detail?service_id=compose%3Adocker%2Fapi",
            timeout=30,
        )

    def test_generic_service_action_is_proxied(self):
        payload = {"message": "已重启"}
        with patch("app.api.service._manager_request", return_value=payload) as request:
            response = self.client.post(
                "/api/services/action",
                json={"service_id": "docker:redis", "action": "restart"},
                headers=self.headers,
            )

        self.assertEqual(response.status_code, 200)
        request.assert_called_once_with(
            "POST",
            "/api/services/action",
            json_body={"service_id": "docker:redis", "action": "restart"},
            timeout=180,
        )

    def test_invalid_generic_action_is_rejected_before_proxy(self):
        with patch("app.api.service._manager_request") as request:
            response = self.client.post(
                "/api/services/action",
                json={"service_id": "docker:redis", "action": "delete"},
                headers=self.headers,
            )

        self.assertEqual(response.status_code, 400)
        request.assert_not_called()

    def test_agent_install_is_proxied(self):
        payload = {"message": "installed"}
        with patch("app.api.service._manager_request", return_value=payload) as request:
            response = self.client.post("/api/agent/install", headers=self.headers)

        self.assertEqual(response.status_code, 200)
        request.assert_called_once_with("POST", "/api/agent/install", timeout=300)

    def test_metrics_history_limits_query(self):
        payload = {"points": [], "count": 0}
        with patch("app.api.service._manager_request", return_value=payload) as request:
            response = self.client.get(
                "/api/services/metrics/history?minutes=999&max_points=9999",
                headers=self.headers,
            )

        self.assertEqual(response.status_code, 200)
        request.assert_called_once_with(
            "GET",
            "/api/metrics/history?minutes=180&max_points=720",
            timeout=15,
        )


if __name__ == "__main__":
    unittest.main()
