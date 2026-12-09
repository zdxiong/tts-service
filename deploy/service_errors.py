#!/usr/bin/env python3
"""管理端共享的受控异常类型。

独立模块可以避免脚本直接执行时重复导入 service_manager，导致异常类
出现两份、HTTP 处理层无法捕获的情况。
"""
from __future__ import annotations

from http import HTTPStatus


class ServiceManagerError(RuntimeError):
    """可以直接展示给用户的受控管理错误。"""

    def __init__(self, message: str, status: int = HTTPStatus.BAD_REQUEST):
        super().__init__(message)
        self.status = int(status)
