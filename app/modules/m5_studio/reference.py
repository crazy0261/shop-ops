"""Instagram 参考库：采集集 / 样本 / 快照 / pHash 去重 / 版权四档 / 转图组入口。

只用公开快照或用户自己的导出；不抓私密账号、不绕登录。
参考原图只存一份；同一 post_id 再采集只追加 reference_snapshots，不覆盖样本。
"""

from __future__ import annotations

import json
import re
import struct
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import settings
from core import db, events, guard
from core.errors import BadRequest, NotFound
from core.workspace import resolve_workspace
from modules.m0_core.exporter import ExportError, write_csv
from modules.m4_image import media, phash

RIGHTS = ("unknown", "reference_only", "licensed", "owned")
MEDIA_TYPES = ("image", "carousel", "reel", "video")
POST_CODE_RE = re.compile(r"instagram\.com/(?:p|reel|tv)/([A-Za-z0-9_-]+)")
IG_IMAGE_RE = re.compile(r"^(https?://(?:www\.)?instagram\.com/(?:p|reel|tv)/[A-Za-z0-9_-]+)/(?:media|embed)/?\??.*$")
IG_URL_RE = re.compile(r"https?://(?:www\.)?instagram\.com/(?:p|reel|tv)/[A-Za-z0-9_-]+")

ASPECT_LABELS = {0.8: "4:5", 1.0: "1:1", 1.7778: "16:9", 0.5625: "9:16", 1.25: "5:4"}
MEDIA_LABELS = {"image": "Feed", "carousel": "Carousel", "reel": "Reels", "video": "Video"}


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _json(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, default=str)


def _loads(value: Any, default: Any = None):
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _float_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _norm_rights(value: Any) -> str:
    text = str(value or "unknown").strip().lower()
    aliases = {"reference-only": "reference_only", "reference": "reference_only", "public_reference": "reference_only",
               "self": "owned", "authorized": "licensed", "授权": "licensed", "自有": "owned"}
    text = aliases.get(text, text)
    return text if text in RIGHTS else "unknown"


def _norm_media_type(value: Any, post_type: Any = None, media_count: Any = None) -> str:
    text = str(value or "").strip().lower()
    if text in {"image", "photo", "feed", "post"}:
        return "image"
    if text in {"carousel", "album", "sidecar", "multiple"}:
        return "carousel"
    if text in {"reel", "reels", "video"}:
        return "reel"
    try:
        ptype = int(post_type)
    except (TypeError, ValueError):
        ptype = None
    if ptype == 2:
        return "reel"
    if ptype == 1:
        return "image"
    return "image"


def _parse_aspect(value: Any, width: Any = None, height: Any = None) -> float | None:
    if isinstance(value, str) and ":" in value:
        try:
            a, b = value.split(":", 1)
            return round(float(a) / float(b), 4)
        except (TypeError, ValueError, ZeroDivisionError):
            pass
    number = _float_or_none(value)
    if number and 0 < number < 10:
        return round(number, 4)
    w, h = _float_or_none(width), _float_or_none(height)
    if w and h:
        return round(w / h, 4)
    return None


def _aspect_label(value: Any) -> str:
    number = _float_or_none(value)
    if not number:
        return "未核"
    for known, label in ASPECT_LABELS.items():
        if abs(number - known) <= 0.02:
            return label
    return f"{number:.2f}:1"


