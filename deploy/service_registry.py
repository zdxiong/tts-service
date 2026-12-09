#!/usr/bin/env python3
"""WSL 与 Windows 本地服务发现、控制与指标汇总。

所有命令都由后端根据已发现的服务 ID 生成，HTTP 请求不能传入任意命令。
受保护服务只展示状态，拒绝启动、停止、重启等变更操作。
"""
from __future__ import annotations

import copy
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from http import HTTPStatus
from pathlib import Path

try:
    from .service_errors import ServiceManagerError
    from .service_manager import ServiceController
except ImportError:  # 兼容 systemd 直接执行 deploy/service_manager.py
    from service_errors import ServiceManagerError  # type: ignore
    from service_manager import ServiceController  # type: ignore

try:
    from deploy.metrics import MetricsSampler
except ImportError:  # 兼容直接从 deploy 目录执行模块的场景
    from metrics import MetricsSampler  # type: ignore


APPLICATION_NAME = "声笺"
DIFY_COMPOSE_PATH = Path(
    os.environ.get(
        "SHENGJIAN_DIFY_COMPOSE",
        "/home/xiongzhendong/work/dify/docker/docker-compose.yaml",
    )
).expanduser()
WINDOWS_AGENT_PORT = 8012
WINDOWS_AGENT_TASK = "Shengjian Windows Service Agent"
WINDOWS_AGENT_TOKEN = Path(
    os.environ.get(
        "SHENGJIAN_AGENT_TOKEN_FILE",
        "/mnt/c/ProgramData/Shengjian/agent.token",
    )
)
POWERSHELL = Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
SCHTASKS = Path("/mnt/c/Windows/System32/schtasks.exe")
WINDOWS_AGENT_SCRIPT = Path(__file__).resolve().parent / "windows_agent.py"
WINDOWS_AGENT_INSTALL_SCRIPT = Path(__file__).resolve().parent / "windows_agent_install.ps1"
WINDOWS_AGENT_CONTROL_SCRIPT = Path(__file__).resolve().parent / "windows_agent_control.ps1"
WINDOWS_AGENT_UNINSTALL_SCRIPT = Path(__file__).resolve().parent / "windows_agent_uninstall.ps1"

SYSTEMD_KNOWN_UNITS = {"voxcpm2.service", "qwen3-tts-control.service", "docker.service", "containerd.service"}
SYSTEMD_PROTECTED_UNITS = {"qwen3-tts-control.service", "docker.service", "containerd.service"}
WINDOWS_PROTECTED_SERVICES = {
    "appinfo", "appmgmt", "bits", "brokerinfrastructure", "cdpsvc", "cryptsvc",
    "dcomlaunch", "dhcp", "dnscache", "eventlog", "gpsvc", "lanmanserver",
    "lanmanworkstation", "lmhosts", "mpssvc", "netlogon", "nsi", "plugplay",
    "power", "professsvc", "rpcss", "samss", "schedule", "seclogon",
    "securityhealthservice", "sens", "spooler", "sppsvc", "systemeventsbroker",
    "termservice", "trustedinstaller", "userdata", "userdataservice", "windefend",
    "winmgmt", "winsock", "wslservice", "wuauserv",
}
ACTION_LABELS = {
    "start": "启动",
    "stop": "停止",
    "restart": "重启",
    "install": "安装",
    "uninstall": "卸载",
}
STATUS_LABELS = {
    "running": "运行中",
    "starting": "启动中",
    "stopping": "停止中",
    "partial": "部分运行",
    "stopped": "已停止",
    "paused": "已暂停",
    "failed": "异常",
    "unknown": "状态未知",
    "not-installed": "未安装",
}
STATUS_TONES = {
    "running": "ok",
    "starting": "pending",
    "stopping": "pending",
    "partial": "warning",
    "stopped": "idle",
    "paused": "warning",
    "failed": "error",
    "unknown": "idle",
    "not-installed": "idle",
}
_PORT_RE = re.compile(r"(?:0\.0\.0\.0|127\.0\.0\.1|\[::\]|::):(\d+)->")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _int(value: object, default: int = 0) -> int:
    try:
        text = str(value).strip()
        if not text or text in {"[not set]", "n/a", "N/A"}:
            return default
        return int(float(text))
    except (TypeError, ValueError):
        return default


