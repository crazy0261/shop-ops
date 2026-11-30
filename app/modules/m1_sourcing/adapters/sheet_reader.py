"""表格读取：CSV / XLSX → 行字典（按 mapping 的列名映射）。

只做读和映射，不猜数据：映射里找不到的列不进档案；缺列由适配器标 missing。
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from pathlib import Path
from typing import Any

from modules.m1_sourcing.adapters.base import SourcingError, clean

IMAGE_SPLIT_RE = ("|", "\n", ";", "；")


def read_rows(path: str | Path, mapping: dict) -> list[dict]:
    """返回 [{role: value, "attrs": {...}, "_row_no": n}]。"""
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    if suffix in {".csv", ".txt"}:
        headers, raw_rows = _read_csv(file_path, mapping)
    elif suffix in {".xlsx", ".xlsm"}:
        headers, raw_rows = _read_xlsx(file_path, mapping)
    elif suffix == ".xls":
        raise SourcingError(
            f"不支持旧版 .xls：{file_path.name}",
            "用 Excel 另存为 .xlsx 或 .csv 再导入；旧格式容易把中文和数字读错",
            code="E_SRC_FILE_TYPE",
        )
    else:
        raise SourcingError(
            f"只支持 .csv / .xlsx：{file_path.name}",
            "把货盘文件另存为 CSV（UTF-8）或 XLSX 后重试",
            code="E_SRC_FILE_TYPE",
        )

    if not headers:
        raise SourcingError(f"表格是空的：{file_path}", "确认第一个工作表有表头和数据行", code="E_SRC_EMPTY_FILE")

    col_index: dict[str, int] = {}
    for role, aliases in (mapping.get("columns") or {}).items():
        idx = _find_column(headers, aliases or [])
        if idx is not None:
            col_index[role] = idx
    attr_index: dict[str, int] = {}
    for role, aliases in (mapping.get("attr_columns") or {}).items():
        idx = _find_column(headers, aliases or [])
        if idx is not None:
            attr_index[role] = idx

    if "title" not in col_index:
        raise SourcingError(
            f"列名映射里找不到「标题」列：{file_path.name}",
            f"表头实际是：{' / '.join(headers[:12])}；到 config/mapping_own.json 的 columns.title 加一个别名",
            code="E_SRC_MAPPING",
        )

    rows: list[dict] = []
    for row_no, raw in enumerate(raw_rows, start=int(mapping.get("header_row") or 1) + 1):
        if not any(clean(cell) for cell in raw):
            continue
        record: dict[str, Any] = {"_row_no": row_no}
        for role, idx in col_index.items():
            record[role] = clean(raw[idx] if idx < len(raw) else None)
        attrs: dict[str, str] = {}
        for role, idx in attr_index.items():
            value = clean(raw[idx] if idx < len(raw) else None)
            if value is not None:
                attrs[role] = value
        record["attrs"] = attrs
        rows.append(record)

    if not rows:
        raise SourcingError(f"表里没有数据行：{file_path.name}", "至少要有 1 行商品；表头行不要和数据混在一起", code="E_SRC_EMPTY_FILE")
    return rows


def split_images(value: Any) -> list[str]:
    text = clean(value)
    if text is None:
        return []
    for sep in IMAGE_SPLIT_RE:
        if sep in text:
            parts = [clean(p) for p in text.split(sep)]
            return [p for p in parts if p]
    return [text]


def _find_column(headers: list[str], aliases: list[str]) -> int | None:
    normalized = [_norm(h) for h in headers]
    for alias in aliases:
        target = _norm(alias)
        for idx, header in enumerate(normalized):
            if header == target:
                return idx
    return None


def _norm(text: Any) -> str:
    return "".join(str(text or "").replace("\ufeff", "").split()).casefold()


def _read_csv(path: Path, mapping: dict) -> tuple[list[str], list[list[Any]]]:
    text = None
    used_encoding = None
    for encoding in mapping.get("encoding_candidates") or ["utf-8-sig", "utf-8", "gbk", "gb18030"]:
        try:
            text = path.read_text(encoding=encoding)
            used_encoding = encoding
            break
        except (UnicodeDecodeError, LookupError):
            continue
    if text is None:
        raise SourcingError(
            f"CSV 编码识别不了：{path.name}",
            "用 Excel 另存为「CSV UTF-8」再导入",
            code="E_SRC_ENCODING",
        )
    sample = text[:4096]
    delimiter = ","
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        pass
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    all_rows = [row for row in reader]
    header_at = max(0, int(mapping.get("header_row") or 1) - 1)
    if len(all_rows) <= header_at:
        return [], []
    headers = [str(cell).strip() for cell in all_rows[header_at]]
    data_rows = [row for row in all_rows[header_at + 1:] if any(str(cell).strip() for cell in row)]
    _ = used_encoding
    return headers, data_rows


def _read_xlsx(path: Path, mapping: dict) -> tuple[list[str], list[list[Any]]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - 白名单依赖
        raise SourcingError("缺 openpyxl，读不了 xlsx", "pip install -r requirements.txt", code="E_SRC_DEP") from exc

    workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        sheet_index = int(mapping.get("sheet_index") or 0)
        sheets = workbook.worksheets
        if sheet_index >= len(sheets):
            raise SourcingError(
                f"工作表不存在：索引 {sheet_index}",
                f"这个文件只有 {len(sheets)} 个工作表；把 mapping 的 sheet_index 改对",
                code="E_SRC_SHEET",
            )
        sheet = sheets[sheet_index]
        all_rows: list[list[Any]] = []
        for row in sheet.iter_rows(values_only=True):
            all_rows.append([_cell_text(v) for v in row])
    finally:
        workbook.close()

    header_at = max(0, int(mapping.get("header_row") or 1) - 1)
    if len(all_rows) <= header_at:
        return [], []
    headers = [str(cell).strip() if cell is not None else "" for cell in all_rows[header_at]]
    data_rows = [row for row in all_rows[header_at + 1:] if any(str(cell).strip() for cell in row if cell is not None)]
    return headers, data_rows


def _cell_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()