def _tags(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            value = _loads(text, [])
        else:
            return ",".join(t.strip().lstrip("#") for t in re.split(r",|#|\s+", text) if t.strip()) or None
    if not isinstance(value, (list, tuple)):
        return str(value)
    out = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("name") or item.get("tag") or item.get("text")
        if not item:
            continue
        text = str(item).strip().lstrip("#")
        if text and text not in out:
            out.append(text)
    return ",".join(out) or None


def _image_size(data: bytes) -> tuple[int | None, int | None]:
    """不装 Pillow：够用的 PNG / JPEG 头解析；其它格式返回未知。"""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            i += 2
            if marker in (0xD8, 0xD9):
                continue
            if i + 2 > len(data):
                break
            length = struct.unpack(">H", data[i:i + 2])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if i + 7 <= len(data):
                    h, w = struct.unpack(">HH", data[i + 3:i + 7])
                    return w, h
                break
            i += max(length, 2)
    return None, None


def _safe_file_name(shortcode: str, ext: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", shortcode or "item")[:80]
    return f"ig_{safe}{ext}"


def _img_url(url: str | None) -> str | None:
    if not url:
        return None
    match = IG_IMAGE_RE.match(url)
    if match:
        return f"{match.group(1)}/media/?size=l"
    return url


def _find_phash_dupe(ws: str, value: str, exclude_id: int | None = None) -> tuple[dict | None, int | None]:
    if not value:
        return None, None
    rows = db.query(
        "SELECT id, post_id, phash, local_path FROM reference_items "
        "WHERE workspace_id = ? AND phash IS NOT NULL AND phash != '' AND id != ?",
        (ws, exclude_id or -1),
    )
    best = None
    best_distance = None
    for row in rows:
        try:
            distance = phash.hamming(value, row["phash"])
        except Exception:  # noqa: BLE001 - 坏 pHash 不拖垮整批
            continue
        if distance <= 8 and (best_distance is None or distance < best_distance):
            best, best_distance = row, distance
    return best, best_distance


def _ensure_collection(ws: str, payload: dict) -> int:
    cid = _int_or_none(payload.get("collection_id"))
    if cid:
        row = db.query_one(
            "SELECT * FROM reference_collections WHERE id = ? AND workspace_id = ?",
            (cid, ws),
        )
        if not row:
            raise NotFound(f"采集集不存在：{cid}", "先建采集集，或不要传 collection_id")
        return cid
    name = str(payload.get("collection_name") or payload.get("name") or "").strip()
    if not name:
        raise BadRequest("缺少采集集名称", "传 collection_name，或传已有 collection_id")
    return int(create_collection({"name": name, "keyword": payload.get("keyword"), "source": payload.get("source")}, ws=ws)["id"])


def _create_reference_asset(ws: str, item_path: Path, data: bytes, rights: str, phash_value: str | None) -> int | None:
    """参考原图登记到 media_assets(status=source)，只登记一次。"""
    row = db.query_one(
        "SELECT id FROM media_assets WHERE workspace_id = ? AND path = ?",
        (ws, str(item_path)),
    )
    if row:
        return int(row["id"])
    asset_id = db.execute(
        "INSERT INTO media_assets "
        "(workspace_id, product_id, kind, path, phash, origin, license_note, is_test, created_at, updated_at, status, rights_status) "
        "VALUES (?, NULL, 'image', ?, ?, 'instagram', ?, 1, ?, ?, 'source', ?)",
        (ws, str(item_path), phash_value, "公开 Instagram 参考样本；只拆结构，不复用画面。",
         _now(), _now(), rights),
    )
    return asset_id


def _insert_snapshot(ws: str, item_id: int, payload: dict, source: str, raw: dict | None = None) -> None:
    db.execute(
        "INSERT INTO reference_snapshots "
        "(workspace_id, item_id, query, like_count, comment_count, save_count, share_count, heat_score, captured_at, source, raw_json, is_test, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
        (ws, item_id, payload.get("query") or raw.get("query") if raw else None,
         _int_or_none(payload.get("like_count")), _int_or_none(payload.get("comment_count")),
         _int_or_none(payload.get("save_count")), _int_or_none(payload.get("share_count")),
         _float_or_none(payload.get("heat_score")), _now(), source,
         _json(payload.get("raw_json") or raw), _now()),
    )


def create_collection(payload: dict, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    name = str(payload.get("name") or payload.get("keyword") or "").strip()
    if not name:
        raise BadRequest("采集集名称不能为空", "给一个关键词，如 home organization")
    keyword = str(payload.get("keyword") or name).strip()
    source = str(payload.get("source") or "public_snapshot").strip()
    queries = payload.get("queries_json") or payload.get("queries") or [keyword]
    if isinstance(queries, str):
        queries = [queries]
    col_id = db.execute(
        "INSERT INTO reference_collections "
        "(workspace_id, collection_id, name, queries_json, status, import_status, import_total, import_done, is_test, created_at, updated_at, keyword, source) "
        "VALUES (?, ?, ?, ?, 'collecting', 'idle', 0, 0, 1, ?, ?, ?, ?)",
        (ws, f"col_{datetime.now().strftime('%Y%m%d%H%M%S')}", name, _json(queries),
         _now(), _now(), keyword, source),
    )
    events.emit("reference.collection_created", "reference_collection", col_id,
                {"name": name, "keyword": keyword, "source": source}, actor="api", workspace_id=ws)
    return get_collection(col_id, ws=ws)


def list_collections(ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    rows = db.query(
        "SELECT c.*, "
        "  (SELECT COUNT(*) FROM reference_items i WHERE i.workspace_id = c.workspace_id AND i.collection_id = c.id) AS item_count, "
        "  (SELECT COUNT(*) FROM reference_items i WHERE i.workspace_id = c.workspace_id AND i.collection_id = c.id AND i.duplicate_of_item_id IS NOT NULL) AS duplicate_count, "
        "  (SELECT COUNT(*) FROM reference_items i WHERE i.workspace_id = c.workspace_id AND i.collection_id = c.id AND i.local_path IS NOT NULL) AS with_image_count "
        "FROM reference_collections c WHERE c.workspace_id = ? ORDER BY c.created_at DESC",
        (ws,),
    )
    return {"collections": [_collection_out(r) for r in rows]}


def _collection_out(row: dict) -> dict:
    out = dict(row)
    out["queries"] = _loads(row.get("queries_json"), [])
    out["keyword"] = row.get("keyword") or (out["queries"][0] if out["queries"] else row["name"])
    out["source"] = row.get("source") or "public_snapshot"
    out["progress"] = {
        "total": int(row.get("import_total") or 0),
        "done": int(row.get("import_done") or 0),
        "status": row.get("import_status") or "idle",
    }
    return out


def get_collection(collection_id: int, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    row = db.query_one(
        "SELECT c.*, "
        "  (SELECT COUNT(*) FROM reference_items i WHERE i.workspace_id = c.workspace_id AND i.collection_id = c.id) AS item_count, "
        "  (SELECT COUNT(*) FROM reference_items i WHERE i.workspace_id = c.workspace_id AND i.collection_id = c.id AND i.duplicate_of_item_id IS NOT NULL) AS duplicate_count, "
        "  (SELECT COUNT(*) FROM reference_items i WHERE i.workspace_id = c.workspace_id AND i.collection_id = c.id AND i.local_path IS NOT NULL) AS with_image_count "
        "FROM reference_collections c WHERE c.id = ? AND c.workspace_id = ?",
        (int(collection_id), ws),
    )
    if not row:
        raise NotFound(f"采集集不存在：{collection_id}", "刷新列表，或重新建一个采集集")
    out = _collection_out(row)
    out["media_breakdown"] = {
        r["media_type"] or "unknown": int(r["n"]) for r in db.query(
            "SELECT media_type, COUNT(*) AS n FROM reference_items "
            "WHERE workspace_id = ? AND collection_id = ? GROUP BY media_type",
            (ws, int(collection_id)),
        )
    }
    out["rights_breakdown"] = {
        r["rights_status"] or "unknown": int(r["n"]) for r in db.query(
            "SELECT rights_status, COUNT(*) AS n FROM reference_items "
            "WHERE workspace_id = ? AND collection_id = ? GROUP BY rights_status",
            (ws, int(collection_id)),
        )
    }
    return out


def import_batch(payload: dict, ws: str | None = None) -> dict:
    """批量导样本。items 里的字段来自公开快照/用户导出；local_path 可选。"""
    ws = ws or resolve_workspace()
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        raise BadRequest("items 为空", "传公开快照的 items 数组；每条至少 post_id 或 post_url")
    if len(items) > 500:
        raise BadRequest("单次导入最多 500 条", "拆成多批，避免长事务锁库")
    collection_name = payload.get("collection_name")
    try:
        cid = _ensure_collection(ws, {"collection_id": payload.get("collection_id"),
                                      "collection_name": collection_name,
                                      "name": collection_name,
                                      "keyword": payload.get("keyword"),
                                      "source": payload.get("source")})
    except BadRequest:
        cid = create_collection({"name": collection_name or payload.get("keyword") or "未命名采集集",
                                 "keyword": payload.get("keyword"), "source": payload.get("source")}, ws=ws)["id"]
    batch = str(payload.get("batch_ref") or f"import_{datetime.now().strftime('%Y%m%d%H%M%S')}")
    download = payload.get("download_images", True)
    results = []
    created = 0
    snapshots = 0
    for raw in items:
        try:
            result = _ingest_item(raw, ws=ws, collection_id=cid, download=download, source=batch,
                                  default_rights=payload.get("default_rights_status") or "unknown")
            results.append({"post_id": result.get("post_id"), "ok": True, "action": result.get("action"),
                            "item_id": result.get("id"), "duplicate_of_item_id": result.get("duplicate_of_item_id"),
                            "image": bool(result.get("local_path"))})
            created += 1 if result.get("action") == "created" else 0
            snapshots += 1
        except Exception as exc:  # noqa: BLE001 - 单条失败不拖垮整批
            results.append({"post_id": raw.get("post_id") or raw.get("shortcode"), "ok": False,
                            "error": str(getattr(exc, "message", exc))[:300]})
    db.execute(
        "UPDATE reference_collections SET status='done', import_status='done', import_total=?, import_done=?, updated_at=? "
        "WHERE id = ? AND workspace_id = ?",
        (len(items), len(results), _now(), cid, ws),
    )
    rescore_collection(cid, ws=ws)
    events.emit("reference.imported", "reference_collection", cid,
                {"total": len(items), "ok": sum(1 for r in results if r["ok"]), "created": created,
                 "snapshots": snapshots}, actor="api", workspace_id=ws)
    return {"collection_id": cid, "batch_ref": batch, "total": len(items),
            "ok": sum(1 for r in results if r["ok"]), "failed": sum(1 for r in results if not r["ok"]),
            "created": created, "snapshots": snapshots, "items": results}


def _ingest_item(raw: dict, ws: str, collection_id: int, download: bool, source: str,
                 default_rights: str = "unknown") -> dict:
    if not isinstance(raw, dict):
        raise BadRequest("样本必须是对象", "检查快照 JSON")
    post_url = str(raw.get("post_url") or raw.get("url") or "").strip()
    shortcode = str(raw.get("shortcode") or "").strip()
    if not shortcode and post_url:
        match = POST_CODE_RE.search(post_url)
        shortcode = match.group(1) if match else ""
    post_id = str(raw.get("post_id") or raw.get("id") or shortcode or post_url).strip()
    if not post_id:
        raise BadRequest("样本缺 post_id/shortcode", "公开快照每条至少要有 post_id 或 post_url")
    post_url = post_url or (f"https://www.instagram.com/p/{shortcode}/" if shortcode else "")
    rights = _norm_rights(raw.get("rights_status") or raw.get("copyright_status") or default_rights)
    existing = db.query_one(
        "SELECT * FROM reference_items WHERE workspace_id = ? AND post_id = ?",
        (ws, post_id),
    )
    metrics = {
        "like_count": raw.get("like_count", raw.get("likes")),
        "comment_count": raw.get("comment_count", raw.get("comments")),
        "save_count": raw.get("save_count", raw.get("saves")),
        "share_count": raw.get("share_count", raw.get("shares")),
        "heat_score": raw.get("heat_score"),
        "query": raw.get("query") or source,
        "raw_json": raw,
    }
    if existing:
        if rights == "unknown" and existing.get("rights_status"):
            rights = existing["rights_status"]
        _insert_snapshot(ws, int(existing["id"]), metrics, source, raw)
        # 只追加快照；除非原样本无图且本次拿到了图，才补图，不覆盖其它字段
        if not existing.get("local_path"):
            _maybe_attach_image(existing, raw, ws, download, rights)
        return {**existing, "action": "snapshot"}

    local_path = raw.get("local_path")
    ph_value = raw.get("phash")
    width, height = _int_or_none(raw.get("width")), _int_or_none(raw.get("height"))
    data = None
    if local_path and Path(str(local_path)).exists():
        path_obj = Path(str(local_path))
        if media.path_is_under_media(path_obj):
            data = path_obj.read_bytes()
        else:
            raise BadRequest("local_path 必须在 data/media/ 下", "把参考图放到 data/media/<workspace>/reference/ 再导入")
    elif download:
        image_url = _img_url(raw.get("thumbnail_url") or raw.get("display_url") or raw.get("image_url") or post_url)
        got = media.fetch_bytes(image_url) if image_url else None
        if got:
            data = got[0]
    ph_value = ph_value or (phash.phash_bytes(data) if data else None)
    if data and (not width or not height):
        width, height = _image_size(data)
    duplicate, distance = _find_phash_dupe(ws, ph_value, None)
    aspect = _parse_aspect(raw.get("aspect_ratio"), width, height)
    media_type = _norm_media_type(raw.get("media_type"), raw.get("post_type"), raw.get("media_count"))

    stored_path = None
    if data and not duplicate:
        ext = ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
        stored_path = media.media_root() / ws / "reference" / _safe_file_name(shortcode or post_id, ext)
        stored_path.parent.mkdir(parents=True, exist_ok=True)
        stored_path.write_bytes(data)
    elif duplicate and duplicate.get("local_path"):
        stored_path = duplicate["local_path"]
        ph_value = ph_value or duplicate["phash"]

    item_id = db.execute(
        "INSERT INTO reference_items "
        "(workspace_id, collection_id, post_id, shortcode, post_url, account_handle, account_followers, "
        " media_type, media_count, caption, hashtags_json, tagged_products_json, audio_title, "
        " like_count, comment_count, save_count, share_count, posted_at, thumbnail_url, local_path, "
        " width, height, aspect_ratio, phash, heat_score, category_tag, scene_tags, style_tags, color_tags, "
        " rights_status, rights_note, copyright_status, status, is_test, created_at, updated_at, "
        " duplicate_of_item_id, duplicate_distance, source_meta_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, 'new', 1, ?, ?, ?, ?, ?)",
        (ws, collection_id, post_id, shortcode or None, post_url or None, raw.get("account_handle") or raw.get("username"),
         _int_or_none(raw.get("account_followers", raw.get("followers"))), media_type,
         _int_or_none(raw.get("media_count")), raw.get("caption") or raw.get("description"),
         _tags(raw.get("hashtags") or raw.get("hashtags_json")), _json(raw.get("tagged_products")),
         raw.get("audio_title"), _int_or_none(raw.get("like_count", raw.get("likes"))),
         _int_or_none(raw.get("comment_count", raw.get("comments"))),
         _int_or_none(raw.get("save_count", raw.get("saves"))),
         _int_or_none(raw.get("share_count", raw.get("shares"))),
         raw.get("posted_at") or raw.get("date"), raw.get("thumbnail_url") or raw.get("display_url"),
         str(stored_path) if stored_path else None, width, height, aspect,
         ph_value,
         raw.get("category_tag") or raw.get("description_category"), _tags(raw.get("scene_tags")),
         _tags(raw.get("style_tags")), _tags(raw.get("color_tags")),
         rights, raw.get("rights_note") or "公开参考样本：只拆结构，不复用画面；发布前必须重新生成/实拍。",
         rights, _now(), _now(),
         duplicate["id"] if duplicate else None, distance, _json(raw.get("source_meta") or raw)),
    )
    asset_id = None
    if stored_path and data:
        asset_id = _create_reference_asset(ws, Path(stored_path), data, rights, ph_value)
        db.execute("UPDATE reference_items SET media_asset_id = ? WHERE id = ?", (asset_id, item_id))
    _insert_snapshot(ws, item_id, metrics, source, raw)
    events.emit("reference.item_created", "reference_item", item_id,
                {"post_id": post_id, "duplicate_of_item_id": duplicate["id"] if duplicate else None,
                 "rights_status": rights, "media_type": media_type}, actor="api", workspace_id=ws)
    row = get_item(item_id, ws=ws)
    return {**row, "action": "created"}


def _maybe_attach_image(existing: dict, raw: dict, ws: str, download: bool, rights: str) -> None:
    if not download:
        return
    image_url = _img_url(raw.get("thumbnail_url") or raw.get("display_url") or raw.get("image_url") or existing.get("post_url"))
    if not image_url:
        return
    got = media.fetch_bytes(image_url)
    if not got:
        return
    data = got[0]
    ph_value = phash.phash_bytes(data)
    duplicate, distance = _find_phash_dupe(ws, ph_value, int(existing["id"]))
    if duplicate and duplicate.get("local_path"):
        path = Path(duplicate["local_path"])
        db.execute(
            "UPDATE reference_items SET local_path=?, phash=?, duplicate_of_item_id=?, duplicate_distance=?, updated_at=? WHERE id=?",
            (str(path), ph_value, duplicate["id"], distance, _now(), int(existing["id"])),
        )
        return
    ext = ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
    path = media.media_root() / ws / "reference" / _safe_file_name(existing.get("shortcode") or existing["post_id"], ext)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    width, height = _image_size(data)
    asset_id = _create_reference_asset(ws, path, data, rights, ph_value)
    db.execute(
        "UPDATE reference_items SET local_path=?, width=?, height=?, aspect_ratio=?, phash=?, media_asset_id=?, updated_at=? WHERE id=?",
        (str(path), width, height, _parse_aspect(None, width, height), ph_value, asset_id, _now(), int(existing["id"])),
    )


def open_url(payload: dict, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    url = str(payload.get("url") or payload.get("post_url") or "").strip()
    if not IG_URL_RE.search(url) and not re.search(r"[A-Za-z0-9_-]{6,}", url):
        raise BadRequest("不是 Instagram 帖子链接", "贴 https://www.instagram.com/p/<shortcode>/ 或 /reel/ 链接")
    shortcode = ""
    match = POST_CODE_RE.search(url)
    if match:
        shortcode = match.group(1)
    else:
        shortcode = re.sub(r"[^A-Za-z0-9_-]", "", url)[-20:]
    cid = _int_or_none(payload.get("collection_id"))
    if not cid:
        cid = create_collection({"name": payload.get("collection_name") or f"单条精查 · {shortcode}",
                                 "keyword": shortcode, "source": "manual_link"}, ws=ws)["id"]
    result = _ingest_item({
        "post_id": shortcode,
        "shortcode": shortcode,
        "post_url": f"https://www.instagram.com/p/{shortcode}/" if "/p/" not in url else url,
        "thumbnail_url": f"https://www.instagram.com/p/{shortcode}/media/?size=l",
        "account_handle": payload.get("account_handle"),
        "caption": payload.get("caption"),
        "rights_status": payload.get("rights_status") or "reference_only",
        "rights_note": payload.get("rights_note"),
        "media_type": payload.get("media_type"),
        "query": "manual_link",
    }, ws=ws, collection_id=cid, download=payload.get("download_images", True), source="manual_link")
    return {"collection_id": cid, "item": result}


def get_item(item_id: int, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    row = db.query_one("SELECT * FROM reference_items WHERE id = ? AND workspace_id = ?", (int(item_id), ws))
    if not row:
        raise NotFound(f"参考样本不存在：{item_id}", "刷新列表，或重新导入")
    return _item_out(row)


def _item_out(row: dict) -> dict:
    out = dict(row)
    out["media_type_label"] = MEDIA_LABELS.get(out.get("media_type") or "", "Feed")
    out["aspect_label"] = _aspect_label(out.get("aspect_ratio"))
    out["rights_label"] = {
        "unknown": "未知", "reference_only": "仅参考", "licensed": "已授权", "owned": "自有",
    }.get(out.get("rights_status") or "unknown", "未知")
    out["rights_note"] = row.get("rights_note") or ""
    out["is_duplicate"] = bool(row.get("duplicate_of_item_id"))
    out["duplicate_of_item_id"] = row.get("duplicate_of_item_id")
    out["duplicate_distance"] = row.get("duplicate_distance")
    out["tags"] = {
        "category": row.get("category_tag"),
        "scene": [t for t in (row.get("scene_tags") or "").split(",") if t],
        "style": [t for t in (row.get("style_tags") or "").split(",") if t],
        "color": [t for t in (row.get("color_tags") or "").split(",") if t],
        "hook": row.get("hook_tag"),
    }
    out["hashtags"] = [h for h in (row.get("hashtags_json") or "").split(",") if h]
    out["metrics"] = {
        "likes": row.get("like_count"), "comments": row.get("comment_count"),
        "saves": row.get("save_count"), "shares": row.get("share_count"),
        "heat": row.get("heat_score"), "velocity": row.get("velocity_score"),
        "engagement": row.get("engagement_score"), "rank": row.get("rank_score"),
    }
    out["file_url"] = f"/api/v1/m5/reference_file?id={row['id']}" if row.get("local_path") else None
    out["post_url"] = row.get("post_url")
    return out


def list_items(query_args: dict | None = None, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    args = query_args or {}
    sql = "SELECT * FROM reference_items WHERE workspace_id = ?"
    params: list[Any] = [ws]
    if args.get("collection_id"):
        sql += " AND collection_id = ?"
        params.append(int(args["collection_id"]))
    if args.get("rights_status"):
        sql += " AND rights_status = ?"
        params.append(_norm_rights(args["rights_status"]))
    if args.get("media_type"):
        sql += " AND media_type = ?"
        params.append(_norm_media_type(args["media_type"]))
    if args.get("aspect"):
        aspect = _parse_aspect(args["aspect"])
        if aspect:
            sql += " AND aspect_ratio IS NOT NULL AND ABS(aspect_ratio - ?) <= 0.03"
            params.append(aspect)
    if args.get("tag"):
        tag = "%" + str(args["tag"]).strip().lstrip("#") + "%"
        sql += " AND (scene_tags LIKE ? OR style_tags LIKE ? OR color_tags LIKE ? OR hashtags_json LIKE ? OR category_tag LIKE ?)"
        params.extend([tag] * 5)
    if args.get("q"):
        q = "%" + str(args["q"]).strip() + "%"
        sql += " AND (post_id LIKE ? OR caption LIKE ? OR account_handle LIKE ? OR hashtags_json LIKE ?)"
        params.extend([q] * 4)
    if args.get("only_duplicates") in (1, "1", True, "true"):
        sql += " AND duplicate_of_item_id IS NOT NULL"
    order = {
        "heat": "heat_score DESC NULLS LAST, engagement_score DESC NULLS LAST",
        "likes": "like_count DESC NULLS LAST",
        "recent": "posted_at DESC NULLS LAST",
        "phash": "phash ASC",
        "duplicates": "duplicate_of_item_id IS NULL, duplicate_distance ASC",
    }.get(str(args.get("sort") or "heat"), "heat_score DESC NULLS LAST, posted_at DESC NULLS LAST")
    limit = min(max(_int_or_none(args.get("limit")) or 48, 1), 200)
    offset = max(_int_or_none(args.get("offset")) or 0, 0)
    count_row = db.query_one(sql.replace("SELECT * FROM", "SELECT COUNT(*) AS n FROM", 1), params)
    sql += f" ORDER BY {order} LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    rows = db.query(sql, params)
    return {"items": [_item_out(r) for r in rows], "limit": limit, "offset": offset,
            "total": int(count_row["n"]) if count_row else 0}


def item_detail(item_id: int, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    item = get_item(item_id, ws=ws)
    item["snapshots"] = db.query(
        "SELECT * FROM reference_snapshots WHERE workspace_id = ? AND item_id = ? ORDER BY captured_at ASC, id ASC",
        (ws, int(item_id)),
    )
    if item.get("duplicate_of_item_id"):
        item["duplicate_of"] = get_item(int(item["duplicate_of_item_id"]), ws=ws)
    else:
        item["duplicates"] = [
            _item_out(r) for r in db.query(
                "SELECT * FROM reference_items WHERE workspace_id = ? AND duplicate_of_item_id = ? ORDER BY duplicate_distance ASC",
                (ws, int(item_id)),
            )
        ]
    return item


def tag_item(payload: dict, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    item_id = _int_or_none(payload.get("item_id") or payload.get("id"))
    if not item_id:
        raise BadRequest("缺 item_id", "传要打标签的样本 id")
    cols = {
        "category_tag": payload.get("category_tag"),
        "scene_tags": _tags(payload.get("scene_tags")),
        "style_tags": _tags(payload.get("style_tags")),
        "color_tags": _tags(payload.get("color_tags")),
        "hook_tag": payload.get("hook_tag"),
        "status": payload.get("status"),
        "rights_note": payload.get("rights_note"),
    }
    updates = {k: v for k, v in cols.items() if v is not None}
    if not updates:
        raise BadRequest("没有可更新的标签", "传 category_tag / scene_tags / style_tags / hook_tag 之一")
    if "status" in updates and updates["status"] not in {"new", "reviewed", "selected", "discarded", "converted"}:
        raise BadRequest("状态不合法", "new / reviewed / selected / discarded / converted")
    set_sql = ", ".join(f"{k} = ?" for k in updates)
    db.execute(
        f"UPDATE reference_items SET {set_sql}, updated_at = ? WHERE id = ? AND workspace_id = ?",
        (*updates.values(), _now(), item_id, ws),
    )
    events.emit("reference.tagged", "reference_item", item_id, updates, actor="api", workspace_id=ws)
    return get_item(item_id, ws=ws)


def decide(payload: dict, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    item_id = _int_or_none(payload.get("item_id") or payload.get("id"))
    if not item_id:
        raise BadRequest("缺 item_id", "传样本 id")
    row = db.query_one("SELECT * FROM reference_items WHERE id = ? AND workspace_id = ?", (item_id, ws))
    if not row:
        raise NotFound(f"参考样本不存在：{item_id}", "刷新列表")
    rights = _norm_rights(payload.get("rights_status") or row["rights_status"])
    if rights in {"licensed", "owned"}:
        note = str(payload.get("rights_note") or "").strip()
        if not note:
            raise BadRequest("改 licensed/owned 必须写授权备注", "写清来源、授权范围/日期；没有证据就只能 reference_only/unknown")
    status = str(payload.get("status") or row["status"] or "reviewed")
    if status not in {"new", "reviewed", "selected", "discarded", "converted"}:
        raise BadRequest("状态不合法", "new / reviewed / selected / discarded / converted")
    db.execute(
        "UPDATE reference_items SET rights_status=?, copyright_status=?, rights_note=?, status=?, updated_at=? "
        "WHERE id=? AND workspace_id=?",
        (rights, rights, payload.get("rights_note") or row["rights_note"], status, _now(), item_id, ws),
    )
    events.emit("reference.decided", "reference_item", item_id,
                {"rights_status": rights, "status": status}, actor="api", workspace_id=ws)
    out = get_item(item_id, ws=ws)
    if payload.get("to_studio"):
        out["studio_url"] = _studio_url(row, payload.get("product_id"))
    return out


def _studio_url(row: dict, product_id: Any = None) -> str:
    base = f"/pages/图文工作台.html?ref_item_id={row['id']}"
    if product_id:
        base += f"&product_id={product_id}"
    return base


def _aspect_counts(ws: str) -> dict:
    counts: dict[str, int] = {}
    for row in db.query(
        "SELECT aspect_ratio, COUNT(*) AS n FROM reference_items WHERE workspace_id = ? GROUP BY aspect_ratio", (ws,)
    ):
        label = _aspect_label(row["aspect_ratio"])
        counts[label] = counts.get(label, 0) + int(row["n"])
    return counts


def reference_meta(ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    counts = db.query_one(
        "SELECT COUNT(*) AS total, "
        "SUM(CASE WHEN local_path IS NOT NULL THEN 1 ELSE 0 END) AS with_image, "
        "SUM(CASE WHEN duplicate_of_item_id IS NOT NULL THEN 1 ELSE 0 END) AS duplicates, "
        "SUM(CASE WHEN rights_status = 'reference_only' THEN 1 ELSE 0 END) AS reference_only, "
        "SUM(CASE WHEN rights_status = 'unknown' THEN 1 ELSE 0 END) AS unknown, "
        "SUM(CASE WHEN rights_status = 'licensed' THEN 1 ELSE 0 END) AS licensed, "
        "SUM(CASE WHEN rights_status = 'owned' THEN 1 ELSE 0 END) AS owned "
        "FROM reference_items WHERE workspace_id = ?", (ws,)
    ) or {}
    collections = db.query_one(
        "SELECT COUNT(*) AS n FROM reference_collections WHERE workspace_id = ?", (ws,)
    ) or {}
    return {
        "collections": int(collections.get("n") or 0),
        "items": int(counts.get("total") or 0),
        "with_image": int(counts.get("with_image") or 0),
        "duplicates": int(counts.get("duplicates") or 0),
        "rights": {k: int(counts.get(k) or 0) for k in RIGHTS},
        "media_types": {r["media_type"]: int(r["n"]) for r in db.query(
            "SELECT media_type, COUNT(*) AS n FROM reference_items WHERE workspace_id = ? GROUP BY media_type", (ws,)
        )},
        "aspect_ratios": _aspect_counts(ws),
    }


def list_duplicates(ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    rows = db.query(
        "SELECT d.*, o.id AS original_id, o.post_id AS original_post_id, o.account_handle AS original_account "
        "FROM reference_items d JOIN reference_items o ON o.id = d.duplicate_of_item_id "
        "WHERE d.workspace_id = ? ORDER BY d.duplicate_of_item_id, d.duplicate_distance", (ws,)
    )
    groups: dict[int, dict] = {}
    for row in rows:
        gid = int(row["duplicate_of_item_id"])
        group = groups.setdefault(gid, {"original": get_item(gid, ws=ws), "same_images": []})
        group["same_images"].append(_item_out(row))
    return {"groups": list(groups.values()), "count": len(groups)}


def rescore_collection(collection_id: int, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    rows = db.query(
        "SELECT * FROM reference_items WHERE workspace_id = ? AND collection_id = ? ORDER BY id",
        (ws, int(collection_id)),
    )
    if not rows:
        return {"scored": 0}
    engagement_values = []
    for row in rows:
        comps = [row.get("like_count"), row.get("comment_count"), row.get("save_count"), row.get("share_count")]
        if all(v is None for v in comps):
            engagement_values.append(None)
        else:
            engagement_values.append(
                (row.get("like_count") or 0) + 2 * (row.get("comment_count") or 0)
                + 3 * (row.get("save_count") or 0) + 2 * (row.get("share_count") or 0)
            )
    engaged = sorted(v for v in engagement_values if v is not None)
    max_eng = max(engaged) if engaged else None

    def pct(value):
        if value is None or max_eng in (None, 0) or not engaged:
            return None
        below = sum(1 for v in engaged if v <= value)
        return round(below / len(engaged), 4)
    for row, eng in zip(rows, engagement_values):
        heat = pct(eng)
        days = None
        if row.get("posted_at"):
            try:
                dt = datetime.fromisoformat(str(row["posted_at"]).replace("Z", "+00:00"))
                days = max((datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).days, 1)
            except ValueError:
                days = None
        velocity = round(eng / days, 4) if eng is not None and days else None
        rank = None
        if heat is not None:
            rank = round(0.6 * heat + 0.25 * (min((velocity or 0) / max((max_eng or 1) / 30, 1), 1)) + 0.15 * (heat or 0), 4)
        db.execute(
            "UPDATE reference_items SET engagement_score=?, heat_score=?, velocity_score=?, rank_score=?, updated_at=? WHERE id=?",
            (eng, heat, velocity, rank, _now(), row["id"]),
        )
    return {"scored": len(rows), "max_engagement": max_eng}


def export_items(query_args: dict | None = None, ws: str | None = None) -> dict:
    ws = ws or resolve_workspace()
    data = list_items({**(query_args or {}), "limit": 200}, ws=ws)
    rows = data["items"]
    try:
        result = write_csv("P3_Instagram参考库", columns=[
            ("post_id", "post_id"), ("链接", "post_url"), ("账号", "account_handle"), ("caption", "caption"),
            ("媒体类型", "media_type_label"), ("比例", "aspect_label"),
            ("点赞", "metrics.likes"), ("评论", "metrics.comments"), ("收藏", "metrics.saves"),
            ("分享", "metrics.shares"), ("热度", "metrics.heat"), ("版权", "rights_label"),
            ("pHash", "phash"), ("重复指向", "duplicate_of_item_id"), ("本地文件", "local_path"),
        ], rows=rows)
    except ExportError as exc:
        raise BadRequest(str(exc), "检查导出目录可写") from exc
    return result


def file_path(item_id: int, ws: str | None = None) -> tuple[Path, str]:
    ws = ws or resolve_workspace()
    row = db.query_one("SELECT local_path FROM reference_items WHERE id = ? AND workspace_id = ?", (int(item_id), ws))
    if not row or not row.get("local_path"):
        raise NotFound("这张参考图没有本地文件", "重新导入时打开 download_images，或手工补图")
    path = Path(row["local_path"])
    if not path.exists() or not path.is_file() or not media.path_is_under_media(path):
        raise NotFound("参考图文件缺失或不在 data/media 下", "检查 data/media/<workspace>/reference/")
    return path, media.media_mime(path)


def mark_converted(item_id: int, ws: str | None = None) -> None:
    ws = ws or resolve_workspace()
    db.execute(
        "UPDATE reference_items SET status='converted', updated_at=? WHERE id=? AND workspace_id=?",
        (_now(), int(item_id), ws),
    )


__all__ = [
    "RIGHTS", "MEDIA_TYPES", "create_collection", "list_collections", "get_collection",
    "import_batch", "open_url", "list_items", "get_item", "item_detail", "tag_item",
    "decide", "reference_meta", "list_duplicates", "rescore_collection", "export_items",
    "file_path", "mark_converted", "_studio_url",
]
