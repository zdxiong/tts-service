#!/usr/bin/env python3
"""本机资源指标采样。

管理端由系统 Python 启动，部署环境没有 psutil/httpx，因此这里只使用
标准库、/proc、Docker CLI 与 nvidia-smi。采样历史保存在内存中，默认
保留最近一小时，不引入 Prometheus 或额外数据库。
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Callable

_SIZE_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([kmgtpe]?i?b)?", re.IGNORECASE)
_SIZE_FACTORS = {
    "b": 1,
    "kb": 1000,
    "kib": 1024,
    "mb": 1000**2,
    "mib": 1024**2,
    "gb": 1000**3,
    "gib": 1024**3,
    "tb": 1000**4,
    "tib": 1024**4,
}


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _float(value: object, default: float = 0.0) -> float:
    try:
        return float(str(value).strip().rstrip("%"))
    except (TypeError, ValueError):
        return default


def _int(value: object, default: int = 0) -> int:
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return default


def parse_byte_size(value: object) -> int:
    """解析 Docker 常见的 1.2GiB / 512MB 文本。"""
    text = str(value or "").strip()
    match = _SIZE_RE.match(text)
    if not match:
        return 0
    number = float(match.group(1))
    unit = (match.group(2) or "b").lower()
    return int(number * _SIZE_FACTORS.get(unit, 1))


def _run(command: list[str], *, timeout: float = 5.0) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


class MetricsSampler:
    """每 5 秒采集一次 WSL、GPU、Docker 与 Windows 指标。"""

    def __init__(
        self,
        root: Path,
        *,
        interval: float = 5.0,
        history_limit: int = 720,
        windows_provider: Callable[[], dict] | None = None,
    ) -> None:
        self.root = Path(root).expanduser().resolve()
        self.interval = max(2.0, float(interval))
        self.history_limit = max(60, int(history_limit))
        self.windows_provider = windows_provider
        self._history: deque[dict] = deque(maxlen=self.history_limit)
        self._latest: dict = {
            "timestamp": time.time(),
            "time": _now_iso(),
            "wsl": {},
            "windows": None,
            "gpu": None,
            "docker": {"containers": {}, "error": None},
            "services": {},
        }
        self._state_lock = threading.RLock()
        self._sample_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._previous_cpu: tuple[int, int] | None = None
        self._previous_net: tuple[float, int, int] | None = None

    def start(self) -> None:
        with self._state_lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="service-metrics",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread:
            thread.join(timeout=2.0)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            started = time.monotonic()
            try:
                self.sample()
            except Exception as exc:  # noqa: BLE001
                print(f"[metrics] sample failed: {exc}", flush=True)
            elapsed = time.monotonic() - started
            self._stop_event.wait(max(0.5, self.interval - elapsed))

    def snapshot(self) -> dict:
        with self._state_lock:
            return copy.deepcopy(self._latest)

    def history(self, *, minutes: int = 60, max_points: int = 720) -> list[dict]:
        cutoff = time.time() - max(1, min(int(minutes), 180)) * 60
        with self._state_lock:
            points = [copy.deepcopy(point) for point in self._history if point["timestamp"] >= cutoff]
        return points[-max(1, min(int(max_points), self.history_limit)) :]

    def container_metrics(self) -> dict:
        return self.snapshot().get("docker", {}).get("containers", {})

    def _sample_wsl(self, now_monotonic: float) -> dict:
        cpu = self._read_cpu()
        memory = self._read_memory()
        disk = self._read_disk()
        network = self._read_network(now_monotonic)
        load = self._read_load()
        return {
            "cpu_percent": cpu,
            "memory": memory,
            "disk": disk,
            "network": network,
            "load": load,
            "uptime_seconds": self._read_uptime(),
        }

    def _read_cpu(self) -> float:
        try:
            first = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0]
            values = [int(item) for item in first.split()[1:]]
        except (OSError, ValueError, IndexError):
            return 0.0
        idle = values[3] + (values[4] if len(values) > 4 else 0)
        total = sum(values[:8])
        previous = self._previous_cpu
        self._previous_cpu = (total, idle)
        if not previous:
            return 0.0
        total_delta = total - previous[0]
        idle_delta = idle - previous[1]
        if total_delta <= 0:
            return 0.0
        return round(max(0.0, min(100.0, (1 - idle_delta / total_delta) * 100)), 1)

    @staticmethod
    def _read_memory() -> dict:
        values: dict[str, int] = {}
        try:
            lines = Path("/proc/meminfo").read_text(encoding="utf-8").splitlines()
        except OSError:
            return {}
        for line in lines:
            key, separator, raw = line.partition(":")
            if not separator:
                continue
            values[key] = _int(raw.split()[0]) * 1024
        total = values.get("MemTotal", 0)
        available = values.get("MemAvailable", values.get("MemFree", 0))
        swap_total = values.get("SwapTotal", 0)
        swap_free = values.get("SwapFree", 0)
        used = max(0, total - available)
        return {
            "total_bytes": total,
            "available_bytes": available,
            "used_bytes": used,
            "used_percent": round(used / total * 100, 1) if total else 0.0,
            "swap_total_bytes": swap_total,
            "swap_used_bytes": max(0, swap_total - swap_free),
            "swap_used_percent": round((swap_total - swap_free) / swap_total * 100, 1) if swap_total else 0.0,
        }

    def _read_disk(self) -> dict:
        try:
            usage = shutil.disk_usage(self.root)
        except OSError:
            return {}
        return {
            "path": str(self.root),
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "used_percent": round(usage.used / usage.total * 100, 1) if usage.total else 0.0,
        }

    def _read_network(self, now_monotonic: float) -> dict:
        received = 0
        sent = 0
        try:
            lines = Path("/proc/net/dev").read_text(encoding="utf-8").splitlines()[2:]
        except OSError:
            lines = []
        for line in lines:
            name, separator, values = line.partition(":")
            if not separator or name.strip() == "lo":
                continue
            fields = values.split()
            if len(fields) < 9:
                continue
            received += _int(fields[0])
            sent += _int(fields[8])
        previous = self._previous_net
        self._previous_net = (now_monotonic, received, sent)
        rx_rate = tx_rate = 0.0
        if previous:
            elapsed = max(0.001, now_monotonic - previous[0])
            rx_rate = max(0.0, (received - previous[1]) / elapsed)
            tx_rate = max(0.0, (sent - previous[2]) / elapsed)
        return {
            "received_bytes": received,
            "sent_bytes": sent,
            "receive_bytes_per_second": round(rx_rate),
            "send_bytes_per_second": round(tx_rate),
        }

    @staticmethod
    def _read_load() -> list[float]:
        try:
            values = Path("/proc/loadavg").read_text(encoding="utf-8").split()
            return [round(float(item), 2) for item in values[:3]]
        except (OSError, ValueError):
            return []

    @staticmethod
    def _read_uptime() -> int:
        try:
            return int(float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0]))
        except (OSError, ValueError, IndexError):
            return 0

    def _read_gpu(self) -> dict | None:
        result = _run(
            [
                "nvidia-smi",
                "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
                "--format=csv,noheader,nounits",
            ],
            timeout=3.0,
        )
        if result is None or result.returncode != 0:
            return None
        devices: list[dict] = []
        for line in result.stdout.splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 7:
                continue
            devices.append(
                {
                    "index": _int(parts[0]),
                    "name": parts[1],
                    "utilization_percent": _float(parts[2]),
                    "memory_used_bytes": _int(parts[3]) * 1024**2,
                    "memory_total_bytes": _int(parts[4]) * 1024**2,
                    "temperature_c": _float(parts[5]),
                    "power_watts": _float(parts[6]),
                }
            )
        if not devices:
            return None
        return {
            "devices": devices,
            "utilization_percent": round(
                sum(item["utilization_percent"] for item in devices) / len(devices), 1
            ),
            "memory_used_bytes": sum(item["memory_used_bytes"] for item in devices),
            "memory_total_bytes": sum(item["memory_total_bytes"] for item in devices),
            "temperature_c": max(item["temperature_c"] for item in devices),
            "power_watts": round(sum(item["power_watts"] for item in devices), 1),
        }

    def _read_docker(self) -> dict:
        result = _run(
            [
                "docker",
                "stats",
                "--no-stream",
                "--no-trunc",
                "--format",
                "{{json .}}",
            ],
            timeout=7.0,
        )
        if result is None:
            return {"containers": {}, "error": "Docker CLI 不可用。"}
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "Docker 指标读取失败").strip()
            return {"containers": {}, "error": detail[-500:]}
        containers: dict[str, dict] = {}
        for line in result.stdout.splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            name = str(item.get("Name") or "").strip()
            if not name:
                continue
            memory_parts = str(item.get("MemUsage") or "").split("/", 1)
            net_parts = str(item.get("NetIO") or "").split("/", 1)
            block_parts = str(item.get("BlockIO") or "").split("/", 1)
            containers[name] = {
                "cpu_percent": _float(item.get("CPUPerc")),
                "memory_used_bytes": parse_byte_size(memory_parts[0]),
                "memory_limit_bytes": parse_byte_size(memory_parts[1]) if len(memory_parts) > 1 else 0,
                "memory_percent": _float(item.get("MemPerc")),
                "network_receive_bytes": parse_byte_size(net_parts[0]),
                "network_send_bytes": parse_byte_size(net_parts[1]) if len(net_parts) > 1 else 0,
                "block_read_bytes": parse_byte_size(block_parts[0]),
                "block_write_bytes": parse_byte_size(block_parts[1]) if len(block_parts) > 1 else 0,
                "pids": _int(item.get("PIDs")),
            }
        return {"containers": containers, "error": None}

    def sample(self) -> dict:
        with self._sample_lock:
            sampled_at = time.time()
            monotonic_now = time.monotonic()
            wsl = self._sample_wsl(monotonic_now)
            gpu = self._read_gpu()
            docker = self._read_docker()
            windows = None
            if self.windows_provider is not None:
                try:
                    windows_payload = self.windows_provider() or {}
                    windows = windows_payload.get("metrics") if isinstance(windows_payload, dict) else None
                except Exception:  # noqa: BLE001
                    windows = None
            snapshot = {
                "timestamp": sampled_at,
                "time": _now_iso(),
                "wsl": wsl,
                "windows": windows,
                "gpu": gpu,
                "docker": docker,
                "services": {},
            }
            with self._state_lock:
                self._latest = snapshot
                self._history.append(snapshot)
            return copy.deepcopy(snapshot)
