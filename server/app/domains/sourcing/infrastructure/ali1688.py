"""1688 适配器：四种失败都翻译成人话，绝不返回假商品。"""

from __future__ import annotations

import os
from typing import Protocol


class AdapterError(RuntimeError):
    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


class Ali1688Port(Protocol):
    def search(self, keyword: str) -> list[dict]: ...

    def detail(self, external_id: str) -> dict: ...


class Ali1688Adapter:
    """B1 只做失败翻译；真实接口未接入前一律报「未连接」。"""

    def __init__(self, configured: bool | None = None) -> None:
        self.configured = (
            configured
            if configured is not None
            else bool(os.environ.get("APP_ALI1688_APP_KEY"))
        )

    def search(self, keyword: str) -> list[dict]:
        if not self.configured:
            raise AdapterError("not_connected", "先连接 1688 再开始选品")
        raise AdapterError("not_connected", "1688 搜索接口尚未接入")

    def detail(self, external_id: str) -> dict:
        if not self.configured:
            raise AdapterError("not_connected", "先连接 1688 再查看候选详情")
        raise AdapterError("not_connected", "1688 详情接口尚未接入")
