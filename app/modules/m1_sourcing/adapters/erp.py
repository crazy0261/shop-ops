"""ERP 适配器：文件 / 接口二选一的骨架，当前实现 CSV 文件拉取。

妙手、店小蜜等真实授权信息等主脑给；没有授权时接口模式明确报不可用，
不返回编造数据。
"""

from __future__ import annotations

from typing import Any

from modules.m1_sourcing.adapters.base import SourcingUnavailable
from modules.m1_sourcing.adapters.sheet_adapter import SheetFileAdapter


class ErpAdapter(SheetFileAdapter):
    name = "erp"
    label = "ERP 导出"
    source_type = "erp"
    mapping_file = "config/mapping_erp.json"
    default_confidence = 0.95
    capabilities = ("csv", "batch", "api_skeleton")
    note = "文件模式已可用；接口模式等妙手/店小蜜授权，当前不伪造连接"

    def resolve_path(self, ref: Any):
        if isinstance(ref, dict) and str(ref.get("mode") or "") == "api":
            raise SourcingUnavailable(
                "ERP 接口模式还没有授权信息",
                "主脑把妙手/店小蜜的接口凭证与字段文档给到后，再在 .env 配置；现在请用 CSV 模式（mode=file）",
                code="E_SRC_ERP_API",
            )
        return super().resolve_path(ref)

    def fetch_many(self, ref: Any):
        if isinstance(ref, dict) and str(ref.get("mode") or "") == "api":
            raise SourcingUnavailable(
                "ERP 接口模式还没有授权信息",
                "当前先把 ERP 后台导出 CSV 放进 data/ 再导入；接口对接等主脑给凭证",
                code="E_SRC_ERP_API",
            )
        return super().fetch_many(ref)

    def search_by_image(self, path: str) -> dict:
        return {
            "available": False,
            "candidates": [],
            "reason": "ERP 文件没有以图搜款的权限与接口",
            "requested_path": path,
        }
