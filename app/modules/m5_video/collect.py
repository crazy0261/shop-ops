"""W8 采集：吃「达人精灵 KOLSprite」公开搜索快照（JSON），落库 + 封面落本地 + pHash。

为什么不是实时抓页面：
- W8 要的是可复现的语料（同一天的快照能被复核），不是一次性爬虫；
- 抓取端由 Agent 的达人精灵连接器完成，工作台只认快照文件，来源、时间、关键词都留痕；
- 快照里没有的字段一律留空，UI 标“数据缺失”，不许补 0 或“未知”。

真实数据口径：
- 只取公开页面元数据（标题、作者、时长、播放/点赞、发布日、封面）；
- 封面落 data/media/<workspace>/shared/，记 origin=tiktok + license_note；
- 语料只做学习/拆解，禁止把别人视频整段画面二次发布（发布由 G4 做，画面必须自有）。
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import settings
from core import db, events, workspace
from core.errors import BadRequest, NotFound

from modules.m4_image import media, phash

from . import dedupe, schema, thresholds

SNAPSHOT_DIR = settings.DATA_DIR / "collect"
LICENSE_NOTE = "公开页面元数据与封面快照（TikTok/KOLSprite）；仅作学习研究，不二次发布原片"


def snapshot_dir() -> Path:
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    return SNAPSHOT_DIR


def list_snapshots(ws: str | None = None) -> list[dict]:
    out = []
    for path in sorted(snapshot_dir().glob("*.json")):
        try:
            data = load_snapshot(path)
            count = len(data["list"])
        except (BadRequest, OSError, ValueError):
            count = 0
        out.append({
            "name": path.name,
            "size": path.stat().st_size,
            "mtime": datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
            "items": count,
            "keyword_guess": path.stem.split("_us_")[0].replace("_", " "),
        })
    return sorted(out, key=lambda x: x["mtime"], reverse=True)


def resolve_snapshot(name: str) -> Path:
    if not name or Path(name).name != name or not name.lower().endswith(".json"):
        raise BadRequest(f"快照文件名不合法：{name}", "只接受 data/collect 下的 .json 文件名", code="E_M5_SNAPSHOT")
    path = (snapshot_dir() / name).resolve()
    if snapshot_dir().resolve() not in path.parents or not path.exists():
        raise NotFound(f"快照不存在：{name}", "先看 GET /api/v1/m5/snapshots 列出可用快照", code="E_M5_SNAPSHOT")
    return path


def load_snapshot(path: str | Path) -> dict:
    target = Path(path)
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BadRequest(f"快照不是合法 JSON：{target.name}", "换一份快照或用导入接口重传", code="E_M5_SNAPSHOT") from exc
    if isinstance(raw, dict) and isinstance(raw.get("data"), dict):
        raw = raw["data"]
    if isinstance(raw, dict):
        items = raw.get("list") or []
        total = int(raw.get("total") or len(items))
    elif isinstance(raw, list):
        items, total = raw, len(raw)
    else:
        raise BadRequest("快照结构不认识", "需要 {data:{list:[...]}} 或直接一个数组", code="E_M5_SNAPSHOT")
    if not isinstance(items, list):
        raise BadRequest("快照的 list 不是数组", "检查导出格式", code="E_M5_SNAPSHOT")
    return {"list": items, "total": total}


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


def normalize(raw: dict, keyword: str) -> dict:
    creator = raw.get("creator") or {}
    product = raw.get("product") or {}
    title = raw.get("title") or ""
    hashtags = " ".join(sorted(set(re.findall(r"#\w+", title))))
    video_id = str(raw.get("video_id") or raw.get("id") or "").strip()
    if not video_id:
        raise BadRequest("快照里有条目缺视频 id", "缺 id 的条目没法判重，先剔除或补 id", code="E_M5_NO_ID")
    duration = _float(raw.get("duration_s") if raw.get("duration_s") is not None else raw.get("seconds"))
    return {
        "platform": "tiktok",
        "keyword": keyword,
        "video_id": video_id,
        "url": raw.get("url") or raw.get("tiktokUrl") or "",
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
    }


def _cover_job(item: dict) -> dict:
    """线程里只做网络/解码，不写库。"""
    local = item.get("cover_local")
    if local and Path(local).exists():
        data = Path(local).read_bytes()
        ext = Path(local).suffix or ".png"
        return {"ok": True, "data": data, "ext": ext, "phash": phash.phash_bytes(data)}
    if not item.get("cover_url"):
        return {"ok": False, "reason": "快照无封面"}
    fetched = media.fetch_bytes(item["cover_url"], timeout=thresholds.COVER_TIMEOUT_S)
    if not fetched:
        return {"ok": False, "reason": "下载失败或封面为防盗链空图"}
    data, ctype = fetched
    if len(data) < thresholds.COVER_MIN_BYTES:
        return {"ok": False, "reason": "封面小于 2KB，按抓取失败"}
    return {"ok": True, "data": data, "ext": media.ext_from_url(item["cover_url"], ctype),
            "phash": phash.phash_bytes(data)}


def import_snapshot(snapshot: str, keyword: str | None = None, ws: str | None = None,
                    download_covers: bool = True, limit: int | None = None,
                    actor: str = "m5") -> dict:
    ws = ws or workspace.resolve_workspace()
    schema.ensure()
    path = resolve_snapshot(snapshot)
    data = load_snapshot(path)
    items_raw = data["list"]
    if limit:
        items_raw = items_raw[: max(1, int(limit))]
    keyword = (keyword or path.stem.split("_us_")[0].replace("_", " ")).strip()

    normalized: list[dict] = []
    for raw in items_raw:
        if not isinstance(raw, dict):
            continue
        try:
            normalized.append(normalize(raw, keyword))
        except BadRequest:
            continue

    existing = {
        row["video_id"] for row in db.query(
            "SELECT video_id FROM m5_video_items WHERE workspace_id = ?", (ws,)
        )
    }
    fresh = [item for item in normalized if item["video_id"] not in existing]
    skipped = len(normalized) - len(fresh)

    cover_results: list[dict] = []
    if download_covers and fresh:
        with ThreadPoolExecutor(max_workers=thresholds.COVER_WORKERS) as pool:
            cover_results = list(pool.map(_cover_job, fresh))
    else:
        cover_results = [{"ok": False, "reason": "本次未下载封面"}] * len(fresh)

    inserted, covers_ok, covers_miss, cover_assets = 0, 0, 0, []
    fetched_at = db.now_iso()
    for item, cover in zip(fresh, cover_results):
        cover_path, cover_phash = "", None
        if cover.get("ok"):
            name = f"tt_{item['video_id']}{cover.get('ext') or '.png'}"
            saved = media.save_bytes(
                workspace_id=ws, product_id=None, kind="thumb", filename=name, data=cover["data"],
                origin="tiktok", license_note=LICENSE_NOTE, phash_value=cover.get("phash"), is_test=True,
            )
            cover_path, cover_phash = saved["path"], cover.get("phash")
            cover_assets.append(saved["asset_id"])
            covers_ok += 1
        else:
            covers_miss += 1

        item["template_key"] = dedupe.classify_template(item["title"], item["duration_s"], item["has_product"])
        item["score"] = dedupe.score_item(item["plays"], item["likes"], item["shares"])
        db.execute(
            "INSERT INTO m5_video_items (workspace_id, platform, keyword, video_id, url, author_id, author_name, "
            "author_handle, fans_cnt, duration_s, plays, likes, comments, shares, collects, interaction_rate, pub_time, "
            "title, hashtags, product_id, product_title, product_price, product_currency, category_name, cover_url, "
            "cover_path, phash, template_key, score, is_test, source, license_note, raw_json, fetched_at, created_at, kept) "
            "VALUES (?, 'tiktok', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, "
            "'kolsprite_snapshot', ?, ?, ?, ?, 1)",
            (ws, item["keyword"], item["video_id"], item["url"], item["author_id"], item["author_name"],
             item["author_handle"], item["fans_cnt"], item["duration_s"], item["plays"], item["likes"],
             item["comments"], item["shares"], item["collects"], item["interaction_rate"], item["pub_time"],
             item["title"], item["hashtags"], item["product_id"], item["product_title"], item["product_price"],
             item["product_currency"], item["category_name"], item["cover_url"], cover_path, cover_phash,
             item["template_key"], item["score"], LICENSE_NOTE,
             json.dumps(item["raw"], ensure_ascii=False, default=str)[:20000], fetched_at, fetched_at),
        )
        inserted += 1

    dedupe_stats = run_dedupe(ws, actor=actor, emit_event=False)
    run_id = db.execute(
        "INSERT INTO m5_collect_runs (workspace_id, keyword, snapshot, raw_count, imported, skipped, kept, "
        "dup_count, capped, covers_ok, covers_miss, meta_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (ws, keyword, snapshot, len(items_raw), inserted, skipped, dedupe_stats["kept"],
         dedupe_stats["dup"], dedupe_stats["capped"], covers_ok, covers_miss,
         json.dumps({"total_available": data["total"], "download_covers": download_covers,
                     "thresholds": dedupe_stats["thresholds"], "cover_assets": len(cover_assets)}, ensure_ascii=False),
         fetched_at),
    )
    events.emit(
        "m5.collect.imported", "m5_run", run_id,
        {"snapshot": snapshot, "keyword": keyword, "raw": len(items_raw), "imported": inserted,
         "skipped": skipped, "covers_ok": covers_ok, "covers_miss": covers_miss,
         "kept": dedupe_stats["kept"], "dup": dedupe_stats["dup"], "capped": dedupe_stats["capped"]},
        actor=actor, workspace_id=ws,
    )
    return {
        "run_id": run_id, "snapshot": snapshot, "keyword": keyword,
        "raw_count": len(items_raw), "total_available": data["total"], "imported": inserted, "skipped": skipped,
        "covers_ok": covers_ok, "covers_miss": covers_miss,
        "kept": dedupe_stats["kept"], "dup": dedupe_stats["dup"], "capped": dedupe_stats["capped"],
        "degraded": dedupe_stats["degraded"], "thresholds": dedupe_stats["thresholds"],
        "license_note": LICENSE_NOTE,
        "note": "封面缺失的条目已标“数据缺失”，未用占位图冒充；缺 pHash 的条目不会被当成已去重",
    }


def _items_for_dedupe(ws: str) -> list[dict]:
    rows = db.query(
        "SELECT id, video_id, author_id, duration_s, phash, template_key, score FROM m5_video_items "
        "WHERE workspace_id = ? AND kept IS NOT NULL", (ws,)
    )
    return [
        {"id": str(row["id"]), "db_id": row["id"], "author_id": row["author_id"] or "",
         "duration_s": row["duration_s"], "phash": row["phash"], "template_key": row["template_key"],
         "score": row["score"] or 0}
        for row in rows
    ]


def run_dedupe(ws: str | None = None, actor: str = "m5", emit_event: bool = True) -> dict:
    ws = ws or workspace.resolve_workspace()
    schema.ensure()
    items = _items_for_dedupe(ws)
    result = dedupe.dedupe_items(items)
    for item in items:
        decision = result["decisions"][item["id"]]
        db.execute(
            "UPDATE m5_video_items SET kept = ?, dup_of = ?, dedupe_reason = ? WHERE id = ? AND workspace_id = ?",
            (1 if decision["kept"] else 0, decision["dup_of"] or None, decision["reason"], int(item["db_id"]), ws),
        )
    stats = {"items": len(items), **{k: result[k] for k in ("kept", "dup", "capped", "degraded")},
             "thresholds": result["thresholds"]}
    if emit_event:
        events.emit("m5.dedupe.run", "workspace", ws, stats, actor=actor, workspace_id=ws)
    return stats


def list_items(ws: str | None = None, keyword: str | None = None, kept_only: bool = True,
               page: int = 1, size: int = 50) -> tuple[list[dict], int]:
    ws = ws or workspace.resolve_workspace()
    schema.ensure()
    where = "WHERE workspace_id = ?"
    params: list[Any] = [ws]
    if keyword:
        where += " AND keyword = ?"
        params.append(keyword)
    if kept_only:
        where += " AND kept = 1"
    total_row = db.query_one(f"SELECT COUNT(*) AS n FROM m5_video_items {where}", params)
    total = int(total_row["n"]) if total_row else 0
    rows = db.query(
        f"SELECT id, video_id, url, keyword, author_id, author_name, author_handle, fans_cnt, duration_s, plays, "
        f"likes, comments, shares, collects, interaction_rate, pub_time, title, hashtags, product_id, product_title, "
        f"product_price, product_currency, category_name, cover_path, cover_url, phash, template_key, score, "
        f"is_test, license_note, kept, dup_of, dedupe_reason, content_item_id, fetched_at "
        f"FROM m5_video_items {where} ORDER BY score DESC, id DESC LIMIT ? OFFSET ?",
        params + [size, (page - 1) * size],
    )
    for row in rows:
        row["is_test"] = bool(row["is_test"])
        row["kept"] = bool(row["kept"])
        row["cover_exists"] = bool(row["cover_path"]) and Path(row["cover_path"]).exists()
        row["cover_missing"] = not row["cover_exists"]
        row["missing_fields"] = [
            label for key, label in (("duration_s", "时长"), ("plays", "播放"), ("likes", "点赞"),
                                     ("pub_time", "发布日"), ("author_id", "作者"))
            if not row.get(key)
        ]
        if not row["cover_exists"]:
            row["missing_fields"].append("封面")
    return rows, total


def overview(ws: str | None = None) -> dict:
    ws = ws or workspace.resolve_workspace()
    schema.ensure()
    rows = db.query(
        "SELECT COUNT(*) AS total, SUM(kept = 1) AS kept, SUM(kept = 0) AS dropped, "
        "SUM(CASE WHEN cover_path IS NULL OR cover_path = '' THEN 1 ELSE 0 END) AS cover_missing, "
        "SUM(CASE WHEN phash IS NULL OR phash = '' THEN 1 ELSE 0 END) AS hash_missing "
        "FROM m5_video_items WHERE workspace_id = ?", (ws,)
    )
    row = rows[0] if rows else {}
    storyboard_rows = db.query(
        "SELECT script_json FROM content_items WHERE workspace_id = ? AND type = 'video' AND status != 'reference'",
        (ws,),
    )
    storyboards = 0
    for sb in storyboard_rows:
        try:
            script = json.loads(sb["script_json"] or "{}")
        except (TypeError, ValueError):
            continue
        if isinstance(script, dict) and script.get("type") == "storyboard":
            storyboards += 1
    analyses = db.query_one(
        "SELECT COUNT(*) AS n FROM content_items WHERE workspace_id = ? AND type = 'video' AND status = 'reference'",
        (ws,),
    )
    return {
        "workspace_id": ws,
        "items": int(row.get("total") or 0), "kept": int(row.get("kept") or 0),
        "dropped": int(row.get("dropped") or 0), "cover_missing": int(row.get("cover_missing") or 0),
        "hash_missing": int(row.get("hash_missing") or 0),
        "storyboards": storyboards,
        "analyses": int((analyses or {}).get("n") or 0),
        "thresholds": thresholds.THRESHOLD_DOC,
        "mock": settings.is_mock,
        "snapshots": len(list_snapshots(ws)),
        "next_step": "选快照导入 → 看语料库 → 拉片 → 选商品生成 15 镜 → 导出可拍清单",
    }