def _status_fields(status: str) -> tuple[str, str]:
    normalized = status if status in STATUS_LABELS else "unknown"
    return STATUS_LABELS[normalized], STATUS_TONES[normalized]


def _action_list(
    *,
    status: str,
    protected: bool,
    installed: bool = True,
    installable: bool = False,
) -> list[str]:
    if protected:
        return []
    if not installed:
        return ["install"] if installable else []
    actions: list[str] = []
    if status in {"stopped", "failed", "not-installed", "unknown"}:
        actions.append("start")
    if status in {"running", "starting", "partial", "paused"}:
        actions.append("stop")
    if status in {"running", "starting", "partial", "paused", "stopped", "failed"}:
        actions.append("restart")
    if installable:
        actions.extend(["install", "uninstall"])
    return list(dict.fromkeys(actions))


def _summary(services: list[dict]) -> dict:
    def counts(items: list[dict]) -> dict:
        return {
            "total": len(items),
            "running": sum(item.get("status") == "running" for item in items),
            "stopped": sum(item.get("status") in {"stopped", "not-installed"} for item in items),
            "attention": sum(item.get("status") in {"partial", "failed", "paused"} for item in items),
            "protected": sum(bool(item.get("protected")) for item in items),
        }

    return {
        **counts(services),
        "by_platform": {
            "wsl": counts([item for item in services if item.get("platform") == "wsl"]),
            "windows": counts([item for item in services if item.get("platform") == "windows"]),
        },
        "by_kind": {
            kind: sum(item.get("kind") == kind for item in services)
            for kind in ("systemd", "compose", "container", "windows-service")
        },
    }


def _endpoint_from_port(port: int, *, scheme: str = "http") -> str:
    return f"{scheme}://localhost:{port}"


def _extract_ports(text: object) -> list[int]:
    ports: set[int] = set()
    for match in _PORT_RE.finditer(str(text or "")):
        try:
            value = int(match.group(1))
        except ValueError:
            continue
        if 0 < value <= 65535:
            ports.add(value)
    return sorted(ports)


