"""主服务到本机管理端的同源代理接口。

浏览器在主页面使用 /api/service/*、/api/services/* 与 /api/agent/*，由
FastAPI 转发到仅监听回环地址的 8011 管理端，避免跨端口请求被浏览器安全
策略拦截。代理只接受本机客户端并校验管理请求头，不把服务控制能力暴露
给局域网。
"""
from __future__ import annotations

import ipaddress
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

router = APIRouter(prefix="/api/service", tags=["service"])
services_router = APIRouter(prefix="/api/services", tags=["services"])
agent_router = APIRouter(prefix="/api/agent", tags=["agent"])

MANAGER_BASE_URL = "http://127.0.0.1:8011"
ServiceAction = Literal["install", "start", "stop", "uninstall"]
ServiceMutation = Literal["start", "stop", "restart", "install", "uninstall"]
BACKGROUND_ACTIONS = {"install", "stop", "uninstall"}


def _require_local_manager_request(request: Request) -> None:
    client_host = request.client.host if request.client else ""
    try:
        is_loopback = ipaddress.ip_address(client_host).is_loopback
    except ValueError:
        is_loopback = False
    if not is_loopback:
        raise HTTPException(status_code=403, detail="服务管理仅允许本机访问。")
    if request.headers.get("X-Service-Manager") != "1":
        raise HTTPException(status_code=403, detail="缺少服务管理请求标识。")


def _manager_request(
    method: str,
    path: str,
    *,
    json_body: dict | None = None,
    timeout: int = 30,
) -> dict:
    if json_body is not None:
        body = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
    else:
        body = b"{}" if method == "POST" else None
    manager_request = urllib.request.Request(
        f"{MANAGER_BASE_URL}{path}",
        data=body,
        method=method,
        headers={
            "X-Service-Manager": "1",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(manager_request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("管理端返回格式错误")
            return payload
    except urllib.error.HTTPError as exc:
        detail = "服务管理操作失败。"
        try:
            payload = json.loads(exc.read().decode("utf-8"))
            if isinstance(payload.get("detail"), str):
                detail = payload["detail"]
        except (ValueError, OSError):
            pass
        raise HTTPException(status_code=exc.code, detail=detail) from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="本机服务管理端不可用，请访问 http://localhost:8011/。",
        ) from exc


@router.get("/status")
def service_status(request: Request) -> dict:
    _require_local_manager_request(request)
    return _manager_request("GET", "/api/service/status", timeout=15)


@router.post("/{action}")
def service_action(
    action: ServiceAction,
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict:
    _require_local_manager_request(request)
    path = f"/api/service/{action}"

    if action in BACKGROUND_ACTIONS:
        background_tasks.add_task(_manager_request, "POST", path)
        messages = {
            "install": "已提交安装，音频服务重启后请刷新页面；停止期间可使用 8011 管理页。",
            "stop": "已提交停止；音频服务停止后可使用 http://localhost:8011/ 重新开启。",
            "uninstall": "已提交卸载；音频服务卸载后可使用 http://localhost:8011/ 重新安装。",
        }
        return {"accepted": True, "message": messages[action]}

    return _manager_request("POST", path, timeout=120)


@services_router.get("")
def services_dashboard(request: Request) -> dict:
    _require_local_manager_request(request)
    return _manager_request("GET", "/api/services", timeout=30)


@services_router.get("/detail")
def service_detail(service_id: str, request: Request) -> dict:
    _require_local_manager_request(request)
    return _manager_request(
        "GET",
        f"/api/services/detail?service_id={urllib.parse.quote(service_id, safe='')}",
        timeout=30,
    )


@services_router.get("/metrics")
def services_metrics(request: Request) -> dict:
    _require_local_manager_request(request)
    return _manager_request("GET", "/api/metrics", timeout=15)


@services_router.get("/metrics/history")
def services_metrics_history(
    request: Request,
    minutes: int = 60,
    max_points: int = 720,
) -> dict:
    _require_local_manager_request(request)
    return _manager_request(
        "GET",
        f"/api/metrics/history?minutes={max(1, min(minutes, 180))}&max_points={max(1, min(max_points, 720))}",
        timeout=15,
    )


@services_router.post("/action")
def services_action(payload: dict, request: Request) -> dict:
    _require_local_manager_request(request)
    service_id = str(payload.get("service_id") or "")
    action = str(payload.get("action") or "")
    if not service_id or action not in {"start", "stop", "restart", "install", "uninstall"}:
        raise HTTPException(status_code=400, detail="服务 ID 或操作无效。")
    return _manager_request(
        "POST",
        "/api/services/action",
        json_body={"service_id": service_id, "action": action},
        timeout=180,
    )


@services_router.post("/{service_id:path}/actions/{action}")
def services_action_path(service_id: str, action: ServiceMutation, request: Request) -> dict:
    _require_local_manager_request(request)
    return _manager_request(
        "POST",
        "/api/services/action",
        json_body={"service_id": service_id, "action": action},
        timeout=180,
    )


@agent_router.get("/status")
def agent_status(request: Request) -> dict:
    _require_local_manager_request(request)
    return _manager_request("GET", "/api/agent/status", timeout=15)


@agent_router.post("/install")
def agent_install(request: Request) -> dict:
    _require_local_manager_request(request)
    return _manager_request("POST", "/api/agent/install", timeout=300)


@agent_router.post("/uninstall")
def agent_uninstall(request: Request) -> dict:
    _require_local_manager_request(request)
    return _manager_request("POST", "/api/agent/uninstall", timeout=180)


@agent_router.post("/{action}")
def agent_control(action: Literal["start", "stop", "restart"], request: Request) -> dict:
    _require_local_manager_request(request)
    return _manager_request("POST", f"/api/agent/{action}", timeout=150)
