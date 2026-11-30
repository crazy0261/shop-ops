"""TikTok 采集台：`data/collect` 快照文件扫描与字段归一。

只做文件与字段层，不写库、不联网：
- 扫描目录，列出文件名/大小/条数/关键词猜测/坏文件原因；
- 解析 `{data:{list:[...]}}` 或裸数组，兼容旧导出；
- 把一条公开快照条目归一成 `video_items` 能直接写入的字段；
- 缺 id 或缺链接的条目显式跳过，不拼假链接、不补 0。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import settings
from core.errors import BadRequest, NotFound

COLLECT_DIR = Path(settings.DATA_DIR) / "collect"
LICENSE_NOTE = "公开页面元数据与封面快照（TikTok/KOLSprite）；仅作学习研究，不二次发布原片"

SKIP_NO_ID = "skipped_no_id"
SKIP_NO_URL = "skipped_no_url"


def collect_dir() -> Path:
    COLLECT_DIR.mkdir(parents=True, exist_ok=True)
    return COLLECT_DIR


def keyword_from_name(name: str) -> str:
    stem = Path(name).stem
    return stem.split("_us_")[0].replace("_", " ").strip()


def resolve(name: str) -> Path:
    """只接受 data/collect 下的 .json 文件名，阻断路径穿越。"""
    if not name or Path(name).name != name or not name.lower().endswith(".json"):
        raise BadRequest(
            f"快照文件名不合法：{name}",
            "只接受 data/collect 下的 .json 文件名",
            code="E_COLLECT_SNAPSHOT",
        )
    path = (collect_dir() / name).resolve()
    if collect_dir().resolve() not in path.parents or not path.exists():
        raise NotFound(
            f"快照不存在：{name}",
            "先刷新快照列表，把 JSON 放到 data/collect/",
            code="E_COLLECT_SNAPSHOT_MISSING",
        )
    return path


def save_upload(file_storage) -> dict:
    """把上传的 JSON 写进 data/collect；不覆盖同名文件，存完立即校验结构。"""
    filename = Path(getattr(file_storage, "filename", "") or "").name
    if not filename.lower().endswith(".json"):
        raise BadRequest("只接受 .json 快照", "从 KOLSprite 导出的 JSON 文件", code="E_COLLECT_UPLOAD")
    safe = re.sub(r"[^0-9A-Za-z._\-\u4e00-\u9fff]+", "_", filename).strip("._") or "snapshot.json"
    if not safe.lower().endswith(".json"):
        safe += ".json"
    target = collect_dir() / safe
    if target.exists():
        target = collect_dir() / f"{target.stem}_upload_{datetime.now():%Y%m%d_%H%M%S}.json"
    payload = file_storage.read()
    if not payload:
        raise BadRequest("文件是空的", "换一份有内容的快照", code="E_COLLECT_UPLOAD")
    if len(payload) > 50 * 1024 * 1024:
        raise BadRequest("文件超过 50MB", "拆分后再导入", code="E_COLLECT_UPLOAD")
    target.write_bytes(payload)
    try:
        loaded = load(target)
    except BadRequest:
        raise
    return {"name": target.name, "keyword_guess": keyword_from_name(target.name),
            "items": len(loaded["list"]), "total": loaded["total"], "size": len(payload)}



def load(path: str | Path) -> dict:
    target = Path(path)
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BadRequest(
            f"快照不是合法 JSON：{target.name}",
            "换一份快照或重新导出；不要用 HTML/登录页冒充",
            code="E_COLLECT_BAD_PAYLOAD",
        ) from exc
    if isinstance(raw, dict) and isinstance(raw.get("data"), dict):
        raw = raw["data"]
    if isinstance(raw, dict):
        items = raw.get("list") or []
        total = int(raw.get("total") or len(items))
    elif isinstance(raw, list):
        items, total = raw, len(raw)
    else:
        raise BadRequest(
            "快照结构不认识",
            "需要 {data:{list:[...]}} 或直接一个数组",
            code="E_COLLECT_BAD_PAYLOAD",
        )
    if not isinstance(items, list):
        raise BadRequest(
            "快照的 list 不是数组",
            "检查导出格式",
            code="E_COLLECT_BAD_PAYLOAD",
        )
    return {"list": items, "total": total}


def list_files() -> list[dict]:
    """扫描快照目录；坏文件也返回，页面要能看见原因。"""
    rows: list[dict] = []
    for path in sorted(collect_dir().glob("*.json")):
        stat = path.stat()
        try:
            data = load(path)
            items = len(data["list"])
            total = data["total"]
            error = None
        except (BadRequest, OSError, ValueError) as exc:
            items, total = 0, 0
            error = str(exc)
        rows.append({
            "name": path.name,
            "size": stat.st_size,
            "mtime": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds"),
            "items": items,
            "total": total,
            "keyword_guess": keyword_from_name(path.name),
            "error": error,
            "status": "bad" if error else "new",
        })
    return sorted(rows, key=lambda x: x["mtime"], reverse=True)


def _iso_from_ms(value: Any) -> str:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return str(value or "")
    if number > 10_000_000_000:  # 毫秒
        number = number // 1000
    try:
        return datetime.fromtimestamp(number, tz=timezone.utc).astimezone().isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return ""


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize(raw: dict, keyword: str) -> tuple[dict | None, str | None]:
    """返回 (item, skip_reason)。缺 id/缺链接都不写库。"""
    if not isinstance(raw, dict):
        return None, SKIP_NO_ID
    creator = raw.get("creator") or {}
    product = raw.get("product") or {}
    video_id = str(raw.get("video_id") or raw.get("id") or "").strip()
    if not video_id:
        return None, SKIP_NO_ID
    url = str(raw.get("url") or raw.get("tiktokUrl") or raw.get("kolspriteUrl") or "").strip()
    if not url:
        return None, SKIP_NO_URL
    title = raw.get("title") or ""
    hashtags = " ".join(sorted(set(re.findall(r"#\w+", title))))
    duration = _float(raw.get("duration_s") if raw.get("duration_s") is not None else raw.get("seconds"))
    return {
        "platform": "tiktok",
        "keyword": keyword,
        "video_id": video_id,
        "url": url,
        "author_id": str(creator.get("id") or raw.get("author_id") or ""),
        "author_name": creator.get("name") or raw.get("author_name") or "",
        "author_handle": creator.get("handleName") or raw.get("author_handle") or "",
        "fans_cnt": _int(creator.get("fansCnt") if creator else raw.get("fans_cnt")),
        "duration_s": duration,
        "plays": _int(raw.get("plays") if raw.get("plays") is not None else raw.get("playCnt")),
        "likes": _int(raw.get("likes") if raw.get("likes") is not None else raw.get("likeCnt")),
        "comments": _int(raw.get("comments") if raw.get("comments") is not None else raw.get("commentCnt")),
        "shares": _int(raw.get("shares") if raw.get("shares") is not None else raw.get("forwardCnt")),
        "collects": _int(raw.get("collects") if raw.get("collects") is not None else raw.get("collectCnt")),
        "interaction_rate": _float(raw.get("interaction_rate") if raw.get("interaction_rate") is not None
                                   else raw.get("interactionRate")),
        "pub_time": raw.get("pub_time") or _iso_from_ms(raw.get("pubTime")),
        "title": title,
        "hashtags": hashtags,
        "product_id": str(product.get("id") or raw.get("product_id") or ""),
        "product_title": product.get("title") or raw.get("product_title") or "",
        "product_price": str(product.get("price") if product.get("price") is not None
                             else raw.get("product_price") or ""),
        "product_currency": product.get("currency") or raw.get("product_currency") or "",
        "category_name": product.get("cnCatName") or product.get("catName") or raw.get("category_name") or "",
        "cover_url": raw.get("cover") or raw.get("cover_url") or "",
        "cover_local": raw.get("cover_local") or raw.get("cover_file") or "",
        "has_product": bool(product or raw.get("has_product")),
        "raw": raw,
    }, None