def _run(
    command: list[str],
    *,
    cwd: Path | None = None,
    timeout: float = 15.0,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
            env={**os.environ, **(env or {})},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ServiceManagerError(f"无法执行固定服务命令：{exc}", 503) from exc


class SystemdAdapter:
    def __init__(self, root: Path, controller: ServiceController) -> None:
        self.root = root
        self.controller = controller

    def _units(self) -> list[str]:
        units = set(SYSTEMD_KNOWN_UNITS)
        unit_dir = Path("/etc/systemd/system")
        try:
            for path in unit_dir.glob("*.service"):
                if path.name and not path.name.startswith(".") and not path.is_symlink():
                    units.add(path.name)
        except OSError:
            pass
        extra = os.environ.get("SHENGJIAN_EXTRA_SYSTEMD_UNITS", "")
        units.update(item.strip() for item in extra.split(",") if item.strip())
        return sorted(units)

    @staticmethod
    def _show_unit(unit: str) -> dict[str, str]:
        properties = (
            "LoadState", "UnitFileState", "ActiveState", "SubState", "MainPID",
            "ExecMainStartTimestamp", "ExecMainStartTimestampMonotonic",
            "Description", "FragmentPath", "MemoryCurrent", "TasksCurrent",
            "CPUUsageNSec",
        )
        command = ["systemctl", "show", unit, "--no-pager"]
        for prop in properties:
            command.extend(["--property", prop])
        result = _run(command, timeout=8.0)
        values: dict[str, str] = {}
        for line in result.stdout.splitlines():
            key, separator, value = line.partition("=")
            if separator:
                values[key.strip()] = value.strip()
        return values

    @staticmethod
    def _uptime_seconds(show: dict[str, str]) -> int:
        started_us = _int(show.get("ExecMainStartTimestampMonotonic"))
        if started_us <= 0:
            return 0
        try:
            current_us = int(float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0]) * 1_000_000)
        except (OSError, ValueError, IndexError):
            return 0
        return max(0, (current_us - started_us) // 1_000_000)

    def _service(self, unit: str, audio_status: dict | None) -> dict:
        show = self._show_unit(unit)
        load_state = show.get("LoadState", "not-found")
        installed = load_state != "not-found"
        active_state = show.get("ActiveState", "unknown")
        sub_state = show.get("SubState", "unknown")
        if active_state == "active" and sub_state in {"running", "listening"}:
            status = "running"
        elif active_state == "activating":
            status = "starting"
        elif active_state == "deactivating":
            status = "stopping"
        elif active_state == "failed":
            status = "failed"
        elif installed:
            status = "stopped"
        else:
            status = "not-installed"

        protected = unit in SYSTEMD_PROTECTED_UNITS
        is_audio = unit == self.controller.unit
        is_manager = unit == self.controller.manager_unit
        ports: list[int] = []
        health: dict | None = None
        if is_audio and audio_status:
            status = audio_status.get("phase") if audio_status.get("phase") in STATUS_LABELS else status
            ports = [self.controller.port] if audio_status.get("port_listening") else []
            health = audio_status.get("health")
        description = show.get("Description") or unit
        if is_audio:
            name = "声笺 VoxCPM2 语音服务"
            category = "audio"
            group = "声笺"
            description = "VoxCPM2 模型推理、流式语音与音频入库主服务"
        elif is_manager:
            name = "声笺本机管理端"
            category = "manager"
            group = "声笺"
            description = "独立运行的服务目录、监控与控制代理"
        elif unit in {"docker.service", "containerd.service"}:
            name = "Docker 容器引擎" if unit == "docker.service" else "containerd 容器运行时"
            category = "runtime"
            group = "系统运行时"
        else:
            name = description
            category = "systemd"
            group = "WSL systemd"
        label, tone = _status_fields(status)
        pid = _int(show.get("MainPID")) or None
        return {
            "id": f"systemd:{unit}",
            "name": name,
            "description": description,
            "platform": "wsl",
            "kind": "systemd",
            "subtype": unit,
            "category": category,
            "group": group,
            "status": status,
            "status_label": label,
            "status_tone": tone,
            "health": "healthy" if health else ("unknown" if not is_audio else "unhealthy"),
            "protected": protected,
            "protected_reason": "管理端自身和容器引擎由系统保护，只允许查看状态。" if protected else None,
            "available_actions": _action_list(
                status=status,
                protected=protected,
                installed=installed,
                installable=is_audio,
            ),
            "ports": ports,
            "endpoints": [
                {"label": "语音工作台", "url": _endpoint_from_port(port)}
                for port in ports
            ],
            "metrics": {
                "memory_bytes": _int(show.get("MemoryCurrent")),
                "cpu_time_ns": _int(show.get("CPUUsageNSec")),
                "tasks": _int(show.get("TasksCurrent")),
                "uptime_seconds": self._uptime_seconds(show),
                "pid": pid,
            },
            "metadata": {
                "unit": unit,
                "load_state": load_state,
                "active_state": active_state,
                "sub_state": sub_state,
                "unit_file_state": show.get("UnitFileState", "unknown"),
                "fragment_path": show.get("FragmentPath", ""),
                "started_at": show.get("ExecMainStartTimestamp", ""),
                "pid": pid,
            },
            "updated_at": _now(),
        }

    def discover(self) -> tuple[list[dict], dict]:
        try:
            audio_status = self.controller.status().get("audio")
        except ServiceManagerError:
            audio_status = None
        services: list[dict] = []
        errors: list[str] = []
        for unit in self._units():
            try:
                service = self._service(unit, audio_status)
            except ServiceManagerError as exc:
                errors.append(f"{unit}: {exc}")
                continue
            if service["status"] == "not-installed" and unit not in SYSTEMD_KNOWN_UNITS:
                continue
            services.append(service)
        return services, {
            "id": "systemd",
            "label": "WSL systemd",
            "status": "partial" if errors else "ok",
            "count": len(services),
            "error": "；".join(errors)[:800] or None,
        }

    def action(self, service: dict, action: str) -> str:
        if service["protected"]:
            raise ServiceManagerError(service.get("protected_reason") or "该服务受保护。", 403)
        if action not in service["available_actions"]:
            raise ServiceManagerError(f"当前状态不支持{ACTION_LABELS.get(action, action)}操作。", 409)
        if action == "install":
            self.controller.install()
            return "服务已安装并开启。"
        if action == "uninstall":
            self.controller.uninstall()
            return "音频服务已卸载；管理端和音频文件均保留。"
        unit = service["metadata"]["unit"]
        result = _run(["systemctl", action, unit], timeout=90.0)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "systemctl 操作失败").strip()
            raise ServiceManagerError(detail[-1200:], 500)
        return f"{service['name']}已{ACTION_LABELS[action]}。"


