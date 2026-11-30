"""底座域（M0）：任务队列、系统接口、导出。业务逻辑一律不在这里。"""

from __future__ import annotations

from modules.m0_core import queue  # noqa: F401  worker 与处理器注册表

__all__ = ["queue"]
