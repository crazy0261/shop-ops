"""CSV 导出（契约第七节：所有列表页必须能一键导出 CSV，落到 exports/）。

下游模块直接用：
    from modules.m0_core.exporter import write_csv
    write_csv("m1_选品清单", columns=[("商品ID","id"),("标题","title")], rows=rows)
"""

from __future__ import annotations

import csv
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from config import settings

SAFE_KIND_RE = re.compile(r"[^\w\u4e00-\u9fff-]+")
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class ExportError(Exception):
    pass


def write_csv(kind: str, columns: list[tuple[str, str]], rows: list[dict]) -> dict:
    """columns = [(表头, 取值键)]，rows = list[dict]。返回 {name,path,url,rows}。"""
    if not columns:
        raise ExportError("导出必须给出列定义 [(表头, 键)]")
    settings.ensure_dirs()
    stem = SAFE_KIND_RE.sub("_", kind).strip("_") or "export"
    name = f"{stem}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    path = settings.EXPORT_DIR / name

    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, quoting=csv.QUOTE_MINIMAL)
        writer.writerow([header for header, _ in columns])
        for row in rows:
            writer.writerow([_cell(_value(row, key)) for _, key in columns])

    return {
        "name": name,
        "path": str(path),
        "url": f"/api/v1/m0/download?name={name}",
        "rows": len(rows),
        "columns": [header for header, _ in columns],
    }


def _value(row: dict, key: str) -> Any:
    if key in row:
        return row[key]
    cursor: Any = row
    for part in key.split("."):
        if isinstance(cursor, dict) and part in cursor:
            cursor = cursor[part]
        else:
            return ""
    return cursor


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        import json

        text = json.dumps(value, ensure_ascii=False, default=str)
    else:
        text = str(value)
    if text.startswith(FORMULA_PREFIXES):
        text = "'" + text
    return text


def resolve_export(name: str) -> Path:
    """只允许下载 exports/ 下的 .csv，防目录穿越。"""
    safe = Path(name).name
    if safe != name:
        raise ExportError("文件名不合法")
    path = (settings.EXPORT_DIR / safe).resolve()
    if path.parent != settings.EXPORT_DIR.resolve():
        raise ExportError("路径越界")
    if path.suffix.lower() != ".csv":
        raise ExportError("只允许下载 CSV")
    if not path.exists():
        raise ExportError(f"导出文件不存在：{safe}")
    return path