class ComposeAdapter:
    def __init__(self, compose_path: Path = DIFY_COMPOSE_PATH) -> None:
        self.compose_path = Path(compose_path).expanduser()
        self.project_name = self.compose_path.parent.name
        self.project_id = f"compose:{self.project_name}"

    def _compose(self, args: list[str], *, timeout: float = 20.0) -> subprocess.CompletedProcess[str]:
        return _run(
            ["docker", "compose", "-f", str(self.compose_path), *args],
            cwd=self.compose_path.parent,
            timeout=timeout,
        )

    @staticmethod
    def _parse_json_lines(text: str) -> list[dict]:
        stripped = text.strip()
        if not stripped:
            return []
        if stripped.startswith("["):
            try:
                payload = json.loads(stripped)
                return [item for item in payload if isinstance(item, dict)] if isinstance(payload, list) else []
            except json.JSONDecodeError:
                return []
        items: list[dict] = []
        for line in stripped.splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                items.append(item)
        return items

    @staticmethod
    def _container_status(item: dict) -> str:
        state = str(item.get("State") or "").lower()
        health = str(item.get("Health") or "").lower()
        if state == "running":
            return "failed" if health == "unhealthy" else "running"
        if state in {"restarting", "starting"}:
            return "starting"
        if state in {"stopping"}:
            return "stopping"
        if state in {"paused"}:
            return "paused"
        if state in {"exited", "dead", "stopped", "created"}:
            return "stopped"
        return "unknown"

    def discover(self, container_metrics: dict | None = None) -> tuple[list[dict], dict]:
        if not self.compose_path.is_file():
            return [], {
                "id": "compose",
                "label": "Docker Compose",
                "status": "unavailable",
                "count": 0,
                "error": f"未找到编排文件：{self.compose_path}",
            }
        result = self._compose(["ps", "--all", "--format", "json"], timeout=20.0)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "Docker Compose 读取失败").strip()
            return [], {
                "id": "compose",
                "label": "Docker Compose",
                "status": "error",
                "count": 0,
                "error": detail[-800:],
            }
        items = self._parse_json_lines(result.stdout)
        metrics_map = container_metrics or {}
        children: list[dict] = []
        all_ports: set[int] = set()
        running = 0
        for item in items:
            service_name = str(item.get("Service") or item.get("Name") or "unknown")
            container_name = str(item.get("Name") or service_name)
            status = self._container_status(item)
            running += status == "running"
            label, tone = _status_fields(status)
            ports: set[int] = set()
            publishers = item.get("Publishers") or []
            if isinstance(publishers, list):
                for publisher in publishers:
                    if not isinstance(publisher, dict):
                        continue
                    published = _int(publisher.get("PublishedPort"))
                    if 0 < published <= 65535:
                        ports.add(published)
            ports.update(_extract_ports(item.get("Ports")))
            all_ports.update(ports)
            metrics = copy.deepcopy(metrics_map.get(container_name, {}))
            children.append(
                {
                    "id": f"{self.project_id}/{service_name}",
                    "name": service_name,
                    "description": f"{container_name} · {item.get('Image') or 'Dify 组件'}",
                    "platform": "wsl",
                    "kind": "compose",
                    "subtype": service_name,
                    "category": "dify",
                    "group": "Dify",
                    "status": status,
                    "status_label": label,
                    "status_tone": tone,
                    "health": "healthy" if str(item.get("Health") or "").lower() == "healthy" else "unknown",
                    "protected": False,
                    "protected_reason": None,
                    "available_actions": _action_list(status=status, protected=False),
                    "ports": sorted(ports),
                    "endpoints": [
                        {"label": f"端口 {port}", "url": _endpoint_from_port(port)}
                        for port in sorted(ports)
                    ],
                    "metrics": metrics,
                    "metadata": {
                        "project": self.project_name,
                        "service": service_name,
                        "container": container_name,
                        "state": item.get("State", ""),
                        "health": item.get("Health", ""),
                        "exit_code": item.get("ExitCode"),
                        "image": item.get("Image", ""),
                    },
                    "updated_at": _now(),
                }
            )
        if not items:
            group_status = "stopped"
        elif running == len(items):
            group_status = "running"
        elif running:
            group_status = "partial"
        else:
            group_status = "stopped"
        group_label, group_tone = _status_fields(group_status)
        aggregate: dict[str, float] = {}
        for child in children:
            for key in ("cpu_percent", "memory_used_bytes", "memory_limit_bytes"):
                aggregate[key] = aggregate.get(key, 0) + float(child["metrics"].get(key) or 0)
        group = {
            "id": self.project_id,
            "name": "Dify 本地服务",
            "description": f"Docker Compose 编排，共 {len(children)} 个组件",
            "platform": "wsl",
            "kind": "compose",
            "subtype": self.project_name,
            "category": "dify",
            "group": "Dify",
            "status": group_status,
            "status_label": group_label,
            "status_tone": group_tone,
            "health": "healthy" if group_status == "running" else "unknown",
            "protected": False,
            "protected_reason": None,
            "available_actions": _action_list(status=group_status, protected=False),
            "ports": sorted(all_ports),
            "endpoints": [
                {"label": f"端口 {port}", "url": _endpoint_from_port(port)}
                for port in sorted(all_ports)
            ],
            "metrics": {
                **aggregate,
                "containers_running": running,
                "containers_total": len(children),
            },
            "metadata": {
                "project": self.project_name,
                "compose_file": str(self.compose_path),
                "children": [child["id"] for child in children],
            },
            "updated_at": _now(),
        }
        return [group, *children], {
            "id": "compose",
            "label": "Docker Compose",
            "status": "ok",
            "count": len(children),
            "error": None,
        }

    def action(self, service: dict, action: str) -> str:
        if action not in service["available_actions"]:
            raise ServiceManagerError(f"当前状态不支持{ACTION_LABELS.get(action, action)}操作。", 409)
        if service["id"] == self.project_id:
            command = [action]
        else:
            command = [action, service["metadata"]["service"]]
        result = self._compose(command, timeout=120.0)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "Docker Compose 操作失败").strip()
            raise ServiceManagerError(detail[-1200:], 500)
        return f"{service['name']}已{ACTION_LABELS[action]}。"


