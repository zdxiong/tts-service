"""VoxCPM2 模型懒加载与显存管理。"""
from __future__ import annotations

import gc
import threading
from typing import Any

from app.config import MODEL_PATH


class ModelManager:
    def __init__(self) -> None:
        self._model: Any | None = None
        self._lock = threading.RLock()

    def get(self, mode: str | None = None) -> Any:
        """返回单例 VoxCPM2；mode 仅用于兼容旧调用方。"""
        with self._lock:
            if self._model is not None:
                return self._model

            # 延迟导入，让健康检查、静态页面和纯逻辑测试不必初始化 CUDA。
            import torch
            from voxcpm import VoxCPM

            if not MODEL_PATH.exists():
                raise RuntimeError(
                    f"VoxCPM2 模型目录不存在: {MODEL_PATH}。请先运行 scripts/download_models.sh"
                )

            model = VoxCPM.from_pretrained(
                str(MODEL_PATH),
                load_denoiser=False,
                optimize=False,
                device="cuda:0" if torch.cuda.is_available() else "cpu",
            )
            self._model = model
            return model

    @property
    def resident_modes(self) -> list[str]:
        with self._lock:
            return ["voxcpm2"] if self._model is not None else []

    def unload_all(self) -> None:
        with self._lock:
            self._model = None
            gc.collect()
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except ImportError:
                pass


manager = ModelManager()
