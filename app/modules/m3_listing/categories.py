"""类目映射表读取（W5/W6 共用）。

文件：modules/m3_listing/category_map.json（主脑已批准放这里，回执记偏差）。
- 类目路径为演示口径，真实类目 ID 必须在测试店后台核对后填 category_id；
- 没填 category_id 时沙箱可用、真实店不可提交（预检给 warning）。
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from core import db

MAP_PATH = Path(__file__).resolve().parent / "category_map.json"


class CategoryMapError(Exception):
    pass


@lru_cache(maxsize=1)
def load_map() -> dict:
    if not MAP_PATH.exists():
        raise CategoryMapError(f"类目映射文件缺失：{MAP_PATH}")
    try:
        data = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CategoryMapError(f"类目映射文件解析失败：{exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("categories"), list):
        raise CategoryMapError("category_map.json 必须是 {markets:{...}, categories:[...]} 结构")
    return data


def markets() -> dict:
    return load_map().get("markets") or {}


def market_config(market: str = "US") -> dict:
    return markets().get(str(market or "US").upper()) or {}


def list_categories() -> list[dict]:
    return load_map().get("categories") or []


def category_for(key: str | None) -> dict | None:
    if not key:
        return None
    for item in list_categories():
        if item.get("key") == key:
            return item
    return None


def category_keys() -> list[str]:
    return [item["key"] for item in list_categories() if item.get("key")]


def referral_rate(key: str | None, market: str = "US") -> tuple[float, str]:
    """返回 (佣金率, 来源说明)。类目没配就用市场默认。"""
    cat = category_for(key)
    if cat and cat.get("referral_rate"):
        return float(cat["referral_rate"]), f"category_map:{key}"
    cfg = market_config(market)
    if cfg.get("referral_rate"):
        return float(cfg["referral_rate"]), f"category_map:{market}:default"
    return 0.06, "默认 6%（待补）"


def describe() -> dict:
    data = load_map()
    return {
        "path": str(MAP_PATH),
        "version": data.get("version"),
        "updated_at": data.get("updated_at"),
        "note": data.get("source_note"),
        "markets": data.get("markets") or {},
        "categories": list_categories(),
    }


# ---------------------------------------------------------------- v2 类目树

def _slug(text: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return value or "node"


def _decode(row: dict) -> dict:
    raw = {}
    try:
        raw = json.loads(row.get("raw_json") or "{}")
    except ValueError:
        raw = {}
    row["category_key"] = raw.get("category_key")
    row["tiktok_category_id"] = raw.get("tiktok_category_id")
    row["is_verified"] = bool(raw.get("is_verified"))
    row.pop("raw_json", None)
    return row


def ensure_tree(workspace_id: str | None = None) -> int:
    """把 category_map 的路径灌进 tiktok_categories；只做本地演示树，不编真实 ID。"""
    from core.workspace import current_workspace
    ws = workspace_id or current_workspace()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS tiktok_categories (
            id           TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL DEFAULT 'demo',
            parent_id    TEXT,
            name         TEXT NOT NULL,
            level        INTEGER,
            is_leaf      INTEGER NOT NULL DEFAULT 0,
            path         TEXT,
            synced_at    TEXT,
            raw_json     TEXT,
            is_test      INTEGER NOT NULL DEFAULT 1
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_tiktok_categories_ws ON tiktok_categories(workspace_id, parent_id)")
    now = db.now_iso()
    for item in list_categories():
        parts = [part.strip() for part in str(item.get("path") or "").split(">") if part.strip()]
        parent = None
        for depth, name in enumerate(parts, start=1):
            node_path = " > ".join(parts[:depth])
            node_id = f"{ws}:path:" + ":".join(_slug(x) for x in parts[:depth])
            if not db.query_one("SELECT id FROM tiktok_categories WHERE id = ?", (node_id,)):
                db.execute(
                    "INSERT INTO tiktok_categories (id, workspace_id, parent_id, name, level, is_leaf, path, "
                    "synced_at, raw_json, is_test) VALUES (?, ?, ?, ?, ?, 0, ?, ?, '{}', 1)",
                    (node_id, ws, parent, name, depth, node_path, now),
                )
            parent = node_id
        leaf_id = f"{ws}:leaf:" + _slug(str(item.get("key")))
        leaf_name = str(item.get("cn") or (parts[-1] if parts else item.get("key")))
        leaf_path = " > ".join(parts + [leaf_name]) if parts else leaf_name
        raw = {
            "category_key": item.get("key"),
            "tiktok_category_id": item.get("category_id"),
            "is_verified": bool(item.get("category_id")),
        }
        db.execute(
            "INSERT INTO tiktok_categories (id, workspace_id, parent_id, name, level, is_leaf, path, synced_at, "
            "raw_json, is_test) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, 1) "
            "ON CONFLICT(id) DO UPDATE SET parent_id=excluded.parent_id, name=excluded.name, level=excluded.level, "
            "is_leaf=1, path=excluded.path, synced_at=excluded.synced_at, raw_json=excluded.raw_json",
            (leaf_id, ws, parent, leaf_name, len(parts) + 1, leaf_path, now,
             json.dumps(raw, ensure_ascii=False)),
        )
        # 同一路径下可能有多个业务 key（storage/home_storage），父节点不能标 leaf。
        if parent:
            db.execute("UPDATE tiktok_categories SET is_leaf = 0 WHERE id = ?", (parent,))
    count = db.query_one("SELECT COUNT(*) AS n FROM tiktok_categories WHERE workspace_id = ?", (ws,))
    return int((count or {}).get("n") or 0)


def tree(workspace_id: str | None = None) -> list[dict]:
    from core.workspace import current_workspace
    ws = workspace_id or current_workspace()
    ensure_tree(ws)
    rows = db.query(
        "SELECT id, workspace_id, parent_id, name, level, is_leaf, path, synced_at, raw_json "
        "FROM tiktok_categories WHERE workspace_id = ? ORDER BY level, path", (ws,)
    )
    nodes = {row["id"]: dict(_decode(row), children=[]) for row in rows}
    roots = []
    for node in nodes.values():
        parent = nodes.get(node.get("parent_id"))
        if parent:
            parent["children"].append(node)
        else:
            roots.append(node)
    return roots


def leaf_categories(workspace_id: str | None = None) -> list[dict]:
    from core.workspace import current_workspace
    ws = workspace_id or current_workspace()
    ensure_tree(ws)
    rows = db.query(
        "SELECT id, workspace_id, parent_id, name, level, is_leaf, path, synced_at, raw_json "
        "FROM tiktok_categories WHERE workspace_id = ? AND is_leaf = 1 ORDER BY path", (ws,)
    )
    return [row for row in (_decode(r) for r in rows) if row.get("category_key")]


def node_for_key(key: str | None, workspace_id: str | None = None) -> dict | None:
    from core.workspace import current_workspace
    ws = workspace_id or current_workspace()
    if not key:
        return None
    ensure_tree(ws)
    for row in leaf_categories(ws):
        if row.get("category_key") == key:
            return row
    return None


def validate_leaf(key: str | None, workspace_id: str | None = None) -> dict:
    node = node_for_key(key, workspace_id)
    if not node:
        raise ValueError(f"类目 {key!r} 不是 tiktok_categories 里的叶子；请从类目树选择，不许手填")
    return node