class DockerAdapter:
    @staticmethod
    def _parse_labels(raw: object) -> dict[str, str]:
        labels: dict[str, str] = {}
        for item in str(raw or "").split(","):
            key, separator, value = item.partition("=")
            if separator:
                labels[key.strip()] = value.strip()
        return labels

    def discover(self, container_metrics: dict | None = None) -> tuple[list[dict], dict]:
        result = _run(
            ["docker", "ps", "-a", "--no-trunc", "--format", "{{json .}}"],
            timeout=15.0,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "Docker 容器读取失败").strip()
            return [], {
                "id": "docker",
                "label": "Docker 容器",
                "status": "error",
                "count": 0,
                "error": detail[-800:],
            }
        metrics_map = container_metrics or {}
        services: list[dict] = []
        for line in result.stdout.splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            labels = self._parse_labels(item.get("Labels"))
            if "com.docker.compose.project" in labels:
                continue
            name = str(item.get("Names") or item.get("Name") or "").strip()
            if not name:
                continue
            state = str(item.get("State") or "").lower()
            if state == "running":
                status = "running"
            elif state in {"restarting", "starting"}:
                status = "starting"
            elif state in {"paused"}:
                status = "paused"
            elif state in {"exited", "dead", "created", "stopped"}:
                status = "stopped"
            else:
                status = "unknown"
            label, tone = _status_fields(status)
            ports = _extract_ports(item.get("Ports"))
            services.append(
                {
                    "id": f"docker:{name}",
                    "name": name,
                    "description": str(item.get("Image") or "Docker 容器"),
                    "platform": "wsl",
                    "kind": "container",
                    "subtype": name,
                    "category": "container",
                    "group": "本地容器",
                    "status": status,
                    "status_label": label,
                    "status_tone": tone,
                    "health": "unknown",
                    "protected": False,
                    "protected_reason": None,
                    "available_actions": _action_list(status=status, protected=False),
                    "ports": ports,
                    "endpoints": [
                        {"label": f"端口 {port}", "url": _endpoint_from_port(port)}
                        for port in ports
                    ],
                    "metrics": copy.deepcopy(metrics_map.get(name, {})),
                    "metadata": {
                        "container_id": item.get("ID", ""),
                        "image": item.get("Image", ""),
                        "state": item.get("State", ""),
                        "status": item.get("Status", ""),
                        "command": item.get("Command", ""),
                        "created_at": item.get("CreatedAt", ""),
                        "running_for": item.get("RunningFor", ""),
                        "labels": labels,
                    },
                    "updated_at": _now(),
                }
            )
        return services, {
            "id": "docker",
            "label": "Docker 容器",
            "status": "ok",
            "count": len(services),
            "error": None,
        }

    def action(self, service: dict, action: str) -> str:
        if action not in service["available_actions"]:
            raise ServiceManagerError(f"当前状态不支持{ACTION_LABELS.get(action, action)}操作。", 409)
        name = service["metadata"]["container_id"] or service["subtype"]
        result = _run(["docker", action, name], timeout=90.0)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "Docker 操作失败").strip()
            raise ServiceManagerError(detail[-1200:], 500)
        return f"{service['name']}已{ACTION_LABELS[action]}。"


