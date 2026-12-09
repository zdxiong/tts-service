import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from deploy.metrics import MetricsSampler, parse_byte_size
from deploy.service_registry import (
    ComposeAdapter,
    DockerAdapter,
    ServiceRegistry,
    _extract_ports,
)
from deploy.service_manager import ServiceManagerError


class FakeAdapter:
    def __init__(self, services):
        self.services = services
        self.actions = []

    def discover(self, *_args, **_kwargs):
        return self.services, {
            "id": "fake",
            "label": "Fake",
            "status": "ok",
            "count": len(self.services),
            "error": None,
        }

    def action(self, service, action):
        self.actions.append((service["id"], action))
        return f"{action} ok"


def service_record(service_id="systemd:test.service", *, protected=False, actions=None):
    return {
        "id": service_id,
        "name": "测试服务",
        "description": "测试",
        "platform": "wsl",
        "kind": "systemd",
        "category": "systemd",
        "group": "测试",
        "status": "running",
        "status_label": "运行中",
        "status_tone": "ok",
        "protected": protected,
        "protected_reason": "只读" if protected else None,
        "available_actions": actions if actions is not None else ["stop", "restart"],
        "metrics": {},
        "metadata": {},
        "ports": [],
        "endpoints": [],
    }


class ServiceRegistryTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.metrics = MetricsSampler(Path(self.temp_dir.name))
        self.systemd = FakeAdapter([service_record()])
        self.compose = FakeAdapter([])
        self.docker = FakeAdapter([])
        self.registry = ServiceRegistry(
            Path(self.temp_dir.name),
            metrics=self.metrics,
            systemd_adapter=self.systemd,
            compose_adapter=self.compose,
            docker_adapter=self.docker,
        )
        self.registry.windows.status = Mock(
            return_value={"online": False, "installed": False, "services": [], "error": "offline"}
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_dashboard_combines_services_and_metrics(self):
        dashboard = self.registry.dashboard(force=True)

        self.assertEqual(dashboard["summary"]["total"], 1)
        self.assertEqual(dashboard["services"][0]["id"], "systemd:test.service")
        self.assertEqual(dashboard["agent"]["error"], "offline")
        self.assertIn("sources", dashboard)

    def test_fixed_action_uses_registered_adapter(self):
        result = self.registry.action("systemd:test.service", "restart")

        self.assertEqual(self.systemd.actions, [("systemd:test.service", "restart")])
        self.assertEqual(result["message"], "restart ok")

    def test_protected_service_rejects_action(self):
        self.systemd.services = [service_record(protected=True, actions=[])]
        self.registry.dashboard(force=True)

        with self.assertRaises(ServiceManagerError) as context:
            self.registry.action("systemd:test.service", "stop")

        self.assertEqual(context.exception.status, 403)
        self.assertEqual(self.systemd.actions, [])

    def test_unknown_and_invalid_actions(self):
        with self.assertRaises(ServiceManagerError):
            self.registry.action("missing:id", "start")
        with self.assertRaises(ServiceManagerError):
            self.registry.action("systemd:test.service", "delete")


class ComposeAdapterTest(unittest.TestCase):
    def test_discovers_group_and_children(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_dir = Path(temp_dir) / "docker"
            project_dir.mkdir()
            compose_file = project_dir / "docker-compose.yaml"
            compose_file.write_text("services: {}\n", encoding="utf-8")
            adapter = ComposeAdapter(compose_file)
            output = json.dumps(
                [
                    {
                        "Name": "docker-api-1",
                        "Service": "api",
                        "State": "running",
                        "Health": "healthy",
                        "Publishers": [{"PublishedPort": 5003}],
                    },
                    {
                        "Name": "docker-init-1",
                        "Service": "init_permissions",
                        "State": "exited",
                        "ExitCode": 0,
                    },
                ]
            )
            completed = subprocess.CompletedProcess(["docker"], 0, output, "")
            with patch.object(adapter, "_compose", return_value=completed):
                services, source = adapter.discover(
                    {"docker-api-1": {"cpu_percent": 1.5, "memory_used_bytes": 2048}}
                )

        self.assertEqual(source["status"], "ok")
        self.assertEqual(services[0]["id"], "compose:docker")
        self.assertEqual(services[0]["status"], "partial")
        self.assertEqual(services[0]["metrics"]["containers_total"], 2)
        api = next(item for item in services if item["id"].endswith("/api"))
        self.assertEqual(api["status"], "running")
        self.assertEqual(api["ports"], [5003])
        self.assertEqual(api["metrics"]["cpu_percent"], 1.5)

    def test_groups_without_containers_are_stopped(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            compose_file = Path(temp_dir) / "docker-compose.yaml"
            compose_file.write_text("services: {}\n", encoding="utf-8")
            adapter = ComposeAdapter(compose_file)
            completed = subprocess.CompletedProcess(["docker"], 0, "", "")
            with patch.object(adapter, "_compose", return_value=completed):
                services, _ = adapter.discover({})
        self.assertEqual(services[0]["status"], "stopped")


class DockerAdapterTest(unittest.TestCase):
    def test_excludes_compose_containers_and_parses_ports(self):
        row = json.dumps(
            {
                "ID": "abc",
                "Names": "redis",
                "Image": "redis:7",
                "State": "running",
                "Status": "Up 2 hours",
                "Ports": "0.0.0.0:6379->6379/tcp",
                "Labels": "owner=local",
            }
        )
        compose_row = json.dumps(
            {
                "ID": "def",
                "Names": "docker-api-1",
                "Image": "langgenius/dify-api",
                "State": "running",
                "Labels": "com.docker.compose.project=docker",
            }
        )
        completed = subprocess.CompletedProcess(["docker"], 0, f"{row}\n{compose_row}\n", "")
        adapter = DockerAdapter()
        with patch("deploy.service_registry._run", return_value=completed):
            services, source = adapter.discover({"redis": {"cpu_percent": 0.4}})

        self.assertEqual(source["count"], 1)
        self.assertEqual(services[0]["id"], "docker:redis")
        self.assertEqual(services[0]["ports"], [6379])
        self.assertEqual(services[0]["metrics"]["cpu_percent"], 0.4)

    def test_port_parser_supports_ipv4_ipv6_and_deduplicates(self):
        ports = _extract_ports(
            "0.0.0.0:80->80/tcp, [::]:80->80/tcp, 127.0.0.1:5003->5003/tcp"
        )
        self.assertEqual(ports, [80, 5003])


class MetricsHelpersTest(unittest.TestCase):
    def test_parse_docker_byte_units(self):
        self.assertEqual(parse_byte_size("1 KiB"), 1024)
        self.assertEqual(parse_byte_size("1.5MiB"), 1572864)
        self.assertEqual(parse_byte_size("2GB"), 2_000_000_000)
        self.assertEqual(parse_byte_size("bad"), 0)


if __name__ == "__main__":
    unittest.main()
