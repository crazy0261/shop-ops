"""手工/CSV 货盘适配器：不绑定任何供应商域名，列名映射在 config/mapping_manual.json。"""

from __future__ import annotations

from modules.m1_sourcing.adapters.sheet_adapter import SheetFileAdapter


class ManualFileAdapter(SheetFileAdapter):
    name = "manual"
    label = "手工/CSV 货盘"
    source_type = "manual"
    mapping_file = "config/mapping_manual.json"
    default_confidence = 0.90
    capabilities = ("csv", "xlsx", "batch", "local_image", "remote_image")
    note = "通用表格导入；新增货盘只加映射/适配器，不改主流程"