class WindowsAgentClient:
    def __init__(self) -> None:
        self.host = "127.0.0.1"
        self.port = WINDOWS_AGENT_PORT
        self.base_url = f"http://{self.host}:{self.port}"
        self._cache_lock = threading.RLock()
        self._cached: tuple[float, dict] | None = None
        self._control_lock = threading.Lock()

    @staticmethod
    def _token() -> str:
        try:
            return WINDOWS_AGENT_TOKEN.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _request(self, method: str, path: str, body: dict | None = None, *, timeout: float = 3.0) -> dict:
        token = self._token()
        if not token:
            return {"online": False, "error": "Windows Agent 尚未安装或令牌文件不可读。"}
        payload = json.dumps(body or {}, ensure_ascii=False).encode("utf-8") if method == "POST" else None
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=payload,
            method=method,
            headers={
                "X-Service-Agent-Token": token,
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload_obj = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload_obj, dict):
                return {"online": False, "error": "Windows Agent 返回格式错误。"}
            payload_obj["online"] = True
            return payload_obj
        except urllib.error.HTTPError as exc:
            detail = "Windows Agent 拒绝请求。"
            try:
                error_payload = json.loads(exc.read().decode("utf-8"))
                if isinstance(error_payload.get("detail"), str):
                    detail = error_payload["detail"]
            except (ValueError, OSError):
                pass
            return {"online": False, "error": detail, "http_status": exc.code}
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return {"online": False, "error": f"Windows Agent 未连接：{exc}"}

    @staticmethod
    def _task_installed() -> bool:
        if not SCHTASKS.is_file():
            return False
        try:
            result = subprocess.run(
                [str(SCHTASKS), "/Query", "/TN", WINDOWS_AGENT_TASK],
                capture_output=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0

    def status(self, *, force: bool = False, cache_seconds: float = 3.0) -> dict:
        with self._cache_lock:
            if not force and self._cached and time.monotonic() - self._cached[0] < cache_seconds:
                return copy.deepcopy(self._cached[1])
        payload = self._request("GET", "/api/status", timeout=2.5)
        installed = self._task_installed() or WINDOWS_AGENT_TOKEN.is_file()
        payload.setdefault("installed", installed)
        payload.update(
            {
                "host": self.host,
                "port": self.port,
                "task_name": WINDOWS_AGENT_TASK,
                "token_available": bool(self._token()),
                "checked_at": _now(),
            }
        )
        if not payload.get("online"):
            payload["installed"] = installed
            payload.setdefault("services", [])
        with self._cache_lock:
            self._cached = (time.monotonic(), copy.deepcopy(payload))
        return payload

    def invalidate(self) -> None:
        with self._cache_lock:
            self._cached = None

    @staticmethod
    def _windows_path(path: Path) -> str:
        result = subprocess.run(
            ["wslpath", "-w", str(path)],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if result.returncode != 0 or not result.stdout.strip():
            raise ServiceManagerError(f"无法转换 Windows 路径：{path}", 500)
        return result.stdout.strip()

    def _run_powershell_script(self, script: Path, *arguments: str, timeout: float = 180.0) -> dict:
        if not script.is_file():
            raise ServiceManagerError(f"缺少固定管理脚本：{script.name}", 500)
        if not POWERSHELL.is_file():
            raise ServiceManagerError("未找到 Windows PowerShell。", 503)
        script_path = self._windows_path(script)
        command = [
            str(POWERSHELL),
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            script_path,
            *arguments,
        ]
        with self._control_lock:
            result = _run(command, timeout=timeout)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "Windows Agent 操作失败").strip()
            raise ServiceManagerError(detail[-1600:], 500)
        return {
            "message": (result.stdout or "Windows Agent 操作已完成。").strip()[-1600:],
            "output": result.stdout.strip()[-4000:],
        }

    def install(self) -> dict:
        source = self._windows_path(WINDOWS_AGENT_SCRIPT)
        response = self._run_powershell_script(
            WINDOWS_AGENT_INSTALL_SCRIPT,
            "-SourceAgent",
            source,
            timeout=240.0,
        )
        self.invalidate()
        deadline = time.monotonic() + 12
        status: dict = {}
        while time.monotonic() < deadline:
            status = self.status(force=True)
            if status.get("online"):
                break
            time.sleep(1)
        return {"message": response["message"], "agent": status}

    def uninstall(self) -> dict:
        response = self._run_powershell_script(WINDOWS_AGENT_UNINSTALL_SCRIPT, timeout=120.0)
        self.invalidate()
        return {"message": response["message"], "agent": self.status(force=True)}

    def control(self, action: str) -> dict:
        if action not in {"start", "stop", "restart", "status"}:
            raise ServiceManagerError("不支持的 Agent 操作。", 400)
        response = self._run_powershell_script(
            WINDOWS_AGENT_CONTROL_SCRIPT,
            "-Action",
            action,
            timeout=90.0,
        )
        self.invalidate()
        time.sleep(0.8)
        return {"message": response["message"], "agent": self.status(force=True)}

    def service_action(self, service: dict, action: str) -> str:
        if action not in service.get("available_actions", []):
            raise ServiceManagerError(f"当前状态不支持{ACTION_LABELS.get(action, action)}操作。", 409)
        payload = self._request(
            "POST",
            "/api/services/action",
            {"service_id": service["id"], "action": action},
            timeout=120.0,
        )
        if not payload.get("online"):
            raise ServiceManagerError(payload.get("error") or "Windows Agent 不可用。", 503)
        if payload.get("error"):
            raise ServiceManagerError(payload["error"], 500)
        return payload.get("message") or f"{service['name']}已{ACTION_LABELS[action]}。"


class ServiceRegistry:
    def __init__(
        self,
        root: Path,
        *,
        controller: ServiceController | None = None,
        metrics: MetricsSampler | None = None,
        compose_adapter: ComposeAdapter | None = None,
        docker_adapter: DockerAdapter | None = None,
        systemd_adapter: SystemdAdapter | None = None,
    ) -> None:
        self.root = Path(root).expanduser().resolve()
        self.controller = controller or ServiceController(self.root)
        self.systemd = systemd_adapter or SystemdAdapter(self.root, self.controller)
        self.compose = compose_adapter or ComposeAdapter()
        self.docker = docker_adapter or DockerAdapter()
        self.windows = WindowsAgentClient()
        self.metrics = metrics or MetricsSampler(self.root, windows_provider=self.windows.status)
        self._cache_lock = threading.RLock()
        self._cache: tuple[float, dict] | None = None
        self._action_lock = threading.Lock()

    def _discover(self) -> dict:
        container_metrics = self.metrics.container_metrics()
        systemd_services, systemd_source = self.systemd.discover()
        compose_services, compose_source = self.compose.discover(container_metrics)
        docker_services, docker_source = self.docker.discover(container_metrics)
        agent = self.windows.status()
        windows_services = [
            item
            for item in (agent.get("services") or [])
            if isinstance(item, dict) and str(item.get("id", "")).startswith("windows:")
        ]
        services = [*systemd_services, *compose_services, *docker_services, *windows_services]
        services.sort(
            key=lambda item: (
                {"audio": 0, "manager": 1, "dify": 2, "container": 3, "runtime": 4, "windows-service": 5}.get(
                    item.get("category"), 8
                ),
                0 if item.get("id") == getattr(self.compose, "project_id", None) else 1,
                item.get("platform") != "wsl",
                item.get("group", ""),
                item.get("name", "").lower(),
            )
        )
        snapshot = self.metrics.snapshot()
        snapshot["services"] = _summary(services)
        sources = [systemd_source, compose_source, docker_source]
        sources.append(
            {
                "id": "windows-agent",
                "label": "Windows Agent",
                "status": "ok" if agent.get("online") else ("partial" if agent.get("installed") else "unavailable"),
                "count": len(windows_services),
                "error": agent.get("error") if not agent.get("online") else None,
            }
        )
        return {
            "services": services,
            "summary": _summary(services),
            "metrics": snapshot,
            "agent": agent,
            "sources": sources,
            "manager": {
                "name": "声笺服务管理端",
                "version": "2.0.0",
                "port": self.controller.manager_port,
                "url": f"http://localhost:{self.controller.manager_port}/",
            },
            "checked_at": _now(),
        }

    def dashboard(self, *, force: bool = False, cache_seconds: float = 2.0) -> dict:
        with self._cache_lock:
            if not force and self._cache and time.monotonic() - self._cache[0] < cache_seconds:
                return copy.deepcopy(self._cache[1])
            payload = self._discover()
            self._cache = (time.monotonic(), copy.deepcopy(payload))
            return payload

    def list_services(self) -> dict:
        return self.dashboard()

    def get_service(self, service_id: str) -> dict | None:
        for service in self.dashboard().get("services", []):
            if service.get("id") == service_id:
                return copy.deepcopy(service)
        return None

    def action(self, service_id: str, action: str) -> dict:
        if action not in ACTION_LABELS:
            raise ServiceManagerError("不支持的固定操作。", 400)
        with self._action_lock:
            service = self.get_service(service_id)
            if service is None:
                raise ServiceManagerError("服务不存在或已从本机移除。", HTTPStatus.NOT_FOUND)
            if service.get("protected"):
                raise ServiceManagerError(service.get("protected_reason") or "该服务受保护。", 403)
            prefix = service_id.split(":", 1)[0]
            if prefix == "systemd":
                message = self.systemd.action(service, action)
            elif prefix == "compose":
                message = self.compose.action(service, action)
            elif prefix == "docker":
                message = self.docker.action(service, action)
            elif prefix == "windows":
                message = self.windows.service_action(service, action)
            else:
                raise ServiceManagerError("无法识别服务来源。", 400)
            with self._cache_lock:
                self._cache = None
            self.windows.invalidate()
            time.sleep(0.55)
            latest = self.get_service(service_id)
            return {"message": message, "service": latest, "checked_at": _now()}

    def agent_status(self) -> dict:
        return self.windows.status(force=True)

    def agent_install(self) -> dict:
        result = self.windows.install()
        with self._cache_lock:
            self._cache = None
        payload = self.dashboard(force=True)
        return {**result, "dashboard": payload}

    def agent_uninstall(self) -> dict:
        result = self.windows.uninstall()
        with self._cache_lock:
            self._cache = None
        return result

    def agent_control(self, action: str) -> dict:
        result = self.windows.control(action)
        with self._cache_lock:
            self._cache = None
        return result
