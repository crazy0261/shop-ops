"""自有货盘适配器：吃 xlsx/csv，列名映射可配置（config/mapping_own.json）。

支持 20 条以上批量；图片既可以是 URL，也可以是相对表格文件的本地路径。
"""

from __future__ import annotations

from typing import Any

from modules.m1_sourcing.adapters.base import SourcingError
from modules.m1_sourcing.adapters.sheet_adapter import SheetFileAdapter


class OwnSheetAdapter(SheetFileAdapter):
    name = "own_sheet"
    label = "自有货盘"
    source_type = "own"
    mapping_file = "config/mapping_own.json"
    default_confidence = 0.98
    capabilities = ("xlsx", "csv", "batch", "local_image", "remote_image")
    note = "读 config/mapping_own.json 的列名映射；表头对不上时改映射，不要改代码"

    def fetch(self, ref: Any):
        if isinstance(ref, dict) and ref.get("mapping_file"):
            self.mapping_file = str(ref["mapping_file"])
        return super().fetch(ref)

    def fetch_many(self, ref: Any):
        if isinstance(ref, dict) and ref.get("mapping_file"):
            self.mapping_file = str(ref["mapping_file"])
        return super().fetch_many(ref)

    def search_by_image(self, path: str) -> dict:
        return {
            "available": False,
            "candidates": [],
            "reason": "自有货盘没有图搜能力；要按图找同款请走 1688 图搜（需开放平台权限）",
            "requested_path": path,
        }
