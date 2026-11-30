"""P4 采集台与爆款视频库：快照、样本、案例、规律。

真实来源优先：现有 `m5_video_items` 来自 KOLSprite/TikTok 公开搜索快照；
没有 URL 采集适配器时只记录失败，不生成任何播放/点赞/评论数字。
页面展示统一带 `source`、`fetched_at` / `collected_at`、`is_test`。
"""

from __future__ import annotations

import json
import re
import shutil
import statistics
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from config import settings
from core import db, events
from core.errors import AppError, BadRequest, NotFound
from core.workspace import current_workspace

from modules.m4_image import media, phash
from modules.m5_video import thresholds

from . import dedupe, schema
from . import snapshot_files as snapshot_fs

COLLECT_DIR = Path(settings.DATA_DIR) / "collect"
CASE_LIMIT = 12


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _json(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


def _num(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _first_sentence(title: str | None) -> str:
    text = re.sub(r"\s+", " ", (title or "")).strip()
    if not text:
        return "仅元数据，标题为空，无法识别开场"
    # 公开标题通常在第一句/前 80 字给出钩子；保留原文，不重写。
    for sep in ("。", "！", "?", "？", ". "):
        idx = text.find(sep)
        if 8 <= idx <= 140:
            return text[: idx + len(sep)].strip()
    return text[:120]


def _median(values: list[float | int | None]) -> float | None:
    clean = [float(v) for v in values if v is not None]
    if not clean:
        return None
    return round(statistics.median(clean), 4)


def _snapshot_row(ws: str, keyword: str | None, snapshot_ref: str | None,
                  status: str, raw: int, imported: int, kept: int,
                  error_code: str | None = None, error_message: str | None = None,
                  meta: dict | None = None, source: str = "kolsprite_snapshot",
                  adapter: str = "m5_snapshot") -> dict:
    existing = db.query_one(
        "SELECT * FROM video_snapshots WHERE workspace_id = ? AND keyword = ? AND snapshot_ref = ?",
        (ws, keyword or "", snapshot_ref or ""),
    )
    now = _now()
    if existing:
        db.execute(
            "UPDATE video_snapshots SET status=?, raw_count=?, imported_count=?, kept_count=?, "
            "error_code=?, error_message=?, meta_json=?, updated_at=?, is_test=1 WHERE id=?",
            (status, raw, imported, kept, error_code, error_message,
             json.dumps(meta or {}, ensure_ascii=False), _now(), existing["id"]),
        )
        return db.query_one("SELECT * FROM video_snapshots WHERE id=?", (existing["id"],)) or existing
    db.execute(
        "INSERT INTO video_snapshots (workspace_id, keyword, snapshot_ref, source, adapter, status, raw_count, "
        "imported_count, kept_count, error_code, error_message, meta_json, total, raw_json, created_at, updated_at, is_test) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
        (ws, keyword or "", snapshot_ref or "", source, adapter, status, raw, imported, kept,
         error_code, error_message, json.dumps(meta or {}, ensure_ascii=False), raw, json.dumps(meta or {}, ensure_ascii=False),
         now, now),
    )
    return db.query_one(
        "SELECT * FROM video_snapshots WHERE workspace_id = ? AND keyword = ? AND snapshot_ref = ?",
        (ws, keyword or "", snapshot_ref or ""),
    ) or {}


def sync_legacy(ws: str | None = None) -> dict:
    """把 G3 已导入的公开快照搬到 P4 表；幂等，不改任何指标。"""
    schema.ensure()
    ws = ws or current_workspace()
    rows = db.query(
        "SELECT id, keyword, snapshot_ref, source, adapter, status, raw_count, imported_count, kept_count, "
        "error_code, error_message, meta_json FROM video_snapshots WHERE workspace_id=? ORDER BY id",
        (ws,),
    )
    # 旧库：m5_collect_runs 有 2 批真实快照；如果新表为空，逐批复制。
    m5_runs = db.query(
        "SELECT id, keyword, snapshot, raw_count, imported, kept, dup_count, capped, covers_ok, covers_miss, meta_json, created_at "
        "FROM m5_collect_runs ORDER BY id"
    ) if _table_exists("m5_collect_runs") else []
    m5_items = db.query(
        "SELECT * FROM m5_video_items ORDER BY id"
    ) if _table_exists("m5_video_items") else []
    inserted = 0
    if m5_items:
        for index, item in enumerate(m5_items):
            snap = None
            if m5_runs:
                # 旧批次按导入顺序：前 100 条属于 p1，后 100 条属于 p2。
                per = max(1, int(m5_runs[0]["raw_count"] or 100))
                run_index = min(len(m5_runs) - 1, index // per)
                snap = m5_runs[run_index]
            snapshot_id = None
            if snap:
                srow = _snapshot_row(
                    ws, snap["keyword"], snap["snapshot"], "ready", snap["raw_count"], snap["imported"],
                    snap["kept"], meta=_json(snap["meta_json"], {}),
                )
                snapshot_id = srow.get("id")
            cover = item.get("cover_path") if Path(item.get("cover_path") or "").exists() else None
            error_code = None if cover else "E_COLLECT_COVER_MISSING"
            error_message = None if cover else "公开快照未落本地封面；指标保留，封面标缺失"
            existing = db.query_one(
                "SELECT id FROM video_items WHERE workspace_id=? AND platform=? AND video_id=?",
                (ws, item.get("platform") or "tiktok", item.get("video_id")),
            )
            if existing:
                db.execute(
                    "UPDATE video_items SET snapshot_id=?, plays=?, likes=?, comments=?, shares=?, collects=?, "
                    "duration_s=?, cover_path=?, phash=?, error_code=?, error_message=? WHERE id=?",
                    (snapshot_id, item.get("plays"), item.get("likes"), item.get("comments"), item.get("shares"),
                     item.get("collects"), item.get("duration_s"), cover, item.get("phash"),
                     error_code, error_message, existing["id"]),
                )
                continue
            db.execute(
                "INSERT INTO video_items (workspace_id, snapshot_id, platform, video_id, url, author_id, author_name, "
                "author_handle, fans_cnt, duration_s, plays, likes, comments, shares, collects, interaction_rate, "
                "pub_time, title, hashtags, product_id, product_title, product_price, product_currency, category_name, "
                "cover_url, cover_path, phash, score, source, license_note, collected_at, error_code, error_message, "
                "is_test, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
                (ws, snapshot_id, item.get("platform") or "tiktok", item.get("video_id"), item.get("url"),
                 item.get("author_id"), item.get("author_name"), item.get("author_handle"), item.get("fans_cnt"),
                 item.get("duration_s"), item.get("plays"), item.get("likes"), item.get("comments"),
                 item.get("shares"), item.get("collects"), item.get("interaction_rate"), item.get("pub_time"),
                 item.get("title"), item.get("hashtags"), item.get("product_id"), item.get("product_title"),
                 item.get("product_price"), item.get("product_currency"), item.get("category_name"),
                 item.get("cover_url"), cover, item.get("phash"), item.get("score"),
                 item.get("source") or "kolsprite_snapshot", item.get("license_note"),
                 item.get("fetched_at") or item.get("created_at"), error_code, error_message, _now()),
            )
            inserted += 1
        if inserted:
            events.emit("video.collect.synced", "video_items", ws,
                        {"synced": inserted, "source": "m5_video_items", "is_test": 1}, actor="system", workspace_id=ws)
    # 如果旧快照批次存在但新表尚没有对应行，也补 batch 记录
    for run in m5_runs:
        _snapshot_row(ws, run["keyword"], run["snapshot"], "ready", run["raw_count"], run["imported"],
                      run["kept"], meta=_json(run["meta_json"], {}))
    refresh_cases(ws)
    rebuild_patterns(ws)
    return status(ws)


def _table_exists(name: str) -> bool:
    return bool(db.query_one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)))


HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"}


def _normalize_cover(data: bytes, ext: str) -> tuple[bytes, str] | None:
    """把浏览器不能直接解码的 HEIF 封面转成 JPEG；失败则按缺封面处理，不写坏图。"""
    if len(data) < 12 or data[4:8] != b"ftyp" or data[8:12] not in HEIF_BRANDS:
        return data, ext
    sips = shutil.which("sips")
    if not sips:
        return None
    with tempfile.TemporaryDirectory(prefix="tt-cover-") as tmp:
        src = Path(tmp) / "src.heic"
        dst = Path(tmp) / "out.jpg"
        src.write_bytes(data)
        try:
            subprocess.run([sips, "-s", "format", "jpeg", str(src), "--out", str(dst)],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return None
        if not dst.exists() or dst.stat().st_size < 1024:
            return None
        return dst.read_bytes(), ".jpg"


def _cover_job(item: dict) -> dict:
    """线程里只做网络/解码，不写库。"""
    local = item.get("_cover_local")
    if local and Path(local).exists():
        data = Path(local).read_bytes()
        ext = Path(local).suffix or ".png"
        return {"ok": True, "data": data, "ext": ext, "phash": phash.phash_bytes(data)}
    if not item.get("cover_url"):
        return {"ok": False, "reason": "快照无封面"}
    fetched = media.fetch_bytes(item["cover_url"], timeout=thresholds.COVER_TIMEOUT_S)
    if not fetched:
        return {"ok": False, "reason": "下载失败（403/防盗链/超时）"}
    data, ctype = fetched
    if len(data) < thresholds.COVER_MIN_BYTES:
        return {"ok": False, "reason": "封面小于 2KB，按抓取失败"}
    normalized = _normalize_cover(data, media.ext_from_url(item["cover_url"], ctype))
    if normalized is None:
        return {"ok": False, "reason": "HEIF 封面转换失败；不写浏览器不能解码的图"}
    data, ext = normalized
    return {"ok": True, "data": data, "ext": ext, "phash": phash.phash_bytes(data)}


def _save_cover(ws: str, item: dict, result: dict) -> tuple[str, str | None]:
    ext = result.get("ext") or ".png"
    digest = (result.get("phash") or "nophash")[:8]
    filename = f"tt_{item['video_id']}_{digest}{ext}"
    saved = media.save_bytes(
        workspace_id=ws, product_id=None, kind="thumb", filename=filename, data=result["data"],
        origin="tiktok", license_note=snapshot_fs.LICENSE_NOTE,
        phash_value=result.get("phash"), is_test=True,
    )
    return saved["path"], result.get("phash")


def _sync_snapshot_kept(ws: str, snapshot_id: int | None = None) -> None:
    """按 snapshot_id 统计 kept=1，绝不拿 imported 冒充 kept。"""
    if snapshot_id is not None:
        n = int((db.query_one(
            "SELECT COUNT(*) AS n FROM video_items WHERE workspace_id=? AND snapshot_id=? AND kept=1",
            (ws, snapshot_id),
        ) or {}).get("n") or 0)
        db.execute("UPDATE video_snapshots SET kept_count=?, updated_at=? WHERE id=?",
                   (n, _now(), snapshot_id))
        return
    rows = db.query(
        "SELECT snapshot_id, COUNT(*) AS n, SUM(CASE WHEN kept=1 THEN 1 ELSE 0 END) AS k "
        "FROM video_items WHERE workspace_id=? AND snapshot_id IS NOT NULL GROUP BY snapshot_id",
        (ws,),
    )
    for row in rows:
        db.execute("UPDATE video_snapshots SET kept_count=?, updated_at=? WHERE id=?",
                   (int(row.get("k") or 0), _now(), row["snapshot_id"]))


def run_dedupe(ws: str, actor: str = "api", emit_event: bool = True, refresh: bool = True) -> dict:
    """对全量条目跑三重判重；补结构标签/分数，但不动来源指标。"""
    schema.ensure()
    rows = db.query(
        "SELECT id, title, duration_s, product_title, author_id, phash, template_key, score, "
        "plays, likes, shares FROM video_items WHERE workspace_id=?", (ws,),
    )
    items: list[dict] = []
    for row in rows:
        template = row.get("template_key") or dedupe.classify_template(
            row.get("title") or "", row.get("duration_s"), bool(row.get("product_title")))
        score = row.get("score")
        if score is None:
            score = dedupe.score_item(row.get("plays"), row.get("likes"), row.get("shares"))
        items.append({
            "id": int(row["id"]), "author_id": row.get("author_id") or "",
            "duration_s": row.get("duration_s"), "phash": row.get("phash") or "",
            "template_key": template, "score": float(score or 0),
        })
    result = dedupe.dedupe_rows(items)
    updates = []
    for item in items:
        decision = result["decisions"][item["id"]]
        updates.append((
            1 if decision["kept"] else 0,
            decision["dup_of"] or None,
            decision["reason"],
            item["template_key"],
            item["score"],
            item["id"], ws,
        ))
    db.execute_many(
        "UPDATE video_items SET kept=?, dup_of=?, dedupe_reason=?, template_key=?, score=COALESCE(score, ?) "
        "WHERE id=? AND workspace_id=?", updates,
    )
    _sync_snapshot_kept(ws)
    if refresh:
        refresh_cases(ws)
        rebuild_patterns(ws)
    stats = {
        "items": len(items), "kept": result["kept"], "dup": result["dup"],
        "capped": result["capped"], "degraded": result["degraded"],
        "thresholds": result["thresholds"],
    }
    if emit_event:
        events.emit("video.dedupe.run", "workspace", ws, stats, actor=actor, workspace_id=ws)
    return stats


def import_snapshot(ws: str, snapshot_ref: str, keyword: str | None = None, limit: int | None = None,
                    download_covers: bool = False, actor: str = "api") -> dict:
    """从 data/collect 的公开快照导入；可选下载封面/算 pHash，不生成任何指标。"""
    schema.ensure()
    path = snapshot_fs.resolve(snapshot_ref)
    data = snapshot_fs.load(path)
    items_raw = data["list"]
    if limit:
        items_raw = items_raw[: max(1, int(limit))]
    keyword = (keyword or snapshot_fs.keyword_from_name(path.name)).strip()

    normalized: list[dict] = []
    skipped_no_id = 0
    skipped_no_url = 0
    for raw in items_raw:
        item, skip = snapshot_fs.normalize(raw, keyword)
        if skip == snapshot_fs.SKIP_NO_ID:
            skipped_no_id += 1
            continue
        if skip == snapshot_fs.SKIP_NO_URL:
            skipped_no_url += 1
            continue
        if item is not None:
            normalized.append(item)

    old_map = {
        row["video_id"]: row
        for row in db.query(
            "SELECT id, video_id, cover_path, cover_source, phash FROM video_items WHERE workspace_id=?", (ws,)
        )
    }
    pending: list[dict] = []
    for item in normalized:
        old = old_map.get(item["video_id"])
        if old and old.get("cover_path") and Path(old["cover_path"]).exists():
            item["_cover_local"] = old["cover_path"]
            if old.get("phash"):
                item["_cover_path"] = old["cover_path"]
                item["_cover_phash"] = old["phash"]
            else:
                pending.append(item)
        elif download_covers and item.get("cover_url"):
            pending.append(item)

    cover_results: dict[str, dict] = {}
    if pending:
        with ThreadPoolExecutor(max_workers=thresholds.COVER_WORKERS) as pool:
            futures = {pool.submit(_cover_job, item): item for item in pending}
            for future, item in futures.items():
                try:
                    cover_results[item["video_id"]] = future.result()
                except Exception:  # noqa: BLE001 - 单张失败不影响整批
                    cover_results[item["video_id"]] = {"ok": False, "reason": "封面处理异常"}

    snapshot = _snapshot_row(
        ws, keyword, path.name, "ready", len(items_raw), 0, 0,
        meta={"path": str(path), "total": data["total"], "download_covers": bool(download_covers)},
        adapter="snapshot_file",
    )
    snapshot_id = snapshot.get("id")
    imported = 0
    inserted = 0
    updated = 0
    covers_ok = 0
    covers_miss = 0
    for item in normalized:
        vid = item["video_id"]
        cover_path = item.pop("_cover_path", None)
        cover_phash = item.pop("_cover_phash", None)
        result = cover_results.get(vid)
        if not cover_path and result and result.get("ok"):
            try:
                cover_path, cover_phash = _save_cover(ws, item, result)
                covers_ok += 1
            except Exception:  # noqa: BLE001
                cover_path, cover_phash = None, None
                covers_miss += 1
        elif not cover_path:
            covers_miss += 1
        else:
            covers_ok += 1

        existing = old_map.get(vid)
        cover_source = "missing"
        if cover_path:
            previous_source = (existing or {}).get("cover_source") or ""
            cover_source = previous_source if previous_source in ("tiktok_cover", "first_frame") else "tiktok_cover"
            error_code = None
            error_message = None
        elif item.get("cover_url") and download_covers:
            error_code = "E_COLLECT_COVER_FETCH_FAILED"
            error_message = f"封面抓取失败：{(result or {}).get('reason') or 'CDN 拒绝'}；未生成占位图"
        elif item.get("cover_url"):
            error_code = "E_COLLECT_COVER_MISSING"
            error_message = "快照有封面 URL，但本次未下载；不把外链当本地封面"
        else:
            error_code = "E_COLLECT_COVER_MISSING"
            error_message = "快照未提供封面 URL；指标保留，封面标缺失"

        item["template_key"] = dedupe.classify_template(item["title"], item["duration_s"], item["has_product"])
        item["score"] = dedupe.score_item(item["plays"], item["likes"], item["shares"])
        now = _now()
        tags = item.get("hashtags") or ""
        raw_json = json.dumps(item["raw"], ensure_ascii=False, default=str)[:20000]

        fields = {
            "snapshot_id": snapshot_id, "platform": item["platform"], "video_id": vid,
            "url": item["url"], "author": item["author_name"], "author_id": item["author_id"],
            "author_name": item["author_name"], "author_handle": item["author_handle"],
            "author_followers": item["fans_cnt"], "fans_cnt": item["fans_cnt"],
            "duration_s": item["duration_s"], "plays": item["plays"], "likes": item["likes"],
            "comments": item["comments"], "shares": item["shares"], "saves": item["collects"],
            "collects": item["collects"], "interaction_rate": item["interaction_rate"],
            "pub_time": item["pub_time"], "posted_at": item["pub_time"], "title": item["title"],
            "caption": item["title"], "hashtags": tags,
            "hashtags_json": json.dumps([t for t in tags.split() if t], ensure_ascii=False),
            "product_id": item["product_id"], "product_title": item["product_title"],
            "product_price": item["product_price"], "product_currency": item["product_currency"],
            "category_name": item["category_name"], "cover_url": item["cover_url"],
            "cover_source": cover_source, "cover_path": cover_path, "phash": cover_phash, "score": item["score"],
            "heat_score": item["score"], "template_key": item["template_key"], "kept": 1,
            "dup_of": None, "dedupe_reason": "", "source": "kolsprite_snapshot",
            "license_note": snapshot_fs.LICENSE_NOTE, "collected_at": now,
            "error_code": error_code, "error_message": error_message, "raw_json": raw_json,
        }
        if existing and existing.get("id"):
            update_fields = dict(fields)
            set_sql = ", ".join(f"{key}=?" for key in update_fields)
            db.execute(
                f"UPDATE video_items SET {set_sql} WHERE id=? AND workspace_id=?",
                tuple(list(update_fields.values()) + [existing["id"], ws]),
            )
            updated += 1
        else:
            insert_fields = {"workspace_id": ws, **fields}
            columns = list(insert_fields) + ["is_test", "created_at"]
            placeholders = ",".join(["?"] * len(insert_fields) + ["1", "?"])
            db.execute(
                f"INSERT INTO video_items ({', '.join(columns)}) VALUES ({placeholders})",
                tuple(list(insert_fields.values()) + [now]),
            )
            inserted += 1
        imported += 1

    snapshot = _snapshot_row(
        ws, keyword, path.name, "ready", len(items_raw), imported, imported,
        meta={"path": str(path), "total": data["total"], "download_covers": bool(download_covers),
              "skipped_no_id": skipped_no_id, "skipped_no_url": skipped_no_url,
              "covers_ok": covers_ok, "covers_miss": covers_miss},
        adapter="snapshot_file",
    )
    stats = run_dedupe(ws, actor=actor, emit_event=False, refresh=True)
    _sync_snapshot_kept(ws, snapshot.get("id"))
    snapshot = db.query_one("SELECT * FROM video_snapshots WHERE id=?", (snapshot.get("id"),)) or snapshot
    events.emit(
        "video.collect.imported", "video_snapshot", snapshot.get("id"),
        {"snapshot": path.name, "raw": len(items_raw), "imported": imported, "inserted": inserted,
         "updated": updated, "skipped_no_id": skipped_no_id, "skipped_no_url": skipped_no_url,
         "covers_ok": covers_ok, "covers_miss": covers_miss, "kept": stats["kept"], "is_test": 1},
        actor=actor, workspace_id=ws,
    )
    return {
        "snapshot": snapshot, "raw": len(items_raw), "imported": imported,
        "inserted": inserted, "updated": updated,
        "skipped_no_id": skipped_no_id, "skipped_no_url": skipped_no_url,
        "covers_ok": covers_ok, "covers_miss": covers_miss,
        "kept": stats["kept"], "dup": stats["dup"], "capped": stats["capped"],
        "degraded": stats["degraded"], "thresholds": stats["thresholds"],
        "mode": "public_snapshot",
    }



def record_failure(ws: str, keyword: str, error_code: str, error_message: str,
                   snapshot_ref: str | None = None, actor: str = "api") -> dict:
    """失败必须落库；没有指标列，绝不补 0。"""
    schema.ensure()
    row = _snapshot_row(ws, keyword, snapshot_ref or "manual_url", "failed", 0, 0, 0,
                        error_code, error_message, {"attempted": True})
    events.emit("video.collect.failed", "video_snapshot", row.get("id"),
                {"keyword": keyword, "error_code": error_code, "error_message": error_message, "is_test": 1},
                actor=actor, workspace_id=ws)
    return row


def list_snapshots(ws: str | None = None) -> list[dict]:
    schema.ensure()
    ws = ws or current_workspace()
    rows = db.query(
        "SELECT * FROM video_snapshots WHERE workspace_id=? ORDER BY id DESC", (ws,)
    )
    for row in rows:
        row["meta"] = _json(row.get("meta_json"), {})
    return rows


def _missing_fields(row: dict) -> list[str]:
    fields = []
    for key, label in (("plays", "播放"), ("likes", "点赞"), ("comments", "评论"),
                       ("shares", "分享"), ("collects", "收藏"), ("duration_s", "时长"),
                       ("cover_path", "封面"), ("phash", "pHash"), ("product_title", "商品卡")):
        if row.get(key) in (None, ""):
            fields.append(label)
    return fields


def _decorate(rows: list[dict], ws: str) -> list[dict]:
    if not rows:
        return rows
    case_ids = {
        int(r["video_item_id"])
        for r in db.query("SELECT video_item_id FROM video_cases WHERE workspace_id=?", (ws,))
        if r.get("video_item_id") is not None
    }
    for row in rows:
        path = row.get("cover_path")
        row["cover_exists"] = bool(path and Path(path).exists())
        row["cover_version"] = int(Path(path).stat().st_mtime_ns) if row["cover_exists"] else None
        source = row.get("cover_source") or ""
        if not row["cover_exists"]:
            row["cover_source"] = "missing"
        elif source not in ("first_frame", "tiktok_cover"):
            row["cover_source"] = "tiktok_cover"
        row["has_case"] = int(row["id"]) in case_ids
        row["missing_fields"] = _missing_fields(row)
    return rows


def list_items(ws: str | None = None, keyword: str | None = None, page: int = 1, size: int = 50,
               filters: dict | None = None) -> tuple[list[dict], int]:
    schema.ensure()
    ws = ws or current_workspace()
    filters = dict(filters or {})
    if keyword and not filters.get("q"):
        filters["q"] = keyword
    page = max(1, int(page or 1))
    size = max(1, min(5000, int(size or 50)))

    where = "WHERE workspace_id=?"
    params: list[Any] = [ws]
    q = str(filters.get("q") or "").strip()
    if q:
        where += (" AND (title LIKE ? OR author_name LIKE ? OR author_handle LIKE ? "
                  "OR product_title LIKE ? OR category_name LIKE ? OR hashtags LIKE ?)")
        like = f"%{q}%"
        params += [like, like, like, like, like, like]
    if filters.get("snapshot_id"):
        where += " AND snapshot_id=?"
        params.append(int(filters["snapshot_id"]))
    category = str(filters.get("category") or "").strip()
    if category:
        if category in ("未分类", "uncategorized"):
            where += " AND (category_name IS NULL OR category_name='')"
        else:
            where += " AND category_name=?"
            params.append(category)
    cover = str(filters.get("cover") or "all")
    if cover == "missing":
        where += " AND (cover_path IS NULL OR cover_path='')"
    elif cover == "ok":
        where += " AND cover_path IS NOT NULL AND cover_path!=''"
    product = str(filters.get("product") or "all")
    if product == "yes":
        where += " AND product_title IS NOT NULL AND product_title!=''"
    elif product == "no":
        where += " AND (product_title IS NULL OR product_title='')"
    dedupe_filter = str(filters.get("dedupe") or "all")
    if dedupe_filter == "kept":
        where += " AND kept=1"
    elif dedupe_filter == "dup":
        where += " AND kept=0 AND dup_of IS NOT NULL"
    elif dedupe_filter == "capped":
        where += " AND kept=0 AND dup_of IS NULL"
    for key, col in (("min_plays", "plays"), ("min_likes", "likes")):
        value = filters.get(key)
        if value not in (None, ""):
            try:
                where += f" AND {col} >= ?"
                params.append(max(0, int(value)))
            except (TypeError, ValueError):
                pass

    total = int((db.query_one(f"SELECT COUNT(*) AS n FROM video_items {where}", tuple(params)) or {}).get("n") or 0)
    sort_map = {
        "plays": "COALESCE(plays,0)", "likes": "COALESCE(likes,0)",
        "comments": "COALESCE(comments,0)", "shares": "COALESCE(shares,0)",
        "collects": "COALESCE(collects,0)", "interaction_rate": "COALESCE(interaction_rate,0)",
        "duration_s": "COALESCE(duration_s,0)", "collected_at": "COALESCE(collected_at,'')",
        "id": "id",
    }
    sort = sort_map.get(str(filters.get("sort") or "plays"), "COALESCE(plays,0)")
    order = "ASC" if str(filters.get("order") or "desc").lower() == "asc" else "DESC"
    rows = db.query(
        f"SELECT * FROM video_items {where} ORDER BY {sort} {order}, id DESC LIMIT ? OFFSET ?",
        tuple(params + [size, (page - 1) * size]),
    )
    return _decorate(rows, ws), total


def facets(ws: str | None = None) -> dict:
    schema.ensure()
    ws = ws or current_workspace()
    categories = db.query(
        "SELECT COALESCE(NULLIF(category_name,''),'未分类') AS name, COUNT(*) AS count "
        "FROM video_items WHERE workspace_id=? GROUP BY 1 ORDER BY count DESC, name",
        (ws,),
    )
    snapshots = db.query(
        "SELECT s.id, s.snapshot_ref, s.keyword, s.status, s.imported_count, s.kept_count, "
        "COUNT(i.id) AS item_count FROM video_snapshots s "
        "LEFT JOIN video_items i ON i.snapshot_id=s.id AND i.workspace_id=s.workspace_id "
        "WHERE s.workspace_id=? GROUP BY s.id ORDER BY s.id DESC", (ws,),
    )
    agg = db.query_one(
        "SELECT COUNT(*) AS all_count, "
        "SUM(CASE WHEN kept=1 THEN 1 ELSE 0 END) AS kept, "
        "SUM(CASE WHEN kept=0 AND dup_of IS NOT NULL THEN 1 ELSE 0 END) AS dup, "
        "SUM(CASE WHEN kept=0 AND dup_of IS NULL THEN 1 ELSE 0 END) AS capped, "
        "SUM(CASE WHEN cover_path IS NOT NULL AND cover_path!='' THEN 1 ELSE 0 END) AS cover_ok, "
        "SUM(CASE WHEN cover_path IS NULL OR cover_path='' THEN 1 ELSE 0 END) AS cover_missing, "
        "SUM(CASE WHEN product_title IS NOT NULL AND product_title!='' THEN 1 ELSE 0 END) AS product_yes, "
        "SUM(CASE WHEN phash IS NULL OR phash='' THEN 1 ELSE 0 END) AS hash_missing "
        "FROM video_items WHERE workspace_id=?", (ws,),
    ) or {}
    counts = {key: int(agg.get(key) or 0) for key in
              ("all_count", "kept", "dup", "capped", "cover_ok", "cover_missing", "product_yes", "hash_missing")}
    counts["all"] = counts.pop("all_count")
    return {"categories": categories, "snapshots": snapshots, "counts": counts}


def export_rows(ws: str | None = None, filters: dict | None = None) -> list[dict]:
    rows, _ = list_items(ws, page=1, size=5000, filters=filters)
    return rows


def cover_backfill(ws: str, limit: int = 40) -> dict:
    """只补本地缺封面/缺哈希；每批默认 40，失败保留原因，不写占位图。"""
    schema.ensure()
    limit = max(1, min(200, int(limit or 40)))
    rows = db.query(
        "SELECT * FROM video_items WHERE workspace_id=? AND "
        "((cover_path IS NULL OR cover_path='') OR (phash IS NULL OR phash='')) "
        "ORDER BY (CASE WHEN cover_path IS NULL OR cover_path='' THEN 0 ELSE 1 END), id",
        (ws,),
    )
    candidates: list[dict] = []
    for row in rows:
        if row.get("cover_path") and Path(row["cover_path"]).exists():
            candidates.append(row)
        elif row.get("cover_url"):
            candidates.append(row)
        if len(candidates) >= limit:
            break

    jobs = []
    for row in candidates:
        jobs.append({
            "video_id": str(row["video_id"]),
            "_cover_local": row.get("cover_path") if row.get("cover_path") and Path(row["cover_path"]).exists() else None,
            "cover_url": row.get("cover_url") or "",
        })

    results: dict[str, dict] = {}
    if jobs:
        with ThreadPoolExecutor(max_workers=thresholds.COVER_WORKERS) as pool:
            futures = {pool.submit(_cover_job, item): item for item in jobs}
            for future, item in futures.items():
                try:
                    results[item["video_id"]] = future.result()
                except Exception:  # noqa: BLE001
                    results[item["video_id"]] = {"ok": False, "reason": "封面处理异常"}

    ok = 0
    miss = 0
    samples = []
    for row in candidates:
        vid = str(row["video_id"])
        result = results.get(vid) or {"ok": False, "reason": "没有可用的封面 URL"}
        if result.get("ok"):
            try:
                path, hash_value = _save_cover(ws, {"video_id": vid}, result)
                source = row.get("cover_source") or ""
                if source not in ("first_frame", "tiktok_cover"):
                    source = "tiktok_cover"
                db.execute(
                    "UPDATE video_items SET cover_path=?, phash=?, cover_source=?, error_code=NULL, error_message=NULL WHERE id=? AND workspace_id=?",
                    (path, hash_value, source, row["id"], ws),
                )
                ok += 1
                samples.append({"id": row["id"], "ok": True, "reason": ""})
            except Exception:  # noqa: BLE001
                miss += 1
                samples.append({"id": row["id"], "ok": False, "reason": "落盘失败"})
        else:
            reason = result.get("reason") or "抓取失败"
            if row.get("cover_url"):
                db.execute(
                    "UPDATE video_items SET cover_source='missing', error_code=?, error_message=? WHERE id=? AND workspace_id=?",
                    ("E_COLLECT_COVER_FETCH_FAILED", f"封面抓取失败：{reason}；未生成占位图", row["id"], ws),
                )
            miss += 1
            samples.append({"id": row["id"], "ok": False, "reason": reason})

    if ok:
        run_dedupe(ws, actor="api", emit_event=False, refresh=True)
    remaining = int((db.query_one(
        "SELECT COUNT(*) AS n FROM video_items WHERE workspace_id=? AND (cover_path IS NULL OR cover_path='')",
        (ws,),
    ) or {}).get("n") or 0)
    return {"attempted": len(candidates), "ok": ok, "miss": miss, "remaining": remaining, "samples": samples}



def get_item(ws: str, item_id: int) -> dict:
    row = db.query_one("SELECT * FROM video_items WHERE workspace_id=? AND id=?", (ws, item_id))
    if not row:
        raise NotFound("视频样本不存在", "从采集台列表取 id", code="E_VIDEO_ITEM_NOT_FOUND")
    return _decorate([row], ws)[0]


def cover_path(ws: str, item_id: int) -> str:
    row = get_item(ws, item_id)
    path = row.get("cover_path")
    if not path or not Path(path).exists():
        raise NotFound("这条样本没有本地封面", "保留 error_code=E_COLLECT_COVER_MISSING，不用占位图冒充",
                       code="E_VIDEO_COVER_MISSING")
    return path


def _build_case(ws: str, item: dict) -> dict:
    title = item.get("title") or ""
    hook = _first_sentence(title)
    structure = [
        {"range": "0-3s", "job": "公开标题给出的开场/痛点", "evidence": hook,
         "inferred": True},
        {"range": "3-15s", "job": "单镜头商品演示（未逐帧审看，按元数据推断）",
         "evidence": item.get("product_title") or "无商品卡", "inferred": True},
        {"range": "15-30s", "job": "利益点收束与商品卡入口", "evidence": "TikTok 商品卡/标题",
         "inferred": True},
    ]
    selling = [
        {"point": "商品卡事实", "value": item.get("product_title") or "无", "source": "public_metadata"},
        {"point": "公开播放/点赞", "value": f"{item.get('plays') or '缺失'} / {item.get('likes') or '缺失'}",
         "source": "public_metrics"},
        {"point": "封面/pHash", "value": "有" if item.get("phash") else "缺失", "source": "public_cover"},
    ]
    evidence = [
        {"kind": "public_url", "value": item.get("url")},
        {"kind": "title_quote", "value": title},
        {"kind": "metrics", "value": {k: item.get(k) for k in ("plays", "likes", "comments", "shares", "collects")}},
    ]
    return {
        "workspace_id": ws,
        "video_item_id": item["id"],
        "product_id": item.get("product_id"),
        "title": title[:180],
        "hook": hook,
        "structure_json": json.dumps(structure, ensure_ascii=False),
        "selling_points_json": json.dumps(selling, ensure_ascii=False),
        "evidence_json": json.dumps(evidence, ensure_ascii=False),
        "cta": "原片未逐帧审看；CTA 仅按公开描述/商品卡推断，不声称看过画面",
        "credibility": "rule_inferred_public_metadata_no_frame_review",
        "score": item.get("score"),
        "created_at": _now(),
        "updated_at": _now(),
        "is_test": 1,
    }


def refresh_cases(ws: str | None = None) -> int:
    schema.ensure()
    ws = ws or current_workspace()
    items = db.query(
        "SELECT * FROM video_items WHERE workspace_id=? AND plays IS NOT NULL AND kept=1 "
        "ORDER BY COALESCE(score,0) DESC, COALESCE(plays,0) DESC LIMIT ?",
        (ws, CASE_LIMIT),
    )
    keep_ids = {int(item["id"]) for item in items}
    for old in db.query("SELECT id, video_item_id FROM video_cases WHERE workspace_id=?", (ws,)):
        if old.get("video_item_id") not in keep_ids:
            db.execute("DELETE FROM video_cases WHERE id=?", (old["id"],))
    for item in items:
        existing = db.query_one("SELECT id FROM video_cases WHERE workspace_id=? AND video_item_id=?", (ws, item["id"]))
        case = _build_case(ws, item)
        if existing:
            db.execute(
                "UPDATE video_cases SET product_id=?, title=?, hook=?, structure_json=?, selling_points_json=?, "
                "evidence_json=?, cta=?, credibility=?, score=?, updated_at=?, is_test=1 WHERE id=?",
                (case["product_id"], case["title"], case["hook"], case["structure_json"],
                 case["selling_points_json"], case["evidence_json"], case["cta"], case["credibility"],
                 case["score"], case["updated_at"], existing["id"]),
            )
        else:
            db.execute(
                "INSERT INTO video_cases (workspace_id, video_item_id, product_id, title, hook, structure_json, "
                "selling_points_json, evidence_json, cta, credibility, score, created_at, updated_at, is_test) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1)",
                (ws, case["video_item_id"], case["product_id"], case["title"], case["hook"], case["structure_json"],
                 case["selling_points_json"], case["evidence_json"], case["cta"], case["credibility"],
                 case["score"], case["created_at"], case["updated_at"]),
            )
    return len(items)


def rebuild_patterns(ws: str | None = None) -> list[dict]:
    schema.ensure()
    ws = ws or current_workspace()
    cases = db.query(
        "SELECT c.*, i.duration_s, i.plays, i.likes, i.comments, i.shares, i.collects "
        "FROM video_cases c JOIN video_items i ON i.id=c.video_item_id WHERE c.workspace_id=? AND i.kept=1 ORDER BY c.id",
        (ws,),
    )
    if not cases:
        return []
    patterns = [
        ("short_form_15_30s", "案例时长 15–30 秒：短平快演示，适合单镜头或两镜头",
         lambda c: c.get("duration_s") is not None and 15 <= float(c["duration_s"]) <= 30),
        ("problem_first_open", "案例标题以问题/反差开场：先给痛点，再给商品",
         lambda c: bool(re.search(r"\b(why|how|stop|need|mistake|didn.t|before|never|clutter)\b",
                                   (c.get("hook") or ""), re.I))),
        ("product_card_attached", "案例带公开商品卡：可从内容直接跳商品",
         lambda c: bool(c.get("product_id"))),
    ]
    rows: list[dict] = []
    for name, definition, predicate in patterns:
        support = [c for c in cases if predicate(c)]
        metrics = {
            "plays": _median([c.get("plays") for c in support]),
            "likes": _median([c.get("likes") for c in support]),
            "comments": _median([c.get("comments") for c in support]),
            "shares": _median([c.get("shares") for c in support]),
            "collects": _median([c.get("collects") for c in support]),
            "duration_s": _median([c.get("duration_s") for c in support]),
        }
        recipe = {"predicate": name, "support_case_ids": [c["id"] for c in support],
                  "window": "top 12 score cases", "no_frame_review": True}
        existing = db.query_one("SELECT id FROM patterns WHERE workspace_id=? AND name=?", (ws, name))
        if existing:
            db.execute(
                "UPDATE patterns SET definition=?, recipe_json=?, support_count=?, median_metrics_json=?, "
                "credibility=?, updated_at=?, is_test=1 WHERE id=?",
                (definition, json.dumps(recipe, ensure_ascii=False), len(support),
                 json.dumps(metrics, ensure_ascii=False), "rule_inferred_public_metadata_no_frame_review",
                 _now(), existing["id"]),
            )
        else:
            db.execute(
                "INSERT INTO patterns (workspace_id, name, definition, recipe_json, support_count, "
                "median_metrics_json, credibility, status, created_at, updated_at, is_test) VALUES (?,?,?,?,?,?,?,?,?,?,1)",
                (ws, name, definition, json.dumps(recipe, ensure_ascii=False), len(support),
                 json.dumps(metrics, ensure_ascii=False), "rule_inferred_public_metadata_no_frame_review",
                 "candidate", _now(), _now()),
            )
        rows.append({"name": name, "definition": definition, "support_count": len(support),
                     "median_metrics": metrics, "recipe": recipe,
                     "credibility": "rule_inferred_public_metadata_no_frame_review"})
    return rows


def list_cases(ws: str | None = None) -> list[dict]:
    schema.ensure()
    ws = ws or current_workspace()
    rows = db.query("SELECT * FROM video_cases WHERE workspace_id=? ORDER BY COALESCE(score,0) DESC, id", (ws,))
    for row in rows:
        row["structure"] = _json(row.get("structure_json"), [])
        row["selling_points"] = _json(row.get("selling_points_json"), [])
        row["evidence"] = _json(row.get("evidence_json"), [])
    return rows


def list_patterns(ws: str | None = None) -> list[dict]:
    schema.ensure()
    ws = ws or current_workspace()
    rows = db.query("SELECT * FROM patterns WHERE workspace_id=? ORDER BY id", (ws,))
    for row in rows:
        row["recipe"] = _json(row.get("recipe_json"), {})
        row["median_metrics"] = _json(row.get("median_metrics_json"), {})
    return rows


def status(ws: str | None = None) -> dict:
    schema.ensure()
    ws = ws or current_workspace()
    snapshot_count = int((db.query_one("SELECT COUNT(*) AS n FROM video_snapshots WHERE workspace_id=?", (ws,)) or {}).get("n") or 0)
    agg = db.query_one(
        "SELECT COUNT(*) AS all_count, "
        "SUM(CASE WHEN kept=1 THEN 1 ELSE 0 END) AS kept, "
        "SUM(CASE WHEN kept=0 AND dup_of IS NOT NULL THEN 1 ELSE 0 END) AS dup, "
        "SUM(CASE WHEN kept=0 AND dup_of IS NULL THEN 1 ELSE 0 END) AS capped, "
        "SUM(CASE WHEN cover_path IS NOT NULL AND cover_path!='' THEN 1 ELSE 0 END) AS cover_ok, "
        "SUM(CASE WHEN cover_path IS NULL OR cover_path='' THEN 1 ELSE 0 END) AS missing_cover, "
        "SUM(CASE WHEN phash IS NULL OR phash='' THEN 1 ELSE 0 END) AS hash_missing "
        "FROM video_items WHERE workspace_id=?", (ws,),
    ) or {}
    item_count = int(agg.get("all_count") or 0)
    cover_ok = int(agg.get("cover_ok") or 0)
    failed = db.query(
        "SELECT id, keyword, snapshot_ref, error_code, error_message, created_at FROM video_snapshots "
        "WHERE workspace_id=? AND status='failed' ORDER BY id DESC", (ws,)
    )
    return {
        "workspace_id": ws,
        "snapshots": snapshot_count,
        "items": item_count,
        "kept": int(agg.get("kept") or 0),
        "dup": int(agg.get("dup") or 0),
        "capped": int(agg.get("capped") or 0),
        "cover_ok": cover_ok,
        "missing_cover": int(agg.get("missing_cover") or 0),
        "cover_rate": round(cover_ok / item_count, 4) if item_count else 0,
        "hash_missing": int(agg.get("hash_missing") or 0),
        "last_collected_at": (db.query_one(
            "SELECT MAX(collected_at) AS t FROM video_items WHERE workspace_id=?", (ws,)
        ) or {}).get("t"),
        "cases": int((db.query_one("SELECT COUNT(*) AS n FROM video_cases WHERE workspace_id=?", (ws,)) or {}).get("n") or 0),
        "patterns": int((db.query_one("SELECT COUNT(*) AS n FROM patterns WHERE workspace_id=?", (ws,)) or {}).get("n") or 0),
        "failed_snapshots": failed,
        "is_test": 1,
        "source_note": "公开快照：KOLSprite/TikTok 元数据；封面缺失单独标错，不补指标",
    }
