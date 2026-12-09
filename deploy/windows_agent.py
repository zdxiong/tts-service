#!/usr/bin/env python3
"""声笺 Windows 本机服务代理。

仅监听 127.0.0.1:8012，通过随机本地令牌鉴权，为 WSL 管理端提供 Windows
服务发现、固定动作控制和系统指标。不接收任意 shell 命令。
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes
import hmac
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

AGENT_VERSION = "1.0.0"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8012
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
ACTION_LABELS = {"start": "启动", "stop": "停止", "restart": "重启"}
STATUS_LABELS = {
    "running": "运行中",
    "starting": "启动中",
    "stopping": "停止中",
    "stopped": "已停止",
    "paused": "已暂停",
    "failed": "异常",
    "unknown": "状态未知",
}
STATUS_TONES = {
    "running": "ok",
    "starting": "pending",
    "stopping": "pending",
    "stopped": "idle",
    "paused": "warning",
    "failed": "error",
    "unknown": "idle",
}
PROTECTED_SERVICES = {
    "appinfo", "appmgmt", "bits", "brokerinfrastructure", "cdpsvc", "cryptsvc",
    "dcomlaunch", "dhcp", "dnscache", "eventlog", "gpsvc", "lanmanserver",
    "lanmanworkstation", "lmhosts", "mpssvc", "netlogon", "nsi", "plugplay",
    "power", "professsvc", "rpcss", "samss", "schedule", "seclogon",
    "securityhealthservice", "sens", "spooler", "sppsvc", "systemeventsbroker",
    "termservice", "trustedinstaller", "userdata", "userdataservice", "windefend",
    "winmgmt", "winsock", "wslservice", "wuauserv",
}


class AgentError(RuntimeError):
    def __init__(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        super().__init__(message)
        self.status = int(status)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _run_fixed(command: list[str], *, timeout: float = 20.0) -> subprocess.CompletedProcess[str]:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            creationflags=flags,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AgentError(f"Windows 固定命令执行失败：{exc}", 503) from exc


def _powershell_json(script: str, *, timeout: float = 15.0) -> object:
    executable = shutil.which("powershell.exe") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    result = _run_fixed(
        [executable, "-NoProfile", "-NonInteractive", "-Command", script],
        timeout=timeout,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "PowerShell 查询失败").strip()
        raise AgentError(detail[-1000:], 500)
    text = (result.stdout or "").lstrip("\ufeff").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise AgentError("Windows 服务清单返回格式异常。", 500) from exc


def _status_fields(status: str) -> tuple[str, str]:
    normalized = status if status in STATUS_LABELS else "unknown"
    return STATUS_LABELS[normalized], STATUS_TONES[normalized]


class WindowsServiceCatalog:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cached_at = 0.0
        self._cached: dict = {"services": [], "summary": {}, "checked_at": _now()}

    @staticmethod
    def _service_status(raw_state: object) -> str:
        state = str(raw_state or "").lower()
        if state == "running":
            return "running"
        if "pending" in state and "start" in state:
            return "starting"
        if "pending" in state and "stop" in state:
            return "stopping"
        if state == "paused":
            return "paused"
        if state == "stopped":
            return "stopped"
        return "unknown"

    @staticmethod
    def _path_is_system(path: str) -> bool:
        lowered = path.strip().lower().rstrip("\\")
        return lowered.startswith("c:\\windows\\") or lowered.startswith("\\systemroot\\")

    @staticmethod
    def _available_actions(status: str, protected: bool) -> list[str]:
        if protected:
            return []
        actions: list[str] = []
        if status in {"stopped", "failed", "unknown"}:
            actions.append("start")
        if status in {"running", "starting", "paused"}:
            actions.append("stop")
        if status in {"running", "starting", "stopped", "paused", "failed"}:
            actions.append("restart")
        return actions

    def _discover_uncached(self) -> dict:
        services_raw = _powershell_json(
            "$items = Get-CimInstance Win32_Service | Select-Object Name,DisplayName,State,StartMode,ProcessId,Description,PathName; "
            "$items | ConvertTo-Json -Compress -Depth 4",
            timeout=18.0,
        )
        processes_raw = _powershell_json(
            "Get-Process | Select-Object Id,WorkingSet64,CPU | ConvertTo-Json -Compress -Depth 3",
            timeout=12.0,
        )
        if isinstance(services_raw, dict):
            services_raw = [services_raw]
        if not isinstance(services_raw, list):
            services_raw = []
        if isinstance(processes_raw, dict):
            processes_raw = [processes_raw]
        process_map: dict[int, dict] = {}
        if isinstance(processes_raw, list):
            for process in processes_raw:
                if not isinstance(process, dict):
                    continue
                try:
                    pid = int(process.get("Id") or 0)
                except (TypeError, ValueError):
                    pid = 0
                if pid:
                    process_map[pid] = process
        services: list[dict] = []
        for item in services_raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("Name") or "").strip()
            if not name:
                continue
            state_text = str(item.get("State") or "")
            status = self._service_status(state_text)
            status_label, status_tone = _status_fields(status)
            start_mode = str(item.get("StartMode") or "")
            path_name = str(item.get("PathName") or "")
            try:
                pid = int(item.get("ProcessId") or 0)
            except (TypeError, ValueError):
                pid = 0
            process = process_map.get(pid, {})
            protected = name.lower() in PROTECTED_SERVICES or self._path_is_system(path_name)
            system_service = self._path_is_system(path_name)
            display_name = str(item.get("DisplayName") or name)
            description = str(item.get("Description") or "").strip()
            if not description:
                description = f"{display_name} · {start_mode or '启动方式未知'}"
            services.append(
                {
                    "id": f"windows:{name}",
                    "name": display_name,
                    "description": description,
                    "platform": "windows",
                    "kind": "windows-service",
                    "subtype": name,
                    "category": "windows-system" if system_service else "windows-local",
                    "group": "Windows 系统服务" if system_service else "Windows 本机服务",
                    "status": status,
                    "status_label": status_label,
                    "status_tone": status_tone,
                    "health": "healthy" if status == "running" else "unknown",
                    "protected": protected,
                    "protected_reason": "Windows 系统服务默认只读；仅允许管理非系统目录中的本机服务。" if protected else None,
                    "available_actions": self._available_actions(status, protected),
                    "ports": [],
                    "endpoints": [],
                    "metrics": {
                        "memory_bytes": int(process.get("WorkingSet64") or 0),
                        "cpu_seconds": float(process.get("CPU") or 0),
                        "pid": pid or None,
                    },
                    "metadata": {
                        "service_name": name,
                        "display_name": display_name,
                        "state": state_text,
                        "start_mode": start_mode,
                        "path": path_name,
                        "pid": pid or None,
                        "self_hosted": not system_service,
                    },
                    "updated_at": _now(),
                }
            )
        services.sort(key=lambda service: (service["protected"], service["name"].lower()))
        running = sum(item["status"] == "running" for item in services)
        return {
            "services": services,
            "summary": {
                "total": len(services),
                "running": running,
                "stopped": sum(item["status"] == "stopped" for item in services),
                "attention": sum(item["status"] in {"failed", "paused", "starting", "stopping"} for item in services),
                "protected": sum(item["protected"] for item in services),
                "managed": sum(bool(item["available_actions"]) for item in services),
            },
            "checked_at": _now(),
        }

    def snapshot(self, *, force: bool = False) -> dict:
        with self._lock:
            if not force and time.monotonic() - self._cached_at < 8.0:
                return self._cached
            payload = self._discover_uncached()
            self._cached = payload
            self._cached_at = time.monotonic()
            return payload

    def find(self, service_id: str) -> dict | None:
        for service in self.snapshot().get("services", []):
            if service.get("id") == service_id:
                return service
        return None

    def action(self, service_id: str, action: str) -> str:
        if action not in ACTION_LABELS:
            raise AgentError("不支持的固定服务操作。", 400)
        service = self.find(service_id)
        if service is None:
            raise AgentError("Windows 服务不存在。", 404)
        if service["protected"]:
            raise AgentError(service.get("protected_reason") or "Windows 系统服务受保护。", 403)
        if action not in service.get("available_actions", []):
            raise AgentError(f"当前状态不支持{ACTION_LABELS[action]}操作。", 409)
        name = service["metadata"]["service_name"]
        sc = shutil.which("sc.exe") or r"C:\Windows\System32\sc.exe"
        if action == "restart":
            _run_fixed([sc, "stop", name], timeout=60.0)
            for _ in range(30):
                time.sleep(0.5)
                current = self.find(service_id)
                if not current or current["status"] == "stopped":
                    break
            result = _run_fixed([sc, "start", name], timeout=60.0)
        else:
            result = _run_fixed([sc, action, name], timeout=60.0)
        if result.returncode not in {0, 1056, 1062}:
            detail = (result.stderr or result.stdout or "Windows 服务操作失败").strip()
            raise AgentError(detail[-1000:], 500)
        self.snapshot(force=True)
        return f"{service['name']}已{ACTION_LABELS[action]}。"


class WindowsMetrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._previous_cpu: tuple[int, int] | None = None
        self._previous_net: tuple[float, int, int] | None = None

    @staticmethod
    def _filetime_value(value: ctypes.Structure) -> int:
        return (int(value.dwHighDateTime) << 32) + int(value.dwLowDateTime)

    def _cpu_percent(self) -> float:
        idle = ctypes.wintypes.FILETIME()
        kernel = ctypes.wintypes.FILETIME()
        user = ctypes.wintypes.FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return 0.0
        idle_value = self._filetime_value(idle)
        total_value = self._filetime_value(kernel) + self._filetime_value(user)
        previous = self._previous_cpu
        self._previous_cpu = (idle_value, total_value)
        if not previous:
            return 0.0
        total_delta = total_value - previous[1]
        idle_delta = idle_value - previous[0]
        if total_delta <= 0:
            return 0.0
        return round(max(0.0, min(100.0, (1 - idle_delta / total_delta) * 100)), 1)

    @staticmethod
    def _memory() -> dict:
        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(MemoryStatus)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return {}
        used = status.ullTotalPhys - status.ullAvailPhys
        return {
            "total_bytes": int(status.ullTotalPhys),
            "available_bytes": int(status.ullAvailPhys),
            "used_bytes": int(used),
            "used_percent": round(used / status.ullTotalPhys * 100, 1) if status.ullTotalPhys else 0.0,
            "page_file_total_bytes": int(status.ullTotalPageFile),
            "page_file_available_bytes": int(status.ullAvailPageFile),
        }

    @staticmethod
    def _disk() -> dict:
        try:
            usage = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
        except OSError:
            return {}
        return {
            "path": os.environ.get("SystemDrive", "C:") + "\\",
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "used_percent": round(usage.used / usage.total * 100, 1) if usage.total else 0.0,
        }

    def _network(self) -> dict:
        try:
            payload = _powershell_json(
                "$s = Get-NetAdapterStatistics; "
                "[pscustomobject]@{ReceivedBytes=($s | Measure-Object ReceivedBytes -Sum).Sum; "
                "SentBytes=($s | Measure-Object SentBytes -Sum).Sum} | ConvertTo-Json -Compress",
                timeout=6.0,
            )
        except AgentError:
            payload = None
        received = int(payload.get("ReceivedBytes") or 0) if isinstance(payload, dict) else 0
        sent = int(payload.get("SentBytes") or 0) if isinstance(payload, dict) else 0
        now = time.monotonic()
        previous = self._previous_net
        self._previous_net = (now, received, sent)
        rx_rate = tx_rate = 0.0
        if previous:
            elapsed = max(0.001, now - previous[0])
            rx_rate = max(0.0, (received - previous[1]) / elapsed)
            tx_rate = max(0.0, (sent - previous[2]) / elapsed)
        return {
            "received_bytes": received,
            "sent_bytes": sent,
            "receive_bytes_per_second": round(rx_rate),
            "send_bytes_per_second": round(tx_rate),
        }

    @staticmethod
    def _gpu() -> dict | None:
        executable = shutil.which("nvidia-smi")
        if not executable:
            return None
        try:
            result = _run_fixed(
                [
                    executable,
                    "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
                    "--format=csv,noheader,nounits",
                ],
                timeout=4.0,
            )
        except AgentError:
            return None
        if result.returncode != 0:
            return None
        devices: list[dict] = []
        for line in result.stdout.splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 6:
                continue
            try:
                devices.append(
                    {
                        "name": parts[0],
                        "utilization_percent": float(parts[1]),
                        "memory_used_bytes": int(float(parts[2])) * 1024**2,
                        "memory_total_bytes": int(float(parts[3])) * 1024**2,
                        "temperature_c": float(parts[4]),
                        "power_watts": float(parts[5]),
                    }
                )
            except ValueError:
                continue
        return {"devices": devices} if devices else None

    def sample(self) -> dict:
        with self._lock:
            uptime = int(ctypes.windll.kernel32.GetTickCount64() // 1000)
            return {
                "cpu_percent": self._cpu_percent(),
                "memory": self._memory(),
                "disk": self._disk(),
                "network": self._network(),
                "gpu": self._gpu(),
                "uptime_seconds": uptime,
                "sampled_at": _now(),
            }


class AgentRuntime:
    def __init__(self, token_file: Path) -> None:
        self.token_file = Path(token_file)
        self.catalog = WindowsServiceCatalog()
        self.metrics = WindowsMetrics()
        self._cache_lock = threading.RLock()
        self._metrics_cached_at = 0.0
        self._metrics_cached: dict | None = None

    def token(self) -> str:
        try:
            return self.token_file.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def metrics_snapshot(self) -> dict:
        with self._cache_lock:
            if self._metrics_cached and time.monotonic() - self._metrics_cached_at < 3.0:
                return self._metrics_cached
            payload = self.metrics.sample()
            self._metrics_cached = payload
            self._metrics_cached_at = time.monotonic()
            return payload

    def status(self) -> dict:
        service_payload = self.catalog.snapshot()
        return {
            "agent": {
                "name": "声笺 Windows 服务代理",
                "version": AGENT_VERSION,
                "platform": "windows",
                "pid": os.getpid(),
                "host": DEFAULT_HOST,
                "port": DEFAULT_PORT,
            },
            "services": service_payload.get("services", []),
            "summary": service_payload.get("summary", {}),
            "metrics": self.metrics_snapshot(),
            "checked_at": _now(),
        }


class AgentRequestHandler(BaseHTTPRequestHandler):
    server_version = "ShengjianWindowsAgent/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def runtime(self) -> AgentRuntime:
        return self.server.runtime  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[windows-agent] {self.address_string()} {fmt % args}", flush=True)

    def _host_is_allowed(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if host.startswith("["):
            hostname = host[1:].split("]", 1)[0]
        else:
            hostname = host.rsplit(":", 1)[0]
        return hostname in LOCAL_HOSTS

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, message: str) -> None:
        self._send_json(status, {"detail": message})

    def _authorized(self) -> bool:
        if not self._host_is_allowed():
            self._error(HTTPStatus.FORBIDDEN, "Windows Agent 仅允许本机访问。")
            return False
        expected = self.runtime.token()
        supplied = self.headers.get("X-Service-Agent-Token", "")
        if not expected or not hmac.compare_digest(expected, supplied):
            self._error(HTTPStatus.FORBIDDEN, "Windows Agent 令牌无效。")
            return False
        return True

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if not self._authorized():
            return
        try:
            if path in {"/api/health", "/api/status", "/api/services"}:
                payload = self.runtime.status()
                if path == "/api/health":
                    payload = {
                        "status": "ok",
                        "agent": payload["agent"],
                        "checked_at": payload["checked_at"],
                    }
                self._send_json(HTTPStatus.OK, payload)
                return
            self._error(HTTPStatus.NOT_FOUND, "接口不存在。")
        except AgentError as exc:
            self._error(exc.status, str(exc))
        except Exception as exc:  # noqa: BLE001
            print(f"[windows-agent] GET failed: {exc}", flush=True)
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "读取 Windows 服务状态失败。")

    def _read_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > 64 * 1024:
            raise AgentError("请求体过大。", 413)
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AgentError("请求体不是有效 JSON。", 400) from exc
        if not isinstance(payload, dict):
            raise AgentError("请求体必须是 JSON 对象。", 400)
        return payload

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if not self._authorized():
            return
        try:
            payload = self._read_body()
            service_id = str(payload.get("service_id") or "")
            action = str(payload.get("action") or "")
            if path.startswith("/api/services/") and "/actions/" in path:
                raw_id, raw_action = path.removeprefix("/api/services/").rsplit("/actions/", 1)
                from urllib.parse import unquote
                service_id = unquote(raw_id)
                action = unquote(raw_action)
            if path not in {"/api/services/action"} and not path.endswith("/actions/start") and not path.endswith("/actions/stop") and not path.endswith("/actions/restart"):
                self._error(HTTPStatus.NOT_FOUND, "接口不存在。")
                return
            if not service_id or not action:
                raise AgentError("缺少服务 ID 或操作。", 400)
            message = self.runtime.catalog.action(service_id, action)
            self._send_json(HTTPStatus.OK, {"message": message, "service_id": service_id, "action": action})
        except AgentError as exc:
            self._error(exc.status, str(exc))
        except Exception as exc:  # noqa: BLE001
            print(f"[windows-agent] POST failed: {exc}", flush=True)
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "Windows 服务操作失败。")


def _setup_log(log_file: str | None) -> None:
    if not log_file:
        return
    try:
        path = Path(log_file).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        stream = path.open("a", encoding="utf-8", buffering=1)
        sys.stdout = stream
        sys.stderr = stream
    except OSError:
        pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="声笺 Windows 本机服务代理")
    parser.add_argument("--host", default=DEFAULT_HOST, help="仅支持回环地址")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="监听端口")
    parser.add_argument("--token-file", type=Path, required=True, help="本地令牌文件")
    parser.add_argument("--log-file", default=None, help="日志文件")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.host not in {"127.0.0.1", "localhost"}:
        raise SystemExit("Agent 必须监听 127.0.0.1 或 localhost。")
    _setup_log(args.log_file)
    token = args.token_file.expanduser().read_text(encoding="utf-8").strip()
    if len(token) < 16:
        raise SystemExit("Agent 令牌文件不存在或长度不足。")
    server = ThreadingHTTPServer((args.host, args.port), AgentRequestHandler)
    server.daemon_threads = True
    server.runtime = AgentRuntime(args.token_file)  # type: ignore[attr-defined]
    print(f"[windows-agent] listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
