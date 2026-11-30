"""货源适配器包：base -> 1688 / 自有表格 / ERP / 手工 / POD，统一 RawProduct。"""

from modules.m1_sourcing.adapters.ali1688 import Ali1688Adapter
from modules.m1_sourcing.adapters.ali1688_openapi import Ali1688OpenApiAdapter
from modules.m1_sourcing.adapters.base import (
    BaseAdapter,
    RawImage,
    RawProduct,
    SourcingEmpty,
    SourcingError,
    SourcingUnavailable,
    decimal_str,
    dims_mm,
    weight_g,
)
from modules.m1_sourcing.adapters.erp import ErpAdapter
from modules.m1_sourcing.adapters.manual import ManualFileAdapter
from modules.m1_sourcing.adapters.own_sheet import OwnSheetAdapter
from modules.m1_sourcing.adapters.pod import PodFileAdapter

ADAPTERS: dict[str, BaseAdapter] = {
    adapter.name: adapter
    for adapter in (Ali1688Adapter(), Ali1688OpenApiAdapter(), OwnSheetAdapter(), ErpAdapter(), ManualFileAdapter(), PodFileAdapter())
}

__all__ = [
    "ADAPTERS",
    "Ali1688Adapter",
    "BaseAdapter",
    "ErpAdapter",
    "ManualFileAdapter",
    "OwnSheetAdapter",
    "PodFileAdapter",
    "RawImage",
    "RawProduct",
    "SourcingEmpty",
    "SourcingError",
    "SourcingUnavailable",
    "decimal_str",
    "dims_mm",
    "weight_g",
]
