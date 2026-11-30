"""POD（按需印刷）适配器：只做通用表格读取，不写死任何 POD 平台域名。"""

from __future__ import annotations

from modules.m1_sourcing.adapters.sheet_adapter import SheetFileAdapter


class PodFileAdapter(SheetFileAdapter):
    name = "pod_sheet"
    label = "POD 货盘"
    source_type = "pod"
    mapping_file = "config/mapping_pod.json"
    default_confidence = 0.90
    capabilities = ("csv", "xlsx", "batch", "local_image", "remote_image")
    note = "POD 设计稿/货盘按同一套表结构接入；设计文件与印刷价缺失就写 missing"
