import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from deploy.service_manager import ServiceController, ServiceManagerError


class ServiceControllerTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.controller = ServiceController(Path(self.temp_dir.name))

    def tearDown(self):
        self.temp_dir.cleanup()

    def status_with(self, *, active, listening, health, installed=True):
        states = {
            "LoadState": "loaded" if installed else "not-found",
            "UnitFileState": "enabled" if installed else "",
            "ActiveState": "active" if active else "inactive",
            "SubState": "running" if active else "dead",
            "MainPID": "4321" if active else "0",
            "ExecMainStartTimestamp": "Tue 2026-11-18 22:00:00 CST",
        }
        with (
            patch.object(self.controller, "_show_unit", return_value=states),
            patch.object(self.controller, "_unit_file_exists", return_value=installed),
            patch.object(self.controller, "_port_listening", return_value=listening),
            patch.object(self.controller, "_health", return_value=health),
            patch.object(
                ServiceController,
                "_manager_show",
                return_value={"ActiveState": "active"},
            ),
        ):
            return self.controller.status()

    def test_running_service(self):
        status = self.status_with(
            active=True,
            listening=True,
            health={"status": "ok"},
        )

        self.assertEqual(status["audio"]["phase"], "running")
        self.assertTrue(status["audio"]["installed"])
        self.assertTrue(status["audio"]["enabled"])
        self.assertTrue(status["audio"]["healthy"])
        self.assertEqual(status["audio"]["pid"], 4321)
        self.assertTrue(status["manager"]["unit_active"])

    def test_external_process_is_not_claimed_as_systemd_service(self):
        status = self.status_with(
            active=False,
            listening=True,
            health={"status": "ok"},
            installed=False,
        )

        self.assertEqual(status["audio"]["phase"], "external")
        self.assertFalse(status["audio"]["installed"])
        self.assertFalse(status["audio"]["active"])

    def test_stopped_and_not_installed_states(self):
        stopped = self.status_with(active=False, listening=False, health=None)
        missing = self.status_with(
            active=False,
            listening=False,
            health=None,
            installed=False,
        )

        self.assertEqual(stopped["audio"]["phase"], "stopped")
        self.assertEqual(missing["audio"]["phase"], "not-installed")

    def test_fixed_script_actions(self):
        status = self.status_with(active=False, listening=False, health=None)
        with (
            patch.object(self.controller, "_run") as run,
            patch.object(self.controller, "status", return_value=status),
        ):
            self.controller.install()
            run.assert_called_once_with(
                ["bash", str(Path(self.temp_dir.name) / "deploy/install_service.sh")],
                timeout=150,
            )

            run.reset_mock()
            self.controller.start()
            run.assert_called_once_with(
                ["bash", str(Path(self.temp_dir.name) / "deploy/start_service.sh")],
                timeout=90,
            )

            run.reset_mock()
            self.controller.stop()
            run.assert_called_once_with(
                [
                    "bash",
                    str(Path(self.temp_dir.name) / "deploy/stop_service.sh"),
                    "--no-block",
                ],
                timeout=20,
            )

            run.reset_mock()
            self.controller.uninstall()
            run.assert_called_once_with(
                ["bash", str(Path(self.temp_dir.name) / "deploy/uninstall_service.sh")],
                timeout=60,
            )

    def test_start_refuses_external_process(self):
        external = self.status_with(active=False, listening=True, health={"status": "ok"})
        with patch.object(self.controller, "status", return_value=external):
            with self.assertRaises(ServiceManagerError) as context:
                self.controller.start()

        self.assertEqual(context.exception.status, 409)
        self.assertIn("systemd 之外", str(context.exception))


if __name__ == "__main__":
    unittest.main()
