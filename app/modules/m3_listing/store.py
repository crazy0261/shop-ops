"""W6 v2 Listing 读写：围绕 ch4.2 的 listings / listing_events / tiktok_products。

状态机：draft → precheck → ready → submitted → live / rejected；live 可 paused，paused 可回 ready。
所有流转都写 listing_events，同时保留 core events 供总时间线使用。
"""

from __future__ import annotations

import json
from typing import Any

from core import db, events, workspace as core_workspace
from core.errors import AppError, BadRequest, NotFound

FLOW = {
    "draft": {"precheck"},
    "precheck": {"precheck", "ready", "draft"},
    "ready": {"draft", "submitted", "paused", "precheck"},
    "submitted": {"live", "rejected"},
    "live": {"paused"},
    "paused": {"ready", "draft"},
    "rejected": {"draft"},
}
STATUS_LABELS = {
    "draft": "草稿", "precheck": "预检", "ready": "待提交", "submitted": "已提交",
    "live": "在线", "rejected": "被拒", "paused": "已暂停",
}


def ensure_schema() -> None:
    """确保 P0 的 listings/events 扩展列与 m3 留档表存在；不改 core/db.py。"""
    columns = {row["name"] for row in db.query("PRAGMA table_info(listings)")}
    for name, ddl in (
        ("platform_ref", "ALTER TABLE listings ADD COLUMN platform_ref TEXT"),
        ("category_key", "ALTER TABLE listings ADD COLUMN category_key TEXT"),
        ("readiness_json", "ALTER TABLE listings ADD COLUMN readiness_json TEXT"),
    ):
        if name not in columns:
            db.execute(ddl)

    db.execute(
        """
        CREATE TABLE IF NOT EXISTS listing_events (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id TEXT NOT NULL DEFAULT 'demo',
            listing_id   INTEGER NOT NULL,
            event        TEXT NOT NULL,
            detail       TEXT,
            payload_json TEXT,
            is_test      INTEGER NOT NULL DEFAULT 1,
            created_at   TEXT NOT NULL
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_listing_events_listing ON listing_events(workspace_id, listing_id, id)")
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS tiktok_products (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id TEXT NOT NULL DEFAULT 'demo',
            product_id   INTEGER,
            shop_id      TEXT,
            region       TEXT,
            title        TEXT,
            status       TEXT,
            stock        INTEGER,
            price_min    TEXT,
            sku_count    INTEGER,
            raw_json     TEXT,
            synced_at    TEXT,
            is_test      INTEGER NOT NULL DEFAULT 1
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS m3_listing_images (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id TEXT NOT NULL DEFAULT 'demo',
            listing_id   INTEGER NOT NULL,
            asset_id     INTEGER NOT NULL,
            platform_uri TEXT,
            status       TEXT NOT NULL DEFAULT 'pending',
            error_code   TEXT,
            created_at   TEXT NOT NULL
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS m3_listing_submissions (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id  TEXT NOT NULL DEFAULT 'demo',
            listing_id    INTEGER NOT NULL,
            platform      TEXT NOT NULL DEFAULT 'sandbox',
            platform_ref  TEXT,
            status        TEXT NOT NULL DEFAULT 'failed',
            error_code    TEXT,
            error_message TEXT,
            fix_hint      TEXT,
            payload_json  TEXT,
            created_at    TEXT NOT NULL
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS m3_listing_details (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id  TEXT NOT NULL DEFAULT 'demo',
            listing_id    INTEGER NOT NULL,
            attrs_json    TEXT,
            attr_sources_json TEXT,
            price_json    TEXT,
            image_ids_json TEXT,
            draft_source  TEXT,
            created_at    TEXT NOT NULL,
            updated_at    TEXT NOT NULL,
            UNIQUE(workspace_id, listing_id)
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_m3_images_listing ON m3_listing_images(workspace_id, listing_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_m3_subs_listing ON m3_listing_submissions(workspace_id, listing_id, id)")


def _json(value, fallback):
    try:
        return json.loads(value) if value else fallback
    except ValueError:
        return fallback


def _readiness(row: dict) -> dict:
    direct = _json(row.get("readiness_json"), None)
    if isinstance(direct, dict):
        return direct
    pre = _json(row.get("precheck_json"), {})
    readiness = (pre or {}).get("readiness")
    return readiness if isinstance(readiness, dict) else {
        "ready": False, "pass": False, "missing": [{"code": "PRE_NOT_RUN", "field": "precheck", "fix": "先跑预检"}],
        "warnings": [], "checks": [], "counts": {"hard": 1, "warn": 0},
    }


def listing_dict(row: dict, workspace_id: str | None = None) -> dict:
    ws = workspace_id or row.get("workspace_id") or core_workspace.current_workspace()
    payload = _json(row.get("payload_json"), {})
    precheck = _json(row.get("precheck_json"), None)
    readiness = _readiness(row)
    return {
        "id": row["id"],
        "workspace_id": row.get("workspace_id"),
        "product_id": row.get("product_id"),
        "store_id": row.get("store_id"),
        "lang": row.get("lang"),
        "title": row.get("title"),
        "bullets": _json(row.get("bullets_json"), []),
        "description": row.get("desc"),
        "category_path": row.get("category_path"),
        "category_key": row.get("category_key") or (payload.get("category") or {}).get("key"),
        "status": row.get("status"),
        "status_label": STATUS_LABELS.get(row.get("status"), row.get("status")),
        "sku": row.get("sku"),
        "readiness": readiness,
        "precheck": precheck,
        "payload": payload,
        "platform_ref": row.get("platform_ref"),
        "tiktok_product_id": row.get("tiktok_product_id"),
        "images": _json(row.get("images_json"), []),
        "compliance": _json(row.get("compliance_json"), {}),
        "sku_variants": _json(row.get("sku_variants_json"), []),
        "version": row.get("version") or 1,
        "is_test": bool(row.get("is_test") or 0),
        "updated_at": row.get("updated_at"),
    }


def _select_listing(ws: str, listing_id: int) -> dict:
    row = db.query_one(
        "SELECT id, workspace_id, product_id, store_id, lang, title, bullets_json, desc, category_path, status, "
        "precheck_json, updated_at, sku, readiness, payload_json, tiktok_product_id, sku_variants_json, images_json, "
        "compliance_json, version, is_test, platform_ref, category_key, readiness_json "
        "FROM listings WHERE workspace_id = ? AND id = ?", (ws, listing_id)
    )
    return dict(row) if row else {}


def get_listing(listing_id: int, workspace_id: str | None = None) -> dict:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    row = _select_listing(ws, int(listing_id))
    if not row:
        raise NotFound(f"Listing 不存在：#{listing_id}", "刷新上架台列表后重试")
    listing = listing_dict(row, ws)
    product = db.query_one(
        "SELECT id, title, title as title_zh, category_id, cost_cny, weight_g, dims_json, status, is_test, source_type, source_ref "
        "FROM products WHERE id = ? AND workspace_id = ?", (row["product_id"], ws)
    )
    listing["product"] = dict(product or {})
    listing["events"] = list_events(listing_id, ws, limit=100)
    listing["images"] = list_images(listing_id, ws)
    return listing


def list_listings(workspace_id: str | None = None, status: str | None = None, keyword: str | None = None,
                  limit: int = 100) -> list[dict]:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    sql = ("SELECT l.id, l.workspace_id, l.product_id, l.store_id, l.lang, l.title, l.bullets_json, l.desc, "
           "l.category_path, l.status, l.precheck_json, l.updated_at, l.sku, l.readiness, l.payload_json, "
           "l.tiktok_product_id, l.sku_variants_json, l.images_json, l.compliance_json, l.version, l.is_test, "
           "l.platform_ref, l.category_key, l.readiness_json, p.title AS product_title, p.is_test AS product_is_test "
           "FROM listings l LEFT JOIN products p ON p.id = l.product_id "
           "WHERE l.workspace_id = ?")
    params: list[Any] = [ws]
    if status:
        sql += " AND l.status = ?"
        params.append(status)
    if keyword:
        sql += " AND (l.title LIKE ? OR p.title LIKE ? OR l.sku LIKE ?)"
        value = f"%{keyword}%"
        params.extend([value, value, value])
    sql += " ORDER BY l.updated_at DESC, l.id DESC LIMIT ?"
    params.append(max(1, min(int(limit), 300)))
    out = []
    for row in db.query(sql, params):
        item = listing_dict(dict(row), ws)
        item["images"] = list_images(row["id"], ws)
        payload = item.get("payload") or {}
        item["product_title"] = row.get("product_title")
        item["price"] = (payload.get("price") or {}).get("amount")
        item["stock"] = payload.get("stock")
        item["image_count"] = len(item.get("images") or [])
        item["readiness_ready"] = bool((item.get("readiness") or {}).get("ready"))
        item["missing_count"] = len((item.get("readiness") or {}).get("missing") or [])
        out.append(item)
    return out


def overview(workspace_id: str | None = None) -> dict:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    rows = db.query("SELECT status, COUNT(*) AS n FROM listings WHERE workspace_id = ? GROUP BY status", (ws,))
    counts = {r["status"]: int(r["n"]) for r in rows}
    total = sum(counts.values())
    live = counts.get("live", 0)
    submitted = counts.get("submitted", 0)
    rejected = counts.get("rejected", 0)
    success_rate = round(live / (live + rejected), 3) if (live + rejected) else 0.0
    products = db.query_one("SELECT COUNT(*) AS n FROM products WHERE workspace_id = ? AND status != 'archived'", (ws,))
    return {
        "workspace_id": ws, "products_count": int(products["n"] if products else 0),
        "listings_count": total, "counts": {STATUS_LABELS.get(k, k): v for k, v in counts.items()},
        "counts_code": counts, "live_count": live, "submitted_count": submitted, "rejected_count": rejected,
        "success_rate": success_rate,
        "mode": "sandbox", "sandbox": True,
        "notice": "提交只写沙箱 tiktok_product_id（SBX-TP-*）与 platform_ref（SBX-P-*），不是真实店铺数据",
    }


def create_listing(product: dict, payload: dict, workspace_id: str | None = None, draft_source: str = "rule") -> int:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    now = db.now_iso()
    listing_id = db.execute(
        "INSERT INTO listings (workspace_id, product_id, lang, title, bullets_json, desc, category_path, status, "
        "precheck_json, updated_at, sku, readiness, payload_json, sku_variants_json, images_json, compliance_json, "
        "version, is_test, category_key, readiness_json) "
        "VALUES (?, ?, 'en', ?, ?, ?, ?, 'draft', NULL, ?, ?, 0, ?, ?, ?, ?, 1, 1, ?, ?)",
        (ws, product["id"], payload.get("title") or "", json.dumps(payload.get("bullets") or [], ensure_ascii=False),
         payload.get("description") or "", (payload.get("category") or {}).get("path") or "", now,
         payload.get("sku") or "", json.dumps(payload, ensure_ascii=False, default=str),
         json.dumps(payload.get("variants") or [], ensure_ascii=False),
         json.dumps(payload.get("images") or [], ensure_ascii=False),
         json.dumps(payload.get("compliance") or {}, ensure_ascii=False),
         (payload.get("category") or {}).get("key") or "",
         json.dumps({"ready": False, "pass": False, "missing": [
             {"code": "PRE_NOT_RUN", "field": "precheck", "label": "预检", "fix": "先跑预检"}],
             "warnings": [], "checks": [], "counts": {"hard": 1, "warn": 0}}, ensure_ascii=False)),
    )
    log_event(listing_id, "drafted", {"draft_source": draft_source, "product_id": product["id"]}, ws)
    return listing_id


def save_payload(listing_id: int, payload: dict, readiness: dict, workspace_id: str | None = None,
                 draft_source: str = "manual") -> dict:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    listing = get_listing(listing_id, ws)
    if listing["status"] in {"submitted", "live"}:
        raise AppError("已提交/在线的 Listing 不能直接改；先暂停或从已拒/草稿副本编辑",
                       "调用 listing_pause 后再编辑，避免绕过平台审核", code="E_LISTING_LOCKED")
    now = db.now_iso()
    db.execute(
        "UPDATE listings SET title = ?, bullets_json = ?, desc = ?, category_path = ?, sku = ?, payload_json = ?, "
        "sku_variants_json = ?, images_json = ?, compliance_json = ?, category_key = ?, precheck_json = ?, "
        "readiness = ?, readiness_json = ?, status = 'draft', version = version + 1, updated_at = ? "
        "WHERE workspace_id = ? AND id = ?",
        (payload.get("title") or "", json.dumps(payload.get("bullets") or [], ensure_ascii=False),
         payload.get("description") or "", (payload.get("category") or {}).get("path") or "",
         payload.get("sku") or "", json.dumps(payload, ensure_ascii=False, default=str),
         json.dumps(payload.get("variants") or [], ensure_ascii=False),
         json.dumps(payload.get("images") or [], ensure_ascii=False),
         json.dumps(payload.get("compliance") or {}, ensure_ascii=False),
         (payload.get("category") or {}).get("key") or "",
         json.dumps({"readiness": readiness, "checks": [], "passed": bool(readiness.get("ready"))}, ensure_ascii=False),
         1 if readiness.get("ready") else 0, json.dumps(readiness, ensure_ascii=False), now, ws, listing_id),
    )
    return {"version": (listing.get("version") or 1) + 1, "readiness": readiness}


def save_precheck(listing_id: int, result: dict, workspace_id: str | None = None) -> None:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    readiness = result.get("readiness")
    if not isinstance(readiness, dict):
        readiness = {
            "ready": bool(result.get("ready")),
            "pass": bool(result.get("pass")),
            "missing": result.get("missing") or [],
            "warnings": result.get("warnings") or [],
            "checks": result.get("checks") or [],
            "counts": result.get("counts") or {},
        }
    db.execute(
        "UPDATE listings SET precheck_json = ?, readiness = ?, readiness_json = ?, updated_at = ? "
        "WHERE workspace_id = ? AND id = ?",
        (json.dumps(result, ensure_ascii=False, default=str), 1 if readiness.get("ready") else 0,
         json.dumps(readiness, ensure_ascii=False), db.now_iso(), ws, listing_id),
    )


def set_status(listing_id: int, target: str, event: str, detail: dict | None = None,
               workspace_id: str | None = None) -> dict:
    ws = workspace_id or core_workspace.current_workspace()
    listing = get_listing(listing_id, ws)
    current = listing["status"]
    if target not in FLOW.get(current, set()):
        raise AppError(f"状态不能从 {current} 直接到 {target}", "按 draft→precheck→ready→submitted→live/rejected 走",
                       code="E_LISTING_STATE")
    db.execute("UPDATE listings SET status = ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
               (target, db.now_iso(), ws, listing_id))
    log_event(listing_id, event, {"from": current, "to": target, **(detail or {})}, ws)
    return get_listing(listing_id, ws)


def log_event(listing_id: int, event: str, detail: dict | None = None, workspace_id: str | None = None,
              actor: str = "api") -> None:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    payload = detail or {}
    now = db.now_iso()
    db.execute(
        "INSERT INTO listing_events (workspace_id, listing_id, event, detail, payload_json, is_test, created_at) "
        "VALUES (?, ?, ?, ?, ?, 1, ?)",
        (ws, listing_id, event, json.dumps(payload, ensure_ascii=False, default=str),
         json.dumps({"actor": actor, **payload}, ensure_ascii=False, default=str), now),
    )
    events.emit(f"listing.{event}", "listing", listing_id, payload, actor=actor, workspace_id=ws)


def list_events(listing_id: int, workspace_id: str | None = None, limit: int = 100) -> list[dict]:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    rows = db.query(
        "SELECT id, workspace_id, listing_id, event, detail, payload_json, is_test, created_at "
        "FROM listing_events WHERE workspace_id = ? AND listing_id = ? ORDER BY id ASC LIMIT ?",
        (ws, listing_id, max(1, min(int(limit), 300))),
    )
    out = []
    for row in rows:
        payload = _json(row.get("payload_json"), {})
        out.append({
            "id": row["id"], "event": row["event"], "created_at": row["created_at"],
            "detail": _json(row.get("detail"), {}), "actor": (payload or {}).get("actor"),
        })
    return out


def list_images(listing_id: int, workspace_id: str | None = None) -> list[dict]:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    rows = db.query(
        "SELECT i.id, i.asset_id, i.platform_uri, i.status, i.error_code, i.created_at, a.path, a.kind, a.is_test "
        "FROM m3_listing_images i LEFT JOIN media_assets a ON a.id = i.asset_id AND a.workspace_id = i.workspace_id "
        "WHERE i.workspace_id = ? AND i.listing_id = ? ORDER BY i.id",
        (ws, listing_id),
    )
    return [dict(row) for row in rows]


def upsert_images(listing_id: int, assets: list[dict], workspace_id: str | None = None) -> list[dict]:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    existing = db.query("SELECT asset_id, platform_uri, status FROM m3_listing_images WHERE workspace_id = ? AND listing_id = ?",
                        (ws, listing_id))
    existing_ids = {row["asset_id"] for row in existing}
    now = db.now_iso()
    for asset in assets:
        if asset["id"] in existing_ids:
            continue
        db.execute(
            "INSERT INTO m3_listing_images (workspace_id, listing_id, asset_id, platform_uri, status, created_at) "
            "VALUES (?, ?, ?, NULL, 'pending', ?)", (ws, listing_id, asset["id"], now),
        )
    return list_images(listing_id, ws)


def mark_image(listing_id: int, asset_id: int, platform_uri: str | None, status: str,
               error_code: str | None, workspace_id: str | None = None) -> None:
    ws = workspace_id or core_workspace.current_workspace()
    db.execute(
        "UPDATE m3_listing_images SET platform_uri = ?, status = ?, error_code = ? "
        "WHERE workspace_id = ? AND listing_id = ? AND asset_id = ?",
        (platform_uri, status, error_code, ws, listing_id, asset_id),
    )


def record_submission(listing_id: int, platform_ref: str | None, status: str, payload: dict | None = None,
                      error_code: str | None = None, error_message: str | None = None,
                      fix_hint: str | None = None, workspace_id: str | None = None) -> None:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    db.execute(
        "INSERT INTO m3_listing_submissions (workspace_id, listing_id, platform, platform_ref, status, error_code, "
        "error_message, fix_hint, payload_json, created_at) VALUES (?, ?, 'sandbox', ?, ?, ?, ?, ?, ?, ?)",
        (ws, listing_id, platform_ref, status, error_code, error_message, fix_hint,
         json.dumps(payload or {}, ensure_ascii=False, default=str), db.now_iso()),
    )


def upsert_tiktok_product(listing: dict, tiktok_product_id: str, platform_ref: str,
                          workspace_id: str | None = None) -> dict:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    payload = listing.get("payload") or {}
    sku_variants = payload.get("variants") or []
    price = (payload.get("price") or {}).get("amount")
    raw = {
        "listing_id": listing["id"], "tiktok_product_id": tiktok_product_id, "platform_ref": platform_ref,
        "sku": payload.get("sku"), "sandbox": True,
    }
    existing = db.query_one(
        "SELECT id FROM tiktok_products WHERE workspace_id = ? AND product_id = ? AND raw_json LIKE ?",
        (ws, listing["product_id"], f'%"{tiktok_product_id}"%'),
    )
    if existing:
        db.execute(
            "UPDATE tiktok_products SET title = ?, status = ?, stock = ?, price_min = ?, sku_count = ?, raw_json = ?, "
            "synced_at = ? WHERE id = ?",
            (listing["title"], "LIVE", int(payload.get("stock") or 0), str(price or ""),
             len(sku_variants) or 1, json.dumps(raw, ensure_ascii=False), db.now_iso(), existing["id"]),
        )
        row = db.query_one("SELECT * FROM tiktok_products WHERE id = ?", (existing["id"],))
    else:
        db.execute(
            "INSERT INTO tiktok_products (workspace_id, product_id, shop_id, region, title, status, stock, price_min, "
            "sku_count, raw_json, synced_at, is_test) VALUES (?, ?, 'sandbox', 'US', ?, 'LIVE', ?, ?, ?, ?, ?, 1)",
            (ws, listing["product_id"], listing["title"], int(payload.get("stock") or 0), str(price or ""),
             len(sku_variants) or 1, json.dumps(raw, ensure_ascii=False), db.now_iso()),
        )
        row = db.query_one("SELECT * FROM tiktok_products WHERE workspace_id = ? AND product_id = ? ORDER BY id DESC LIMIT 1",
                           (ws, listing["product_id"]))
    return dict(row or {})


def list_tiktok_products(workspace_id: str | None = None, limit: int = 50) -> list[dict]:
    ws = workspace_id or core_workspace.current_workspace()
    ensure_schema()
    rows = db.query(
        "SELECT id, workspace_id, product_id, shop_id, region, title, status, stock, price_min, sku_count, raw_json, "
        "synced_at, is_test FROM tiktok_products WHERE workspace_id = ? ORDER BY id DESC LIMIT ?",
        (ws, max(1, min(int(limit), 200))),
    )
    out = []
    for row in rows:
        item = dict(row)
        item["raw"] = _json(item.pop("raw_json"), {})
        item["tiktok_product_id"] = (item["raw"] or {}).get("tiktok_product_id")
        item["listing_id"] = (item["raw"] or {}).get("listing_id")
        item["platform_ref"] = (item["raw"] or {}).get("platform_ref")
        out.append(item)
    return out

