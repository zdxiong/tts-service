#!/usr/bin/env python3
"""声笺音频服务的轻量级本机管理端。

管理端独立于 VoxCPM2 主服务运行，因此主服务停止后仍可通过
http://localhost:8011/ 检测、启动、停止和卸载 systemd 服务。
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import socket
import subprocess
import threading
import urllib.error
import urllib.request
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse


DEFAULT_ROOT = Path(__file__).resolve().parent.parent
APPLICATION_NAME = "声笺"
MANAGER_VERSION = "2.0.0"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
SYSTEMD_PROPERTIES = (
    "LoadState",
    "UnitFileState",
    "ActiveState",
    "SubState",
    "MainPID",
    "ExecMainStartTimestamp",
)


try:  # 作为包导入时，与 HTTP 处理层共享同一个异常类型
    from .service_errors import ServiceManagerError
except ImportError:  # systemd 直接执行脚本时
    from service_errors import ServiceManagerError


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class ServiceController:
    """执行固定的 systemctl 与部署脚本，不接收任意 shell 命令。"""

    def __init__(
        self,
        root: Path,
        *,
        unit: str = "voxcpm2.service",
        manager_unit: str = "qwen3-tts-control.service",
        port: int = 8010,
        manager_port: int = 8011,
    ) -> None:
        self.root = Path(root).expanduser().resolve()
        self.unit = unit
        self.manager_unit = manager_unit
        self.port = int(port)
        self.manager_port = int(manager_port)
        self.deploy_dir = self.root / "deploy"
        self._mutation_lock = threading.Lock()

    def _run(self, command: list[str], *, timeout: int = 30) -> subprocess.CompletedProcess[str]:
        try:
            result = subprocess.run(
                command,
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                env={**os.environ, "VOXCPM_ROOT": str(self.root)},
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ServiceManagerError(f"无法执行服务操作：{exc}", 503) from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "服务命令执行失败").strip()
            raise ServiceManagerError(detail[-1200:], 500)
        return result

    def _show_unit(self, unit: str) -> dict[str, str]:
        command = ["systemctl", "show", unit, "--no-pager"]
        for prop in SYSTEMD_PROPERTIES:
            command.extend(["--property", prop])
        result = self._run(command, timeout=10)
        values: dict[str, str] = {}
        for line in result.stdout.splitlines():
            key, separator, value = line.partition("=")
            if separator:
                values[key.strip()] = value.strip()
        return values

    def _unit_file_exists(self) -> bool:
        return Path(f"/etc/systemd/system/{self.unit}").is_file()

    def _port_listening(self) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=0.45):
                return True
        except OSError:
            return False

    def _health(self) -> dict | None:
        url = f"http://127.0.0.1:{self.port}/api/health"
        try:
            with urllib.request.urlopen(url, timeout=1.2) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return payload if isinstance(payload, dict) else None
        except (OSError, ValueError, urllib.error.URLError):
            return None

    @staticmethod
    def _manager_show(manager_unit: str) -> dict[str, str]:
        try:
            result = subprocess.run(
                ["systemctl", "show", manager_unit, "--no-pager", "--property", "ActiveState"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return {}
        values: dict[str, str] = {}
        for line in result.stdout.splitlines():
            key, separator, value = line.partition("=")
            if separator:
                values[key.strip()] = value.strip()
        return values

    def status(self) -> dict:
        unit_data = self._show_unit(self.unit)
        listening = self._port_listening()
        health = self._health() if listening else None
        load_state = unit_data.get("LoadState", "not-found")
        installed = self._unit_file_exists() or load_state != "not-found"
        enabled = unit_data.get("UnitFileState") in {"enabled", "enabled-runtime"}
        active = unit_data.get("ActiveState") == "active"
        process_running = listening or health is not None

        if active and health:
            phase = "running"
        elif active:
            phase = "starting"
        elif process_running:
            phase = "external"
        elif installed:
            phase = "stopped"
        else:
            phase = "not-installed"

        main_pid = unit_data.get("MainPID", "0")
        try:
            main_pid_value = int(main_pid) if int(main_pid) > 0 else None
        except ValueError:
            main_pid_value = None

        manager_state = self._manager_show(self.manager_unit)
        return {
            "manager": {
                "name": "声笺服务管理端",
                "version": MANAGER_VERSION,
                "active": True,
                "pid": os.getpid(),
                "port": self.manager_port,
                "url": f"http://localhost:{self.manager_port}/",
                "unit": self.manager_unit,
                "unit_active": manager_state.get("ActiveState") == "active",
            },
            "audio": {
                "unit": self.unit,
                "installed": installed,
                "enabled": enabled,
                "active": active,
                "phase": phase,
                "state": unit_data.get("ActiveState", "unknown"),
                "substate": unit_data.get("SubState", "unknown"),
                "unit_file_state": unit_data.get("UnitFileState", "unknown"),
                "pid": main_pid_value,
                "started_at": unit_data.get("ExecMainStartTimestamp") or None,
                "port": self.port,
                "port_listening": listening,
                "healthy": health is not None,
                "health": health,
            },
            "paths": {
                "root": str(self.root),
                "service_file": str(Path(f"/etc/systemd/system/{self.unit}")),
                "install_script": str(self.deploy_dir / "install_service.sh"),
                "start_script": str(self.deploy_dir / "start_service.sh"),
                "stop_script": str(self.deploy_dir / "stop_service.sh"),
                "uninstall_script": str(self.deploy_dir / "uninstall_service.sh"),
                "status_script": str(self.deploy_dir / "status_service.sh"),
            },
            "checked_at": _now(),
        }

    def install(self) -> dict:
        with self._mutation_lock:
            self._run(["bash", str(self.deploy_dir / "install_service.sh")], timeout=150)
            return self.status()

    def start(self) -> dict:
        with self._mutation_lock:
            current = self.status()["audio"]
            if not current["installed"]:
                raise ServiceManagerError("服务尚未安装，请先安装服务。", 409)
            if current["phase"] == "external":
                raise ServiceManagerError(
                    f"端口 {self.port} 正被 systemd 之外的进程占用，请先结束该进程。",
                    409,
                )
            self._run(["bash", str(self.deploy_dir / "start_service.sh")], timeout=90)
            return self.status()

    def stop(self) -> dict:
        with self._mutation_lock:
            current = self.status()["audio"]
            if not current["installed"]:
                raise ServiceManagerError("服务尚未安装。", 409)
            if current["phase"] == "external":
                raise ServiceManagerError("检测到 systemd 之外的进程，管理端不会擅自结束它。", 409)
            self._run(
                ["bash", str(self.deploy_dir / "stop_service.sh"), "--no-block"],
                timeout=20,
            )
            return self.status()

    def uninstall(self) -> dict:
        with self._mutation_lock:
            self._run(["bash", str(self.deploy_dir / "uninstall_service.sh")], timeout=60)
            return self.status()


class ServiceRequestHandler(BaseHTTPRequestHandler):
    server_version = "ShengjianServiceManager/2.0"
    protocol_version = "HTTP/1.1"

    @property
    def controller(self) -> ServiceController:
        return self.server.controller  # type: ignore[attr-defined]

    @property
    def registry(self):
        return self.server.registry  # type: ignore[attr-defined]

    @property
    def web_dir(self) -> Path:
        return self.server.web_dir  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[manager] {self.address_string()} {fmt % args}", flush=True)

    def _host_is_allowed(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if host.startswith("["):
            hostname = host[1:].split("]", 1)[0]
        else:
            hostname = host.rsplit(":", 1)[0]
        return hostname in LOCAL_HOSTS

    def _origin_is_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        parsed = urlparse(origin)
        return parsed.scheme in {"http", "https"} and parsed.hostname in LOCAL_HOSTS

    def _common_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        origin = self.headers.get("Origin")
        if origin and self._origin_is_allowed():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Service-Manager")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._common_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, status: int, detail: str) -> None:
        self._send_json(status, {"detail": detail})

    def _authorized_api(self) -> bool:
        if not self._host_is_allowed() or not self._origin_is_allowed():
            self._send_error_json(HTTPStatus.FORBIDDEN, "管理端仅允许本机页面访问。")
            return False
        if self.headers.get("X-Service-Manager") != "1":
            self._send_error_json(HTTPStatus.FORBIDDEN, "缺少服务管理请求标识。")
            return False
        return True

    def _serve_file(self, path: Path, *, content_type: str | None = None) -> None:
        try:
            body = path.read_bytes()
        except OSError:
            self._send_error_json(HTTPStatus.NOT_FOUND, "资源不存在。")
            return
        self.send_response(HTTPStatus.OK)
        self.send_header(
            "Content-Type",
            content_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream",
        )
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if path.suffix.lower() == ".html":
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:",
            )
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, raw_path: str) -> None:
        relative = unquote(raw_path.removeprefix("/static/")).lstrip("/")
        target = (self.web_dir / relative).resolve()
        web_root = self.web_dir.resolve()
        if target != web_root and web_root not in target.parents:
            self._send_error_json(HTTPStatus.FORBIDDEN, "非法资源路径。")
            return
        if not target.is_file():
            self._send_error_json(HTTPStatus.NOT_FOUND, "资源不存在。")
            return
        self._serve_file(target)

    def do_OPTIONS(self) -> None:
        if not self._host_is_allowed() or not self._origin_is_allowed():
            self._send_error_json(HTTPStatus.FORBIDDEN, "管理端仅允许本机页面访问。")
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Content-Length", "0")
        self._common_headers()
        self.end_headers()

    def do_GET(self) -> None:
        raw_path = urlparse(self.path).path
        path = unquote(raw_path)
        if not self._host_is_allowed():
            self._send_error_json(HTTPStatus.FORBIDDEN, "非法 Host。")
            return
        if path in {"/", "/service-control"}:
            self._serve_file(self.web_dir / "service-control.html", content_type="text/html; charset=utf-8")
            return
        if path.startswith("/static/"):
            self._serve_static(path)
            return
        if path == "/api/health":
            if not self._authorized_api():
                return
            self._send_json(HTTPStatus.OK, {"status": "ok", "manager": MANAGER_VERSION})
            return
        if not path.startswith("/api/") or path not in {
            "/api/service/status",
            "/api/services",
            "/api/services/detail",
            "/api/metrics",
            "/api/metrics/history",
            "/api/agent/status",
        } and not path.startswith("/api/services/"):
            self._send_error_json(HTTPStatus.NOT_FOUND, "接口不存在。")
            return
        if not self._authorized_api():
            return
        try:
            if path == "/api/service/status":
                self._send_json(HTTPStatus.OK, self.controller.status())
                return
            if path == "/api/services":
                self._send_json(HTTPStatus.OK, self.registry.dashboard())
                return
            if path == "/api/services/detail":
                values = parse_qs(urlparse(self.path).query)
                service_id = (values.get("service_id") or [""])[0]
                service = self.registry.get_service(service_id)
                if service is None:
                    raise ServiceManagerError("服务不存在。", HTTPStatus.NOT_FOUND)
                self._send_json(HTTPStatus.OK, service)
                return
            if path.startswith("/api/services/"):
                service_id = path.removeprefix("/api/services/")
                service = self.registry.get_service(service_id)
                if service is None:
                    raise ServiceManagerError("服务不存在。", HTTPStatus.NOT_FOUND)
                self._send_json(HTTPStatus.OK, service)
                return
            if path == "/api/metrics":
                self._send_json(HTTPStatus.OK, self.registry.metrics.snapshot())
                return
            if path == "/api/metrics/history":
                values = parse_qs(urlparse(self.path).query)
                try:
                    minutes = int((values.get("minutes") or ["60"])[0])
                    max_points = int((values.get("max_points") or ["720"])[0])
                except ValueError as exc:
                    raise ServiceManagerError("指标历史参数无效。", 400) from exc
                points = self.registry.metrics.history(minutes=minutes, max_points=max_points)
                self._send_json(
                    HTTPStatus.OK,
                    {"points": points, "count": len(points), "minutes": max(1, min(minutes, 180))},
                )
                return
            if path == "/api/agent/status":
                self._send_json(HTTPStatus.OK, self.registry.agent_status())
                return
        except ServiceManagerError as exc:
            self._send_error_json(exc.status, str(exc))
        except Exception as exc:  # noqa: BLE001
            print(f"[manager] GET {path} failed: {exc}", flush=True)
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, "读取本机服务数据失败。")

    def _read_json_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > 64 * 1024:
            raise ServiceManagerError("请求体过大。", 413)
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ServiceManagerError("请求体不是有效 JSON。", 400) from exc
        if not isinstance(payload, dict):
            raise ServiceManagerError("请求体必须是 JSON 对象。", 400)
        return payload

    def do_POST(self) -> None:
        path = unquote(urlparse(self.path).path)
        if not self._authorized_api():
            return
        try:
            body = self._read_json_body()
            actions = {
                "/api/service/install": (self.controller.install, "服务已安装并开启。"),
                "/api/service/start": (self.controller.start, "服务已开启。"),
                "/api/service/stop": (self.controller.stop, "服务已停止；开机自启设置未改变。"),
                "/api/service/uninstall": (
                    self.controller.uninstall,
                    "音频服务已卸载；管理端和音频文件均保留。",
                ),
            }
            old_action = actions.get(path)
            if old_action is not None:
                callback, message = old_action
                status = callback()
                self._send_json(HTTPStatus.OK, {"message": message, "status": status})
                return
            if path == "/api/services/action":
                service_id = str(body.get("service_id") or "")
                action = str(body.get("action") or "")
                if not service_id or not action:
                    raise ServiceManagerError("缺少服务 ID 或操作。", 400)
                self._send_json(HTTPStatus.OK, self.registry.action(service_id, action))
                return
            if path.startswith("/api/services/") and "/actions/" in path:
                service_id, action = path.removeprefix("/api/services/").rsplit("/actions/", 1)
                self._send_json(HTTPStatus.OK, self.registry.action(service_id, action))
                return
            if path == "/api/agent/install":
                self._send_json(HTTPStatus.OK, self.registry.agent_install())
                return
            if path == "/api/agent/uninstall":
                self._send_json(HTTPStatus.OK, self.registry.agent_uninstall())
                return
            if path in {"/api/agent/start", "/api/agent/stop", "/api/agent/restart"}:
                action = path.rsplit("/", 1)[-1]
                self._send_json(HTTPStatus.OK, self.registry.agent_control(action))
                return
            self._send_error_json(HTTPStatus.NOT_FOUND, "接口不存在。")
        except ServiceManagerError as exc:
            self._send_error_json(exc.status, str(exc))
        except Exception as exc:  # noqa: BLE001
            print(f"[manager] action {path} failed: {exc}", flush=True)
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, "服务操作失败。")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="声笺音频服务本机管理端")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="项目根目录")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认仅本机")
    parser.add_argument("--port", type=int, default=8011, help="管理端端口")
    parser.add_argument("--audio-port", type=int, default=8010, help="音频服务端口")
    parser.add_argument("--status", action="store_true", help="输出一次 JSON 状态后退出")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    controller = ServiceController(args.root, port=args.audio_port, manager_port=args.port)
    if args.status:
        print(json.dumps(controller.status(), ensure_ascii=False, indent=2))
        return 0
    try:
        from deploy.service_registry import ServiceRegistry
    except ImportError:
        from service_registry import ServiceRegistry  # type: ignore
    registry = ServiceRegistry(args.root, controller=controller)
    server = ThreadingHTTPServer((args.host, args.port), ServiceRequestHandler)
    server.controller = controller
    server.registry = registry
    server.web_dir = controller.root / "web"
    registry.metrics.start()
    print(
        f"[manager] {APPLICATION_NAME}服务管理端已启动：http://{args.host}:{args.port}",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        registry.metrics.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
