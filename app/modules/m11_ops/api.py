"""v3 运营聚合接口：/api/v1/ops/*。

这一层只做三件事：
1. 把散在各模块的真实数据聚合成「今天该干什么」（总览、队列、审核、连接器）。
2. 补 v2 页面缺的动作（字段锁定、SKU 变体、夜间队列包、人工判定）。
3. 如实暴露边界：没凭证就报未配置，没数据就写「待补」，不编造。

所有写操作都落库并写 events；生成文件只写 exports/ 下的可追溯目录。
"""

from __future__ import annotations

import json
import re
import shutil
import threading
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, request, send_file

from config import mask, settings
from core import db, events, workspace as core_workspace
from core.errors import AppError, BadRequest, NotFound
from modules.m1_sourcing import credentials as ali_credentials
from modules.m1_sourcing import offers as offer_service
from modules.m1_sourcing.openapi1688 import client as ali1688
from modules.m11_ops.ali1688_catalog import catalog as ali1688_catalog
from modules.m11_ops import favorites_browser
from modules.m1_sourcing.openapi1688 import normalize_search_item

bp = Blueprint("m11_ops", __name__, url_prefix="/api/v1/ops")

ALLOWED_SEARCH_FILTERS = {
    "shipIn48Hours": "48小时发货",
    "freeExchange7days": "7天包换",
    "powerMerchant": "实力商家",
    "crossPotential": "跨境潜力",
    "ttpft": "批发团",
    "jxhy": "精选货源",
    "isOnePsale": "一件代发",
}

LA = ZoneInfo("America/Los_Angeles")
NY = ZoneInfo("America/New_York")
CST = ZoneInfo("Asia/Shanghai")

SCHEMA = """
CREATE TABLE IF NOT EXISTS ops_collect_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL DEFAULT 'demo',
    name TEXT NOT NULL,
    keywords_json TEXT NOT NULL DEFAULT '[]',
    target_per_keyword INTEGER NOT NULL DEFAULT 300,
    status TEXT NOT NULL DEFAULT 'active',
    note TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ops_collect_rounds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL DEFAULT 'demo',
    group_id INTEGER NOT NULL,
    keyword TEXT NOT NULL,
    round_no INTEGER NOT NULL DEFAULT 1,
    snapshot_ref TEXT,
    snapshot_id INTEGER,
    status TEXT NOT NULL DEFAULT 'observing',
    collected INTEGER NOT NULL DEFAULT 0,
    kept INTEGER NOT NULL DEFAULT 0,
    dup INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS ops_review_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL DEFAULT 'demo',
    video_item_id INTEGER NOT NULL,
    decision TEXT NOT NULL,
    reviewer TEXT NOT NULL DEFAULT 'human',
    notes TEXT,
    shots_json TEXT NOT NULL DEFAULT '[]',
    second_review_json TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ops_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL DEFAULT 'demo',
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    payload_json TEXT,
    result_json TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ops_autopilot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL DEFAULT 'demo',
    enabled INTEGER NOT NULL DEFAULT 0,
    platform TEXT NOT NULL DEFAULT 'tiktok',
    per_day INTEGER NOT NULL DEFAULT 3,
    slots_json TEXT NOT NULL DEFAULT '["06:30","11:30","16:30"]',
    image_min INTEGER NOT NULL DEFAULT 2,
    image_max INTEGER NOT NULL DEFAULT 5,
    music_policy TEXT NOT NULL DEFAULT 'whitelist',
    note TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE(workspace_id, platform)
);
"""


# ---------------------------------------------------------------- 基础工具

def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _ws() -> str:
    return core_workspace.resolve_workspace()


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", 'Content-Type: application/json', code="E_OPS_BODY")
    return data


def _arg_int(name: str, default: int | None = None, *, required: bool = False) -> int | None:
    raw = request.args.get(name)
    if raw in (None, ""):
        if required:
            raise BadRequest(f"缺少参数 {name}", f"?{name}=<整数>", code="E_OPS_PARAM")
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise BadRequest(f"{name} 必须是整数", f"?{name}=<整数>", code="E_OPS_PARAM") from exc


def _arg_float(name: str, default: float | None = None) -> float | None:
    raw = request.args.get(name)
    if raw in (None, ""):
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise BadRequest(f"{name} 必须是数字", f"?{name}=12.5", code="E_OPS_PARAM") from exc
    if value < 0:
        raise BadRequest(f"{name} 不能为负数", "价格从 0 起", code="E_OPS_PARAM")
    return value


def _json(value, fallback):
    if value in (None, ""):
        return fallback
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return fallback


def _parse_dt(value) -> datetime | None:
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CST)
    return dt


def _in_zone(dt: datetime | None, tz) -> datetime | None:
    return dt.astimezone(tz) if dt else None


def _count(sql: str, params=()) -> int:
    row = db.query_one(sql, params)
    if not row:
        return 0
    value = next(iter(row.values()), 0)
    try:
        return int(value)
    except Exception:
        return 0


def _safe(fn, fallback):
    try:
        return fn()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return fallback


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone(CST).isoformat(timespec="seconds")


def _ensure_schema() -> None:
    conn = db.connect()
    conn.executescript(SCHEMA)
    conn.commit()


@bp.before_request
def _before():
    _ensure_schema()


@bp.errorhandler(AppError)
def _err(exc: AppError):
    return jsonify(exc.payload()), exc.http_status


# ---------------------------------------------------------------- 总览

STATUS_LABEL = {
    "draft": "草稿", "precheck": "预检中", "ready": "待提交", "queued": "排队中",
    "filled": "已填表", "submitted": "已提交", "live": "在线", "rejected": "被拒",
    "failed": "失败", "paused": "暂停",
}


def _clock() -> dict:
    now = datetime.now(timezone.utc)
    out = {}
    for key, tz, label in (("la", LA, "洛杉矶"), ("ny", NY, "纽约"), ("cst", CST, "北京")):
        local = now.astimezone(tz)
        out[key] = {
            "label": label, "date": local.strftime("%Y-%m-%d"),
            "time": local.strftime("%H:%M:%S"), "hour": local.hour,
            "weekday": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][local.weekday()],
            "iso": local.isoformat(timespec="seconds"),
        }
    out["utc"] = now.isoformat(timespec="seconds")
    return out


TIERS = (
    {"key": "t1", "label": "早档", "window": "06:30–09:30", "start": 6.5, "end": 9.5, "time": "06:30"},
    {"key": "t2", "label": "午档", "window": "11:30–14:30", "start": 11.5, "end": 14.5, "time": "11:30"},
    {"key": "t3", "label": "晚档", "window": "16:30–19:30", "start": 16.5, "end": 19.5, "time": "16:30"},
)


def _publish_rhythm(ws: str) -> dict:
    now_la = datetime.now(LA)
    rows = db.query(
        "SELECT id, plan_no, platform, account_handle, content_type, status, scheduled_at, published_at, "
        "product_name, remote_status FROM publish_plans WHERE workspace_id = ? "
        "AND (scheduled_at IS NOT NULL OR published_at IS NOT NULL) ORDER BY id DESC LIMIT 300", (ws,)
    )
    tiers = []
    for tier in TIERS:
        planned = published = 0
        for row in rows:
            event_at = _parse_dt(row.get("published_at") or row.get("scheduled_at"))
            local = _in_zone(event_at, LA)
            if not local or local.date() != now_la.date():
                continue
            hour = local.hour + local.minute / 60.0
            if not (tier["start"] <= hour < tier["end"]):
                continue
            planned += 1
            if row.get("published_at") or row.get("status") == "published" or row.get("remote_status") == "published":
                published += 1
        target = 1
        state = "done" if published >= target else ("in_window" if tier["start"] <= (now_la.hour + now_la.minute / 60) < tier["end"] else "pending")
        tiers.append({
            "key": tier["key"], "label": tier["label"], "window": tier["window"],
            "at": f"{now_la.strftime('%Y-%m-%d')} {tier['time']} PT",
            "planned": planned, "published": published, "target": target, "state": state,
        })
    outside = sum(
        1 for row in rows
        if (lambda local: local and local.date() == now_la.date()
            and not any(t["start"] <= (local.hour + local.minute / 60.0) < t["end"] for t in TIERS))(
            _in_zone(_parse_dt(row.get("published_at") or row.get("scheduled_at")), LA))
    )
    return {
        "timezone": "America/Los_Angeles",
        "today": now_la.strftime("%Y-%m-%d"),
        "tiers": tiers,
        "outside_window": outside,
        "note": "按洛杉矶时区计算；无排期就是 0。",
    }


def _autopilot(ws: str) -> dict:
    row = db.query_one("SELECT * FROM ops_autopilot WHERE workspace_id = ? AND platform = 'tiktok'", (ws,))
    accounts = db.query(
        "SELECT handle, label, status, daily_limit FROM accounts WHERE workspace_id = ? AND platform = 'tiktok' "
        "ORDER BY id", (ws,)
    )
    if not row:
        return {
            "enabled": False, "per_day": 3, "slots": ["06:30", "11:30", "16:30"],
            "image_min": 2, "image_max": 5, "music_policy": "whitelist",
            "accounts": accounts, "note": "未启用：先绑定账号与时段。",
            "configured": False,
        }
    return {
        "enabled": bool(row.get("enabled")),
        "per_day": row.get("per_day") or 3,
        "slots": _json(row.get("slots_json"), ["06:30", "11:30", "16:30"]),
        "image_min": row.get("image_min") or 2,
        "image_max": row.get("image_max") or 5,
        "music_policy": row.get("music_policy") or "whitelist",
        "accounts": accounts,
        "note": row.get("note") or "",
        "configured": True,
    }


def _pipeline(ws: str) -> list[dict]:
    products_total = _count("SELECT COUNT(*) FROM products WHERE workspace_id = ? AND status != 'archived'", (ws,))
    products_ready = _count("SELECT COUNT(*) FROM products WHERE workspace_id = ? AND status IN ('ready','enriched')", (ws,))
    image_lib = _count("SELECT COUNT(*) FROM reference_items WHERE workspace_id = ?", (ws,))
    video_lib = _count("SELECT COUNT(*) FROM video_items WHERE workspace_id = ?", (ws,))
    image_batches = _count("SELECT COUNT(*) FROM image_batches WHERE workspace_id = ?", (ws,))
    image_sets_ready = _count("SELECT COUNT(*) FROM image_sets WHERE workspace_id = ? AND status = 'ready'", (ws,))
    productions = _count("SELECT COUNT(*) FROM productions WHERE workspace_id = ?", (ws,))
    review_pending = _review_total(ws)
    listings = _count("SELECT COUNT(*) FROM listings WHERE workspace_id = ?", (ws,))
    plans = _count("SELECT COUNT(*) FROM publish_plans WHERE workspace_id = ?", (ws,))
    plans_today = _count(
        "SELECT COUNT(*) FROM publish_plans WHERE workspace_id = ? AND status IN ('ready','preparing','published')", (ws,)
    )
    return [
        {"key": "product", "label": "商品档案", "count": products_total, "sub": f"可上架 {products_ready}", "href": "/pages/商品档案.html", "blocked": products_total == 0},
        {"key": "assets", "label": "采集与素材", "count": image_lib + video_lib, "sub": f"ins {image_lib} · 视频 {video_lib}", "href": "/pages/TikTok采集台.html#library", "blocked": image_lib + video_lib == 0},
        {"key": "image", "label": "图文工作台", "count": image_batches, "sub": f"就绪 {image_sets_ready} 组", "href": "/pages/图文工作台.html", "blocked": image_batches == 0},
        {"key": "video", "label": "视频生产线", "count": productions, "sub": "拍/剪/诊断", "href": "/pages/视频工作台.html", "blocked": productions == 0},
        {"key": "review", "label": "人工审核", "count": review_pending, "sub": "案例待判定", "href": None, "blocked": review_pending == 0},
        {"key": "publish", "label": "发布台", "count": plans, "sub": f"今日 {plans_today} · Listing {listings}", "href": "/pages/发布工作台.html", "blocked": plans == 0},
    ]


def _cards(ws: str) -> dict:
    pending = _review_total(ws) + _count(
        "SELECT COUNT(*) FROM listings WHERE workspace_id = ? AND status IN ('draft','precheck','ready') AND COALESCE(readiness,0) = 0", (ws,)
    )
    ready = _count("SELECT COUNT(*) FROM image_sets WHERE workspace_id = ? AND status = 'ready'", (ws,)) + \
        _count("SELECT COUNT(*) FROM productions WHERE workspace_id = ? AND status IN ('passed','approved')", (ws,)) + \
        _count("SELECT COUNT(*) FROM listings WHERE workspace_id = ? AND status IN ('ready','queued','filled')", (ws,))
    running = _count("SELECT COUNT(*) FROM tasks WHERE workspace_id = ? AND status IN ('pending','running')", (ws,))
    return {
        "review_pending": {"count": pending, "label": "待人工判断", "href": None,
                           "hint": "案例 + 缺字段 Listing"},
        "ready_to_publish": {"count": ready, "label": "成品待上架", "href": "/pages/发布工作台.html",
                             "hint": "图组 / 成片 / Listing"},
        "running_tasks": {"count": running, "label": "运行中任务", "href": "/pages/任务中心.html",
                          "hint": "pending / running"},
    }


def _last_publish(ws: str) -> dict | None:
    row = db.query_one(
        "SELECT id, plan_no, platform, account_handle, product_name, content_type, status, remote_status, "
        "published_at, scheduled_at, platform_ref, evidence_json FROM publish_plans "
        "WHERE workspace_id = ? AND (published_at IS NOT NULL OR status = 'published') "
        "ORDER BY COALESCE(published_at, updated_at) DESC, id DESC LIMIT 1", (ws,)
    )
    if not row:
        return None
    evidence = _json(row.get("evidence_json"), {})
    return {
        "plan_no": row.get("plan_no"), "platform": row.get("platform"), "account_handle": row.get("account_handle"),
        "product_name": row.get("product_name"), "content_type": row.get("content_type"),
        "status": row.get("status"), "remote_status": row.get("remote_status"),
        "published_at": row.get("published_at"), "scheduled_at": row.get("scheduled_at"),
        "platform_ref": row.get("platform_ref"),
        "evidence_keys": sorted(evidence.keys()) if isinstance(evidence, dict) else [],
        "is_sandbox": bool(row.get("platform_ref") and str(row.get("platform_ref")).startswith("SBX")),
    }


def _activity(ws: str, limit: int = 8) -> list[dict]:
    rows = db.query(
        "SELECT type, ref_type, ref_id, actor, created_at FROM events WHERE workspace_id = ? "
        "ORDER BY id DESC LIMIT ?", (ws, limit)
    )
    return [{
        "type": r.get("type"), "ref_type": r.get("ref_type"), "ref_id": r.get("ref_id"),
        "actor": r.get("actor"), "at": r.get("created_at"),
    } for r in rows]


def _review_rows(ws: str, limit: int = 50) -> list[dict]:
    rows = db.query(
        "SELECT c.id AS case_id, c.video_item_id, c.hook, c.credibility, c.notes, c.updated_at, "
        "i.title, i.author_handle, i.author_name, i.cover_path, i.cover_url, i.likes, i.collects, "
        "i.duration_s, i.collected_at, i.category_name, i.url, i.score "
        "FROM video_cases c JOIN video_items i ON i.id = c.video_item_id AND i.workspace_id = c.workspace_id "
        "WHERE c.workspace_id = ? AND c.credibility != 'human_verified' "
        "ORDER BY COALESCE(i.score, i.likes, 0) DESC, c.id DESC LIMIT ?", (ws, max(1, min(limit, 200)))
    )
    for row in rows:
        row["status_label"] = "待判定"
        row["credibility_label"] = "规则推断（未逐帧）" if str(row.get("credibility") or "").startswith("rule") else "未判定"
    return rows


def _review_total(ws: str) -> int:
    return _count("SELECT COUNT(*) FROM video_cases WHERE workspace_id = ? AND credibility != 'human_verified'", (ws,))


def _approved_cases(ws: str, limit: int = 6) -> list[dict]:
    rows = db.query(
        "SELECT c.id AS case_id, c.video_item_id, c.hook, c.cta, c.credibility, c.structure_json, c.updated_at, "
        "i.title, i.author_handle, i.likes, i.cover_path, i.cover_url "
        "FROM video_cases c JOIN video_items i ON i.id = c.video_item_id AND i.workspace_id = c.workspace_id "
        "WHERE c.workspace_id = ? AND c.credibility = 'human_verified' "
        "ORDER BY c.updated_at DESC, c.id DESC LIMIT ?", (ws, limit)
    )
    return rows


def _schedule(ws: str, limit: int = 8) -> list[dict]:
    rows = db.query(
        "SELECT id, plan_no, platform, account_handle, product_name, content_type, status, scheduled_at, "
        "scheduled_timezone, remote_status, published_at FROM publish_plans "
        "WHERE workspace_id = ? AND status IN ('draft','ready','preparing','scheduled') "
        "ORDER BY COALESCE(scheduled_at, updated_at) ASC, id ASC LIMIT ?", (ws, limit)
    )
    for row in rows:
        row["at_label"] = row.get("scheduled_at") or "未排期"
    return rows


def _system(ws: str) -> dict:
    db_info = {"tables": len(db.TABLE_NAMES), "size_mb": 0, "path": str(settings.DB_PATH)}
    try:
        size = Path(settings.DB_PATH).stat().st_size / (1024 * 1024)
        db_info["size_mb"] = round(size, 2)
    except Exception:
        pass
    return {
        "database": db_info,
        "knowledge_path": str(settings.ROOT),
        "llm": {"mode": settings.llm_mode, "mock": settings.is_mock, "key_present": settings.key_present},
        "env": {
            "workspace": ws,
            "accounts": _count("SELECT COUNT(*) FROM accounts WHERE workspace_id = ?", (ws,)),
            "stores": _count("SELECT COUNT(*) FROM stores WHERE workspace_id = ?", (ws,)),
        },
        "tmp_video_ttl_hours": 24,
        "tmp_video_note": "临时目录清理；语料库单独保留",
    }


def _overlap_hints(ws: str) -> list[dict]:
    hints = []
    dup_video = _count(
        "SELECT COUNT(*) FROM (SELECT video_id FROM video_items WHERE workspace_id = ? GROUP BY video_id HAVING COUNT(*) > 1)", (ws,)
    )
    if dup_video:
        hints.append({"kind": "duplicate_video", "level": "warn", "text": f"视频库有 {dup_video} 组重复 video_id",
                      "href": "/pages/TikTok采集台.html#library"})
    dup_ref = _count("SELECT COUNT(*) FROM reference_items WHERE workspace_id = ? AND duplicate_of_item_id IS NOT NULL", (ws,))
    if dup_ref:
        hints.append({"kind": "duplicate_image", "level": "info", "text": f"ins 素材库有 {dup_ref} 张同图/相似图待确认",
                      "href": "/pages/Instagram参考库.html#duplicates"})
    same_title = _count(
        "SELECT COUNT(*) FROM (SELECT title FROM products WHERE workspace_id = ? GROUP BY title HAVING COUNT(*) > 1)", (ws,)
    )
    if same_title:
        hints.append({"kind": "duplicate_product", "level": "info", "text": f"商品档案有 {same_title} 组同名商品",
                      "href": "/pages/商品档案.html"})
    if settings.is_mock:
        hints.append({"kind": "model_mock", "level": "info", "text": "演示模式：生成结果不算已产出",
                      "href": "/pages/系统.html"})
    return hints


@bp.get("/overview")
def overview():
    ws = _ws()
    data = {
        "workspace": ws,
        "clock": _safe(_clock, {}),
        "publish_rhythm": _safe(lambda: _publish_rhythm(ws), {"tiers": [], "today": ""}),
        "last_publish": _safe(lambda: _last_publish(ws), None),
        "autopilot": _safe(lambda: _autopilot(ws), {"enabled": False}),
        "pipeline": _safe(lambda: _pipeline(ws), []),
        "cards": _safe(lambda: _cards(ws), {}),
        "activity": _safe(lambda: _activity(ws), []),
        "review_queue": _safe(lambda: _review_rows(ws, 8), []),
        "review_total": _safe(lambda: _review_total(ws), 0),
        "approved_cases": _safe(lambda: _approved_cases(ws), []),
        "schedule": _safe(lambda: _schedule(ws), []),
        "system": _safe(lambda: _system(ws), {}),
        "overlap_hints": _safe(lambda: _overlap_hints(ws), []),
    }
    return ok(data, {"workspace_id": ws, "generated_at": _now_iso()})


# ---------------------------------------------------------------- 产品发布队列（TikTok Shop Listing 上架）

def _queue_rows(ws: str) -> list[dict]:
    rows = db.query(
        "SELECT l.id, l.product_id, l.title, l.status, l.sku, l.readiness, l.readiness_json, l.precheck_json, "
        "l.tiktok_product_id, l.version, l.updated_at, p.title AS product_title, p.cost_cny, p.category_id "
        "FROM listings l JOIN products p ON p.id = l.product_id AND p.workspace_id = l.workspace_id "
        "WHERE l.workspace_id = ? ORDER BY l.id DESC", (ws,)
    )
    out = []
    for row in rows:
        readiness = _json(row.get("readiness_json"), {}) if row.get("readiness_json") else {}
        precheck = _json(row.get("precheck_json"), {}) if row.get("precheck_json") else {}
        missing = readiness.get("missing") or precheck.get("missing") or []
        warnings = readiness.get("warnings") or precheck.get("warnings") or []
        counts = readiness.get("counts") or {}
        # 从没跑过预检的草稿：没缺项不等于能发，按一条「未预检」硬错计，避免 100 分假象。
        never_checked = not readiness and not precheck and row.get("status") in {"draft", None}
        if never_checked and not missing:
            missing = [{"code": "PRE_NOT_RUN", "field": "precheck", "label": "未预检",
                        "message": "还没跑预检，缺项未知", "fix": "点「预检」跑一遍 22 项检查"}]
        # 硬错 = 真正没过的 hard 检查条数（= missing 条数）；不能拿 counts.hard，
        # 那是对照表里 hard 检查的总项数（约 21 项），会让每张 Listing 都被算成 0 分。
        hard = len(missing) if missing else int(counts.get("missing") or 0)
        warn = len(warnings) if warnings else int(counts.get("warn") or 0)
        score = max(0, min(100, 100 - 20 * hard - 5 * warn))
        images = _json(row.get("images_json"), []) if False else None  # 不在这里读，列表只看计数
        out.append({
            "id": row["id"], "product_id": row["product_id"],
            "product_title": row.get("product_title"), "listing_title": row.get("title"),
            "status": row.get("status"), "status_label": STATUS_LABEL.get(row.get("status"), row.get("status")),
            "sku": row.get("sku"), "cost_cny": row.get("cost_cny"), "category_id": row.get("category_id"),
            "readiness": score, "hard": hard, "warn": warn,
            "missing": missing[:6], "warnings": warnings[:6],
            "tiktok_product_id": row.get("tiktok_product_id"),
            "updated_at": row.get("updated_at"),
        })
    return out


def _queue_filter(rows: list[dict], status: str, keyword: str) -> list[dict]:
    groups = {
        "todo": {"draft", "precheck"},
        "ready": {"ready", "queued", "filled"},
        "sent": {"submitted", "live"},
        "failed": {"failed", "rejected", "paused"},
    }
    if status and status != "all":
        allowed = groups.get(status)
        if allowed:
            rows = [r for r in rows if r.get("status") in allowed]
        elif status in STATUS_LABEL:
            rows = [r for r in rows if r.get("status") == status]
    if keyword:
        q = keyword.strip().lower()
        rows = [r for r in rows if q in str(r.get("product_title") or "").lower() or q in str(r.get("sku") or "").lower()
                or q in str(r.get("listing_title") or "").lower() or q == str(r.get("id"))]
    return rows


@bp.get("/queue")
def queue():
    ws = _ws()
    rows = _queue_rows(ws)
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    status = (request.args.get("status") or "all").strip()
    keyword = (request.args.get("keyword") or "").strip()
    filtered = _queue_filter(rows, status, keyword)
    sort = request.args.get("sort") or "readiness"
    if sort == "updated":
        filtered.sort(key=lambda r: r.get("updated_at") or "", reverse=True)
    elif sort == "id":
        filtered.sort(key=lambda r: r["id"], reverse=True)
    else:
        filtered.sort(key=lambda r: (r["readiness"], r["id"]))
    page = _arg_int("page", 1) or 1
    size = _arg_int("size", 30) or 30
    total = len(filtered)
    page = max(1, page)
    size = max(1, min(200, size))
    start = (page - 1) * size
    return ok(filtered[start:start + size], {
        "workspace_id": ws, "total": total, "page": page, "size": size,
        "counts": counts, "score_rule": "100 − 20×硬错 − 5×警告",
        "statuses": STATUS_LABEL,
    })


@bp.post("/queue/night_package")
def night_package():
    ws = _ws()
    rows = _queue_filter(_queue_rows(ws), "ready", "") + _queue_filter(_queue_rows(ws), "todo", "")
    # 去重（两个筛选组可能重叠）
    seen, picked = set(), []
    for row in rows:
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        picked.append(row)
    stamp = datetime.now(CST).strftime("%Y%m%d_%H%M")
    out_dir = Path(settings.EXPORT_DIR) / "night_queue"
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": _now_iso(),
        "workspace": ws,
        "mode": "draft_only",
        "rule": "夜间只写草稿：不预检通过、不提交、不发布；第二天人工复核后再走发布台",
        "count": len(picked),
        "items": picked,
    }
    json_path = out_dir / f"night_queue_{stamp}.json"
    md_path = out_dir / f"night_queue_{stamp}.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        f"# 夜间产品发布队列 · {datetime.now(CST).strftime('%Y-%m-%d %H:%M')}",
        "",
        "> 只存草稿，不提交、不发布。第二天先复核缺项再提交。",
        "",
        f"- 工作区：{ws}",
        f"- 条目：{len(picked)}",
        "",
        "| # | Listing | 商品 | SKU | 状态 | 就绪度 | 硬错 | 警告 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in picked:
        lines.append(
            f"| {row['id']} | {row.get('listing_title') or '—'} | {row.get('product_title') or '—'} | "
            f"{row.get('sku') or '—'} | {row.get('status_label')} | {row['readiness']} | {row['hard']} | {row['warn']} |"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    events.emit("ops.night_queue", "export", stamp, {"count": len(picked), "file": json_path.name}, actor="api", workspace_id=ws)
    return ok({
        "count": len(picked),
        "json": {"name": json_path.name, "url": f"/api/v1/ops/night_file?name={json_path.name}"},
        "md": {"name": md_path.name, "url": f"/api/v1/ops/night_file?name={md_path.name}"},
        "note": "只存草稿；不提交不发布",
    }, {"workspace_id": ws})


@bp.get("/night_file")
def night_file():
    name = str(request.args.get("name") or "").strip()
    if not name or "/" in name or "\\" in name:
        raise BadRequest("文件名不合法", "只允许 exports/night_queue/ 下的文件名", code="E_OPS_FILE")
    base = (Path(settings.EXPORT_DIR) / "night_queue").resolve()
    path = (base / name).resolve()
    if base not in path.parents or not path.is_file():
        raise NotFound("文件不存在或已过期", "重新生成夜间队列包", code="E_OPS_FILE_NOT_FOUND")
    mime = "application/json" if path.suffix == ".json" else "text/markdown"
    return send_file(path, mimetype=mime, as_attachment=True, download_name=path.name)


# ---------------------------------------------------------------- 商品档案增强

def _product_exists(pid: int, ws: str) -> dict:
    row = db.query_one("SELECT id, title, locked_fields_json, locked_at FROM products WHERE id = ? AND workspace_id = ?",
                       (pid, ws))
    if not row:
        raise NotFound(f"商品不存在：#{pid}", "刷新商品列表后重选", code="E_PRODUCT_NOT_FOUND")
    return dict(row)


@bp.get("/product_extra")
def product_extra():
    ws = _ws()
    pid = _arg_int("id", required=True)
    base_row = _product_exists(int(pid), ws)
    from modules.m2_product import service as product_service

    base = product_service.get_product(int(pid), ws)
    locked = _json(base_row.get("locked_fields_json"), [])
    if not isinstance(locked, list):
        locked = []

    images_by_role = {}
    for row in db.query(
        "SELECT role, COUNT(*) AS n FROM product_images WHERE workspace_id = ? AND product_id = ? GROUP BY role",
        (ws, int(pid))
    ):
        images_by_role[row["role"]] = int(row["n"])

    tiktok = db.query(
        "SELECT id, product_id, shop_id, region, title, status, stock, price_min, sku_count, synced_at "
        "FROM tiktok_products WHERE workspace_id = ? AND product_id = ? ORDER BY id DESC", (ws, int(pid))
    )
    latest_listing = db.query_one(
        "SELECT id, title, status, readiness, tiktok_product_id, updated_at FROM listings "
        "WHERE workspace_id = ? AND product_id = ? ORDER BY id DESC LIMIT 1", (ws, int(pid))
    )

    end = datetime.now(CST).date()
    start = end - timedelta(days=27)
    metrics = db.query(
        "SELECT COALESCE(SUM(views),0) AS views, COALESCE(SUM(orders),0) AS orders, "
        "COALESCE(SUM(CAST(gmv AS REAL)),0) AS gmv, COALESCE(SUM(CAST(ad_spend AS REAL)),0) AS ad_spend, "
        "COUNT(*) AS days FROM metrics_daily WHERE workspace_id = ? AND product_id = ? AND date >= ?",
        (ws, int(pid), start.isoformat())
    )
    metric_row = metrics[0] if metrics else {}
    source_files = db.query(
        "SELECT id, kind, path, origin, license_note, created_at FROM media_assets "
        "WHERE workspace_id = ? AND product_id = ? AND kind NOT IN ('image','thumb','base') ORDER BY id DESC LIMIT 20",
        (ws, int(pid))
    )

    return ok({
        "product": base,
        "locked_fields": locked,
        "locked_at": base_row.get("locked_at"),
        "images_by_role": images_by_role,
        "tiktok_products": tiktok,
        "latest_listing": latest_listing,
        "metrics_28d": {
            "available": bool(metric_row and metric_row.get("days")),
            "start": start.isoformat(), "end": end.isoformat(),
            "views": int(metric_row.get("views") or 0) if metric_row else 0,
            "orders": int(metric_row.get("orders") or 0) if metric_row else 0,
            "gmv": str(metric_row.get("gmv") or "0") if metric_row else "0",
            "ad_spend": str(metric_row.get("ad_spend") or "0") if metric_row else "0",
            "note": "" if metric_row and metric_row.get("days") else "待补：TikTok 未接入，本机没有该商品的近 28 天销量/浏览数据",
        },
        "source_files": source_files,
        "tiktok_mirror_note": "只读镜像；本机不连接 TikTok。学员在系统页填自己的店铺凭证后由平台适配器拉取",
    }, {"workspace_id": ws})


@bp.get("/local_image")
def local_image():
    """只读本地图：限定 data/ 与 docs/模板库/，防止任意路径读取。"""
    raw = str(request.args.get("path") or "").strip()
    if not raw:
        raise BadRequest("缺少 path", "传落库的本地图片路径（相对或绝对）", code="E_OPS_FILE")
    target = Path(raw)
    if not target.is_absolute():
        target = Path(settings.ROOT) / raw
    target = target.resolve()
    allowed = [(Path(settings.DATA_DIR)).resolve(), (Path(settings.ROOT) / "docs" / "模板库").resolve()]
    if not any(base == target or base in target.parents for base in allowed):
        raise BadRequest("路径越界", "只允许 data/ 或 docs/模板库/ 下的图片", code="E_OPS_FILE")
    if not target.is_file():
        raise NotFound("图片文件不存在", "外接硬盘可能没挂载，或素材被移动", code="E_OPS_FILE_NOT_FOUND")
    import mimetypes
    mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    return send_file(target, mimetype=mime, max_age=3600)


IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
INFO_EXT = {".xlsx", ".xls", ".csv", ".pdf", ".html", ".htm", ".json", ".txt"}


def _import_base(folder: str | None) -> Path:
    base = (Path(settings.DATA_DIR) / "import_inbox").resolve()
    if not folder:
        base.mkdir(parents=True, exist_ok=True)
        return base
    target = Path(folder)
    if not target.is_absolute():
        target = Path(settings.DATA_DIR) / target
    target = target.resolve()
    allowed = Path(settings.DATA_DIR).resolve()
    if not (target == allowed or allowed in target.parents):
        raise BadRequest("目录越界", "只允许 data/ 下的资料包目录", code="E_OPS_IMPORT_PATH")
    return target


def _scan_import_folder(folder: str | None) -> dict:
    base = _import_base(folder)
    if not base.is_dir():
        raise NotFound("资料包目录不存在", f"先建目录：{base}", code="E_OPS_IMPORT_PATH")
    groups: dict[str, dict] = {}
    for path in sorted(base.iterdir()):
        if not path.is_file() or path.name.startswith((".", "_", "~$")):
            continue
        ext = path.suffix.lower()
        if ext not in IMAGE_EXT and ext not in INFO_EXT:
            continue
        key = path.stem.strip()
        item = groups.setdefault(key, {"stem": key, "images": [], "infos": []})
        item["images" if ext in IMAGE_EXT else "infos"].append({
            "name": path.name, "path": str(path), "size": path.stat().st_size,
        })
    out = []
    for item in groups.values():
        ready = bool(item["images"] and item["infos"])
        item["status"] = "ready" if ready else ("image_only" if item["images"] else "info_only")
        item["status_label"] = {"ready": "成对", "image_only": "缺资料", "info_only": "缺图"}[item["status"]]
        out.append(item)
    out.sort(key=lambda x: (x["status"] != "ready", x["stem"]))
    return {"folder": str(base), "groups": out, "ready": sum(1 for x in out if x["status"] == "ready"),
            "total": len(out), "rule": "同目录、同文件名主干 = 一对；不改文件内容，只复制归档。"}


@bp.get("/import_scan")
def import_scan():
    folder = request.args.get("folder") or None
    return ok(_scan_import_folder(folder), {"workspace_id": _ws()})


@bp.post("/import_create")
def import_create():
    ws = _ws()
    body = _body()
    stem = str(body.get("stem") or "").strip()
    title = str(body.get("title") or stem).strip()
    if not stem or not title:
        raise BadRequest("缺少 stem / title", "从扫描结果选一对，再填标题", code="E_OPS_IMPORT_PARAM")
    scan = _scan_import_folder(body.get("folder") or None)
    group = next((g for g in scan["groups"] if g["stem"] == stem), None)
    if not group or group["status"] != "ready":
        raise BadRequest("这一组不是成对资料", "需要至少 1 张图 + 1 份资料（xlsx/csv/pdf/html）", code="E_OPS_IMPORT_PAIR")
    source_ref = f"IMPORT-{stem}"
    existing = db.query_one("SELECT id FROM products WHERE workspace_id = ? AND source_ref = ?", (ws, source_ref))
    if existing:
        return ok({"product_id": existing["id"], "created": False, "note": "同来源已建档，未重复创建"},
                  {"workspace_id": ws})

    safe = re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", stem)[:60] or "package"
    now = _now_iso()
    pid = db.execute(
        "INSERT INTO products (workspace_id, source_type, source_ref, title, status, is_test, completeness, "
        "locked_fields_json, created_at, updated_at) VALUES (?, 'manual', ?, ?, 'draft', 0, 0, '[]', ?, ?)",
        (ws, source_ref, title, now, now),
    )
    dest_dir = Path(settings.DATA_DIR) / "media" / "imports" / safe
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved_images = 0
    with db.tx() as conn:
        for index, img in enumerate(group["images"]):
            src = Path(img["path"])
            dest = dest_dir / f"{pid}_{src.name}"
            if src.resolve() != dest.resolve():
                shutil.copy2(src, dest)
            kind = "image"
            db.execute(
                "INSERT INTO media_assets (workspace_id, product_id, kind, path, origin, license_note, is_test, "
                "created_at, status, sort, rights_status) VALUES (?, ?, ?, ?, 'supplier_file', ?, 0, ?, 'active', ?, 'unknown')",
                (ws, pid, kind, str(dest), "来源资料包，授权待确认", now, index), conn=conn,
            )
            if saved_images == 0:
                db.execute(
                    "INSERT INTO product_images (workspace_id, product_id, role, local_path, sort, is_test, created_at) "
                    "VALUES (?, ?, 'main', ?, 0, 0, ?)",
                    (ws, pid, str(dest), now), conn=conn,
                )
            saved_images += 1
        for index, info in enumerate(group["infos"]):
            src = Path(info["path"])
            dest = dest_dir / f"{pid}_{src.name}"
            if src.resolve() != dest.resolve():
                shutil.copy2(src, dest)
            db.execute(
                "INSERT INTO media_assets (workspace_id, product_id, kind, path, origin, license_note, is_test, "
                "created_at, status, sort, rights_status) VALUES (?, ?, 'source_file', ?, 'supplier_file', ?, 0, ?, 'active', ?, 'unknown')",
                (ws, pid, str(dest), "供应商原始资料，内容未改写", now, index), conn=conn,
            )
    events.emit("ops.import_package", "product", pid,
                {"stem": stem, "images": saved_images, "infos": len(group["infos"])},
                actor="api", workspace_id=ws)
    return ok({"product_id": pid, "created": True, "images": saved_images,
               "infos": len(group["infos"]), "folder": str(dest_dir),
               "note": "只建档与归档，不解析资料内容；字段仍需人工核对后录入"},
              {"workspace_id": ws, "next": f"/pages/商品档案.html?product_id={pid}"})


@bp.get("/thumbs")
def thumbs():
    """商品列表缩略图：只返回每个商品的第一张图 asset_id，避免列表逐条拉详情。"""
    ws = _ws()
    raw = (request.args.get("ids") or "").strip()
    ids = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            ids.append(int(part))
    if not ids:
        return ok({}, {"workspace_id": ws})
    placeholders = ",".join("?" for _ in ids)
    rows = db.query(
        f"SELECT product_id, MIN(id) AS id FROM media_assets WHERE workspace_id = ? AND kind = 'image' "
        f"AND product_id IN ({placeholders}) GROUP BY product_id",
        (ws, *ids),
    )
    return ok({str(r["product_id"]): r["id"] for r in rows}, {"workspace_id": ws})


@bp.post("/product_lock")
def product_lock():
    ws = _ws()
    body = _body()
    pid = body.get("product_id") or body.get("id")
    if not pid:
        raise BadRequest("缺少 product_id", "body 形如 {\"product_id\":1,\"fields\":[\"title\"],\"locked\":true}",
                         code="E_OPS_PARAM")
    row = _product_exists(int(pid), ws)
    fields = body.get("fields") or []
    if isinstance(fields, str):
        fields = [fields]
    if not isinstance(fields, list) or not fields:
        raise BadRequest("fields 必须是非空数组", "传要锁定的字段名，如 title/cost_cny", code="E_OPS_PARAM")
    locked = body.get("locked", True)
    current = _json(row.get("locked_fields_json"), [])
    if not isinstance(current, list):
        current = []
    next_fields = sorted(set(current) | set(map(str, fields))) if locked else [f for f in current if f not in set(map(str, fields))]
    db.execute(
        "UPDATE products SET locked_fields_json = ?, locked_at = ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
        (json.dumps(next_fields, ensure_ascii=False), _now_iso() if next_fields else None, _now_iso(), ws, int(pid)),
    )
    events.emit("ops.product_lock", "product", int(pid), {"locked": next_fields}, actor="api", workspace_id=ws)
    return ok({"product_id": int(pid), "locked_fields": next_fields}, {"workspace_id": ws})


@bp.post("/variant_save")
def variant_save():
    ws = _ws()
    body = _body()
    pid = body.get("product_id")
    if not pid:
        raise BadRequest("缺少 product_id", "从商品档案进入", code="E_OPS_PARAM")
    _product_exists(int(pid), ws)
    name = str(body.get("variant_name") or "").strip()
    sku = str(body.get("merchant_sku") or "").strip()
    if not name and not sku:
        raise BadRequest("变体名和 SKU 至少填一个", "例如 variant_name=Black / merchant_sku=SKU-BLK", code="E_OPS_PARAM")
    try:
        stock = int(body.get("stock") or 0)
    except (TypeError, ValueError) as exc:
        raise BadRequest("库存必须是整数", "0–999999", code="E_OPS_PARAM") from exc
    price = body.get("price")
    promo = body.get("promo_price")
    position = int(body.get("position") or 0)
    now = db.now_iso()
    vid = body.get("id")
    if vid:
        existing = db.query_one("SELECT id FROM product_variants WHERE id = ? AND workspace_id = ? AND product_id = ?",
                                (int(vid), ws, int(pid)))
        if not existing:
            raise NotFound("变体不存在", "刷新商品后重试", code="E_OPS_VARIANT")
        db.execute(
            "UPDATE product_variants SET variant_name = ?, merchant_sku = ?, stock = ?, price = ?, promo_price = ?, "
            "position = ? WHERE id = ? AND workspace_id = ?",
            (name or None, sku or None, stock, str(price) if price not in (None, "") else None,
             str(promo) if promo not in (None, "") else None, position, int(vid), ws),
        )
        new_id = int(vid)
    else:
        count = _count("SELECT COUNT(*) FROM product_variants WHERE workspace_id = ? AND product_id = ?", (ws, int(pid)))
        if count >= 20:
            raise BadRequest("单个商品最多 20 个变体", "上架时最多取 3 个变体；先精简", code="E_OPS_VARIANT_LIMIT")
        new_id = db.execute(
            "INSERT INTO product_variants (workspace_id, product_id, variant_name, merchant_sku, stock, price, "
            "promo_price, position, is_test, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
            (ws, int(pid), name or None, sku or None, stock, str(price) if price not in (None, "") else None,
             str(promo) if promo not in (None, "") else None, position, now),
        )
    db.execute("UPDATE products SET updated_at = ? WHERE workspace_id = ? AND id = ?", (now, ws, int(pid)))
    events.emit("ops.variant_save", "product", int(pid), {"variant_id": new_id}, actor="api", workspace_id=ws)
    return ok({"variant_id": new_id}, {"workspace_id": ws})


@bp.post("/variant_delete")
def variant_delete():
    ws = _ws()
    body = _body()
    pid = body.get("product_id")
    vid = body.get("id")
    if not pid or not vid:
        raise BadRequest("缺少 product_id / id", "body 形如 {\"product_id\":1,\"id\":2}", code="E_OPS_PARAM")
    row = db.query_one("SELECT id FROM product_variants WHERE id = ? AND workspace_id = ? AND product_id = ?",
                       (int(vid), ws, int(pid)))
    if not row:
        raise NotFound("变体不存在", "刷新后重试", code="E_OPS_VARIANT")
    db.execute("DELETE FROM product_variants WHERE id = ? AND workspace_id = ?", (int(vid), ws))
    db.execute("UPDATE products SET updated_at = ? WHERE workspace_id = ? AND id = ?", (db.now_iso(), ws, int(pid)))
    events.emit("ops.variant_delete", "product", int(pid), {"variant_id": int(vid)}, actor="api", workspace_id=ws)
    return ok({"deleted": int(vid)}, {"workspace_id": ws})


@bp.get("/tiktok_products")
def tiktok_products():
    ws = _ws()
    keyword = (request.args.get("keyword") or "").strip()
    page = max(1, _arg_int("page", 1) or 1)
    size = max(1, min(100, _arg_int("size", 20) or 20))
    sql = ("SELECT t.*, p.title AS local_title FROM tiktok_products t LEFT JOIN products p "
           "ON p.id = t.product_id AND p.workspace_id = t.workspace_id WHERE t.workspace_id = ?")
    params = [ws]
    if keyword:
        sql += " AND (t.title LIKE ? OR t.shop_id LIKE ? OR t.product_id LIKE ?)"
        params += [f"%{keyword}%"] * 3
    sql += " ORDER BY t.id DESC"
    rows = db.query(sql, tuple(params))
    total = len(rows)
    start = (page - 1) * size
    return ok(rows[start:start + size], {
        "workspace_id": ws, "total": total, "page": page, "size": size,
        "note": "TikTok 镜像只读；本机不连接平台，学员自填店铺凭证后拉取",
    })


# ---------------------------------------------------------------- 1688 选品

FAVORITES_SNAPSHOT_FILE = "1688_favorites_snapshot.json"
FAVORITES_PAGE_URL = "https://purchase.1688.com/favorites/favorite_offer.htm"
FAVORITES_MAX_IMPORT = 500


def _favorites_snapshot_path() -> Path:
    return Path(settings.DATA_DIR) / FAVORITES_SNAPSHOT_FILE


def _read_favorites_snapshot() -> dict:
    path = _favorites_snapshot_path()
    if not path.is_file():
        return {}
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return snapshot if isinstance(snapshot, dict) else {}


def _write_favorites_snapshot(snapshot: dict) -> None:
    path = _favorites_snapshot_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path)


def _favorite_item_to_normalized(item: dict) -> dict | None:
    """把收藏页导出的行收成候选池可用的真实商品字段。

    收藏页只有 offer_id / 标题 / 价格 / 主图 / 详情链接；供应商、起订量等
    一律保持 None，由页面显示“待补”，不补默认值。
    """
    if not isinstance(item, dict):
        return None
    offer_id = str(item.get("offer_id") or item.get("offerId") or item.get("id") or "").strip()
    if not offer_id.isdigit():
        return None
    title = str(item.get("title") or item.get("subject") or item.get("productTitle") or "").strip()
    if not title:
        return None

    price = item.get("price_min") or item.get("price") or item.get("priceMin")
    if isinstance(price, dict):
        price = price.get("price") or price.get("value")
    if isinstance(price, str):
        price = price.replace("¥", "").replace("￥", "").replace(",", "").strip()

    image = item.get("image") or item.get("image_url") or item.get("img")
    if isinstance(image, dict):
        image = image.get("url") or image.get("imageUrl")
    if not image and isinstance(item.get("images"), list) and item["images"]:
        first = item["images"][0]
        image = first.get("url") if isinstance(first, dict) else first

    detail_url = str(item.get("detail_url") or "").strip()
    if not detail_url.startswith(("http://", "https://")):
        detail_url = f"https://detail.1688.com/offer/{offer_id}.html"

    raw = {"offerId": offer_id, "subject": title}
    if image:
        raw["offerImage"] = {"imageUrl": str(image)}
    if price not in (None, ""):
        raw["offerPrice"] = {"price": price}
    row = normalize_search_item(raw)
    row["detail_url"] = detail_url
    row["image"] = str(image) if image else row.get("image")
    if price not in (None, ""):
        row["price_min"] = row.get("price_min") or str(price)
    row["price_max"] = row.get("price_max") or row.get("price_min")
    return row


@bp.post("/favorites_capture")
def favorites_capture():
    """用本机浏览器只读采集 1688 收藏页，并写入候选池。"""
    ws = _ws()
    try:
        captured = favorites_browser.capture_favorites()
    except favorites_browser.FavoritesLoginRequired as exc:
        raise AppError(
            exc.message,
            "首次使用点「登录 1688」，在弹出的窗口里扫码；登录完成后会自动继续同步",
            code=exc.code,
            http_status=401,
            extra={"login_required": True},
        ) from exc
    except favorites_browser.FavoritesCaptureError as exc:
        raise AppError(
            exc.message,
            exc.hint,
            code=exc.code,
            http_status=502,
        ) from exc

    items = captured.get("items") or []
    if len(items) > FAVORITES_MAX_IMPORT:
        raise BadRequest(
            f"一次最多导入 {FAVORITES_MAX_IMPORT} 条",
            "收藏夹太多；先取消一部分收藏，或联系维护的人分批采集",
            code="E_OPS_PARAM",
        )

    normalized: list[dict] = []
    rejected: list[dict] = []
    for index, item in enumerate(items, start=1):
        row = _favorite_item_to_normalized(item)
        if not row:
            rejected.append({"index": index, "reason": "缺 numeric offer_id 或标题"})
            continue
        normalized.append(row)

    result = {"summary": {}}
    if normalized:
        result = offer_service.collect(
            "ali1688_openapi",
            {"mode": "search", "items": normalized},
            workspace_id=ws,
            actor="favorites_capture",
            limit=len(normalized),
            persist=True,
        )

    now = datetime.now().astimezone().isoformat(timespec="seconds")
    snapshot_items = [
        {
            "offer_id": row.get("offer_id"),
            "title": row.get("title"),
            "price": row.get("price_min"),
            "image": row.get("image"),
            "detail_url": row.get("detail_url"),
        }
        for row in normalized
    ]
    snapshot = {
        "synced_at": captured.get("captured_at") or now,
        "imported_at": now,
        "source": captured.get("source") or "1688 收藏页 · 浏览器只读采集",
        "source_url": captured.get("source_url") or FAVORITES_PAGE_URL,
        "count": len(normalized),
        "received": len(items),
        "rejected_count": len(rejected),
        "invalid_count": captured.get("invalid_count"),
        "declared_total": captured.get("declared_total"),
        "empty": bool(captured.get("empty")),
        "note": "由本机浏览器只读采集 1688 收藏页；不调用官方收藏接口，不改收藏关系。",
        "items": snapshot_items,
    }
    _write_favorites_snapshot(snapshot)
    return ok({
        "count": len(normalized),
        "received": len(items),
        "declared_total": captured.get("declared_total"),
        "invalid_count": captured.get("invalid_count"),
        "empty": bool(captured.get("empty")),
        "summary": result.get("summary") or {},
        "rejected": rejected,
        "snapshot": {key: value for key, value in snapshot.items() if key != "items"},
    }, {"workspace_id": ws, "next": "/api/v1/m1/offers?limit=500"})


@bp.post("/favorites_login")
def favorites_login():
    """打开一个可见的 Chrome 登录窗；登录完成后前端自动继续同步。"""
    try:
        state = favorites_browser.start_login_window()
    except favorites_browser.FavoritesCaptureError as exc:
        raise AppError(exc.message, exc.hint, code=exc.code, http_status=502) from exc
    return ok(state, {"workspace_id": _ws()})


@bp.get("/favorites_login_status")
def favorites_login_status():
    return ok(favorites_browser.login_status(), {"workspace_id": _ws()})


@bp.get("/favorites_status")
def favorites_status():
    """收藏快照状态：只读本机快照，不调用 1688 收藏接口。"""
    ws = _ws()
    snapshot = _read_favorites_snapshot()
    items = snapshot.get("items") if isinstance(snapshot.get("items"), list) else []
    current_pool_count = _count("SELECT COUNT(*) FROM sourcing_offers WHERE workspace_id = ?", (ws,))
    return ok({
        "available": bool(snapshot),
        "synced_at": snapshot.get("synced_at"),
        "imported_at": snapshot.get("imported_at"),
        "count": snapshot.get("count", len(items)),
        "received": snapshot.get("received"),
        "rejected_count": snapshot.get("rejected_count"),
        "invalid_count": snapshot.get("invalid_count"),
        "declared_total": snapshot.get("declared_total"),
        "empty": snapshot.get("empty"),
        "current_pool_count": current_pool_count,
        "source": snapshot.get("source") or "1688 收藏页",
        "source_url": snapshot.get("source_url") or FAVORITES_PAGE_URL,
        "download_url": "/api/v1/ops/favorites_snapshot" if items else None,
        "note": "由本机浏览器只读采集 1688 收藏页；不调用官方收藏接口，不改收藏关系。",
    }, {"workspace_id": ws})


@bp.get("/favorites_snapshot")
def favorites_snapshot():
    """下载上次收藏快照 JSON，便于备份或重新导入。"""
    path = _favorites_snapshot_path()
    if not path.is_file():
        raise NotFound("还没有收藏快照", "先在 1688 收藏页采集一次并导入", code="E_OPS_FAVORITES_EMPTY")
    return send_file(
        path,
        mimetype="application/json",
        as_attachment=True,
        download_name="1688收藏快照.json",
        max_age=0,
    )


@bp.post("/favorites_import")
def favorites_import():
    """导入收藏页快照到候选池；只写本地库，不访问 1688 收藏页。"""
    ws = _ws()
    body = _body()
    raw_items = body.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise BadRequest("缺少 items", "传收藏页导出的 JSON 数组", code="E_OPS_PARAM")
    if len(raw_items) > FAVORITES_MAX_IMPORT:
        raise BadRequest(
            f"一次最多导入 {FAVORITES_MAX_IMPORT} 条",
            "把收藏快照拆成多个文件分批导入",
            code="E_OPS_PARAM",
        )

    normalized: list[dict] = []
    rejected: list[dict] = []
    for index, item in enumerate(raw_items, start=1):
        row = _favorite_item_to_normalized(item)
        if not row:
            rejected.append({"index": index, "reason": "缺 numeric offer_id 或标题"})
            continue
        normalized.append(row)
    if not normalized:
        raise BadRequest(
            "没有可导入的收藏商品",
            "每行至少要包含 numeric offer_id 和 title；收藏页的失效商品也要保留标题",
            code="E_OPS_PARAM",
        )

    result = offer_service.collect(
        "ali1688_openapi",
        {"mode": "search", "items": normalized},
        workspace_id=ws,
        actor="favorites_import",
        limit=len(normalized),
        persist=True,
    )
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    snapshot_items = [
        {
            "offer_id": row.get("offer_id"),
            "title": row.get("title"),
            "price": row.get("price_min"),
            "image": row.get("image"),
            "detail_url": row.get("detail_url"),
        }
        for row in normalized
    ]
    snapshot = {
        "synced_at": str(body.get("synced_at") or now),
        "imported_at": now,
        "source": str(body.get("source") or "收藏快照 JSON"),
        "source_url": str(body.get("source_url") or FAVORITES_PAGE_URL),
        "count": len(normalized),
        "received": len(raw_items),
        "rejected_count": len(rejected),
        "invalid_count": body.get("invalid_count"),
        "note": "收藏页没有 1688 开放读取接口；本文件是本机快照，不是实时同步结果。",
        "items": snapshot_items,
    }
    _write_favorites_snapshot(snapshot)
    return ok({
        "summary": result.get("summary") or {},
        "imported": len(normalized),
        "rejected": len(rejected),
        "rejected_rows": rejected[:20],
        "snapshot": {key: value for key, value in snapshot.items() if key != "items"},
    }, {"workspace_id": ws, "next": "/api/v1/m1/offers?limit=500"})


@bp.get("/sourcing_stats")
def sourcing_stats():
    ws = _ws()
    rows = db.query("SELECT * FROM sourcing_offers WHERE workspace_id = ? ORDER BY id DESC", (ws,))
    total = len(rows)
    by_status = {}
    by_category = {}
    prices = []
    image_counts = 0
    missing = 0
    for row in rows:
        status = row.get("status") or "candidate"
        by_status[status] = by_status.get(status, 0) + 1
        cat = (row.get("category_path") or "未分类").split(">")[0].strip() or "未分类"
        by_category[cat] = by_category.get(cat, 0) + 1
        try:
            if row.get("price_min") not in (None, ""):
                prices.append(float(row["price_min"]))
        except Exception:
            pass
        main_images = _json(row.get("main_images_json"), [])
        if isinstance(main_images, list) and main_images:
            image_counts += 1
        if row.get("missing_json"):
            missing += 1
    batches = db.query("SELECT * FROM sourcing_batches WHERE workspace_id = ? ORDER BY id DESC LIMIT 8", (ws,))
    return ok({
        "total": total,
        "by_status": by_status,
        "by_category": dict(sorted(by_category.items(), key=lambda kv: kv[1], reverse=True)[:12]),
        "price": {
            "min": min(prices) if prices else None,
            "max": max(prices) if prices else None,
            "currency": "CNY",
            "note": "价格为 1688 报价原值，不含运费/代发服务费",
        },
        "with_images": image_counts,
        "missing_fields": missing,
        "batches": batches,
        "offer_endpoint": "/api/v1/m1/offers",
        "connector": ali1688.status(),
    }, {"workspace_id": ws})


@bp.get("/offer_search")
def offer_search():
    """1688 官方关键词搜索；只读、不落库。无凭证返回 200 + configured=false。"""
    ws = _ws()
    keyword = (request.args.get("q") or "").strip()
    if not keyword:
        raise BadRequest("缺少搜索关键词", "?q=折叠椅", code="E_OPS_PARAM")
    page = max(1, _arg_int("page", 1) or 1)
    size = max(1, min(_arg_int("size", 20) or 20, 50))
    price_min = _arg_float("price_min")
    price_max = _arg_float("price_max")
    category_ids = [item.strip() for item in (request.args.get("category_ids") or "").split(",") if item.strip()]
    raw_filters = [item.strip() for item in (request.args.get("filters") or "").split(",") if item.strip()]
    unknown = [item for item in raw_filters if item not in ALLOWED_SEARCH_FILTERS]
    if unknown:
        raise BadRequest(
            f"不支持的 1688 筛选：{', '.join(unknown)}",
            "可用：" + " / ".join(ALLOWED_SEARCH_FILTERS),
            code="E_OPS_PARAM",
        )
    connector = ali1688.status()
    if not connector["configured"]:
        return ok({
            "configured": False,
            "keyword": keyword,
            "page": page,
            "page_size": size,
            "total": 0,
            "items": [],
            "note": "未配置 1688 开放平台凭证，不能做真实搜索；页面不会用演示商品冒充结果。",
            "connector": connector,
        }, {"workspace_id": ws, "source": "none"})
    try:
        result = ali1688.search_products(
            keyword,
            page=page,
            page_size=size,
            price_min=price_min,
            price_max=price_max,
            category_ids=category_ids,
            filters=raw_filters,
        )
    except AppError as exc:
        return _err(exc)
    items = result.get("items") or []
    for item in items:
        item["detail_pending"] = True
    prices = [item.get("price_min") for item in items if item.get("price_min") is not None]
    suppliers = {item.get("supplier_id") or item.get("supplier_name") for item in items if item.get("supplier_id") or item.get("supplier_name")}
    return ok({
        "configured": True,
        "keyword": keyword,
        "page": result["page"],
        "page_size": result["page_size"],
        "total": result["total"],
        "has_more": result["has_more"],
        "items": items,
        "stats": {
            "result_count": len(items),
            "supplier_count": len(suppliers),
            "with_image": sum(1 for item in items if item.get("image")),
            "price_min": min(prices) if prices else None,
            "price_max": max(prices) if prices else None,
            "detail_pending": len(items),
        },
        "fetched_at": result.get("fetched_at"),
        "api": result.get("api"),
        "note": "搜索摘要只读；重量/尺寸/材质等需点「补商详」后再核对，不用默认值补。",
        "connector": connector,
    }, {"workspace_id": ws, "source": "1688_openapi", "read_only": True})


@bp.post("/offer_pool_add")
def offer_pool_add():
    """把搜索结果批量并入候选池；只写本地库，不向 1688 下单。"""
    ws = _ws()
    body = _body()
    items = body.get("items")
    if not isinstance(items, list) or not items:
        raise BadRequest("缺少 items", "从 /offer_search 的结果里勾选后提交", code="E_OPS_PARAM")
    if len(items) > 50:
        raise BadRequest("一次最多入池 50 条", "分两批提交", code="E_OPS_PARAM")
    if not ali1688.configured:
        raise AppError(
            "1688 开放平台未配置，不能导入真实搜索结果",
            "先填 ALI1688_APP_KEY / ALI1688_APP_SECRET / ALI1688_ACCESS_TOKEN",
            code="E_SRC_UNAVAILABLE",
        )
    clean_items = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if not str(item.get("offer_id") or "").strip():
            continue
        if not (item.get("title") or "").strip():
            continue
        clean_items.append(item)
    if not clean_items:
        raise BadRequest(
            "没有可入池的商品",
            "每一条至少要拿到明文 offer_id 和标题；只有 openOfferId 时需先用商详/解密接口换出 offerId",
            code="E_OPS_PARAM",
        )
    result = offer_service.collect(
        "ali1688_openapi",
        {"mode": "search", "items": clean_items},
        workspace_id=ws,
        actor="api",
        limit=50,
        persist=True,
    )
    return ok(result, {"workspace_id": ws, "next": "/api/v1/m1/offers?limit=500"})


@bp.get("/offer_detail_live")
def offer_detail_live():
    """实时读取 1688 分销商详；只读，不落库。"""
    ws = _ws()
    offer_id = (request.args.get("offer_id") or "").strip()
    if not offer_id:
        raise BadRequest("缺少 offer_id", "?offer_id=68000000001", code="E_OPS_PARAM")
    try:
        detail = ali1688.get_product_detail(offer_id)
    except AppError as exc:
        return _err(exc)
    pool = db.query_one(
        "SELECT id, offer_id, title, status, missing_json, collected_at FROM sourcing_offers "
        "WHERE workspace_id = ? AND offer_id = ?", (ws, offer_id)
    )
    if pool:
        pool["missing"] = _json(pool.pop("missing_json", None), [])
    return ok({
        "offer_id": offer_id,
        "detail": detail,
        "pool": pool,
        "api": detail.get("api"),
        "note": "实时商详只读；字段缺失就显示待补，不用 0 或行业均值补。",
    }, {"workspace_id": ws, "source": "1688_openapi", "read_only": True})


@bp.post("/offer_detail_sync")
def offer_detail_sync():
    """把实时商详并入候选池（新增或补全），不向 1688 下单。"""
    ws = _ws()
    body = _body()
    offer_id = str(body.get("offer_id") or "").strip()
    if not offer_id:
        raise BadRequest("缺少 offer_id", "body: {\"offer_id\":\"68000000001\"}", code="E_OPS_PARAM")
    if not ali1688.configured:
        raise AppError(
            "1688 开放平台未配置，不能补商详",
            "先填 ALI1688_APP_KEY / ALI1688_APP_SECRET / ALI1688_ACCESS_TOKEN",
            code="E_SRC_UNAVAILABLE",
        )
    try:
        detail = ali1688.get_product_detail(offer_id)
    except AppError as exc:
        return _err(exc)
    result = offer_service.collect(
        "ali1688_openapi",
        {"mode": "detail_items", "items": [detail]},
        workspace_id=ws,
        actor="api",
        limit=1,
        persist=True,
    )
    return ok({"detail": detail, "pool": result}, {"workspace_id": ws, "next": "/api/v1/m1/offers?limit=500"})



    ws = _ws()
    body = _body()
    offer_id = body.get("offer_id") or body.get("id")
    status = str(body.get("status") or "").strip()
    if offer_id in (None, ""):
        raise BadRequest("缺少 offer_id", "从候选列表取", code="E_OPS_PARAM")
    if status not in {"candidate", "picked", "rejected", "imported"}:
        raise BadRequest("status 只能是 candidate/picked/rejected/imported", "picked=候选，rejected=淘汰", code="E_OPS_PARAM")
    row = db.query_one("SELECT id FROM sourcing_offers WHERE workspace_id = ? AND id = ?", (ws, int(offer_id)))
    if not row:
        raise NotFound("候选不存在", "刷新候选列表", code="E_OPS_OFFER")
    db.execute("UPDATE sourcing_offers SET status = ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
               (status, db.now_iso(), ws, int(offer_id)))
    events.emit("ops.offer_status", "sourcing_offer", int(offer_id), {"status": status}, actor="api", workspace_id=ws)
    return ok({"offer_id": int(offer_id), "status": status}, {"workspace_id": ws})


@bp.post("/ali1688_credentials")
def ali1688_credentials():
    """只写本机 .env 的 1688 凭证；空字段保留旧值，响应不回显 Secret/Token。"""
    _local_only()
    body = _body()
    ali_credentials.save_credentials(body)
    status = ali1688.status()
    return ok({**status, "saved": True, "hot_reloaded": True},
              {"note": "凭证只在本机 .env，已热更新到当前进程；页面不保存、不显示明文。"})


@bp.post("/ali1688_test")
def ali1688_test():
    """保存后立刻做一次 3 条的小搜索，验证 AppKey/签名/权限是否真能通。"""
    _local_only()
    body = _body() if request.get_json(silent=True) is not None else {}
    keyword = str(body.get("keyword") or "折叠椅").strip()[:60]
    if not ali1688.configured:
        return ok({"tested": False, "ok": False, "configured": False,
                   "message": "凭证未齐：AppKey / AppSecret / AccessToken 三项都填了才测。"})
    try:
        result = ali1688.search_products(keyword, page=1, page_size=3)
    except AppError as exc:
        return ok({"tested": True, "ok": False, "configured": True, "keyword": keyword,
                   "error": {"code": exc.code, "message": exc.message, "hint": exc.hint}})
    items = result.get("items") or []
    first = items[0] if items else {}
    return ok({
        "tested": True, "ok": True, "configured": True, "keyword": keyword,
        "count": len(items), "total": result.get("total"),
        "first_title": first.get("title"),
        "api": result.get("api"),
        "message": f"接口连通，返回 {len(items)} 条测试结果。",
    }, {"read_only": True})


@bp.post("/ali1688_refresh")
def ali1688_refresh():
    """用 refresh_token 换 access_token；官方 getToken 不签名。"""
    _local_only()
    result = ali_credentials.refresh_access_token()
    return ok(result, {"note": "只更新本机 .env 的 token，不显示明文。"})


def _local_only() -> None:
    if request.remote_addr not in {"127.0.0.1", "::1", None}:
        raise NotFound("接口只允许本机调用", "从本机 127.0.0.1 页面操作", code="E_OPS_LOCAL_ONLY")


@bp.get("/ali1688_capabilities")
def ali1688_capabilities():
    """返回 1688 采购解决方案的接口目录与本机授权状态。"""
    data = ali1688_catalog()
    data["runtime"] = {
        "configured": bool(ali1688.configured),
        "mode": settings.ALI1688_MODE,
        "app_key": mask(settings.ALI1688_APP_KEY),
        "search_api": ali1688.search_api,
        "detail_api": ali1688.detail_api,
        "detail_available": bool(settings.ALI1688_DETAIL_AVAILABLE),
    }
    return ok(data, {"workspace_id": _ws(), "source": "open.1688.com"})


@bp.post("/ali1688_api_call")
def ali1688_api_call():
    """受控调用 1688 方案内 API；写操作必须带同 API 名的二次确认文本。"""
    _local_only()
    body = _body()
    name = str(body.get("api_name") or "").strip()
    if not name:
        raise BadRequest("缺少 api_name", "从 API 能力列表里选一个接口", code="E_OPS_PARAM")
    catalog = ali1688_catalog()
    entry = next((row for row in (item for group in catalog["groups"] for item in group["items"])
                  if row["name"] == name), None)
    if not entry:
        raise BadRequest("接口不在当前采购解决方案目录里", "不要手填未授权接口名", code="E_OPS_PARAM")
    params = body.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise BadRequest("params 必须是对象", '例如 {"page": 1, "pageSize": 20}', code="E_OPS_PARAM")
    if entry["kind"] == "write":
        if body.get("confirm") is not True or str(body.get("confirm_text") or "").strip() != name:
            raise AppError(
                "这是写操作，未完成二次确认",
                f"必须勾选确认，并把确认文本填成接口名：{name}",
                code="E_OPS_WRITE_CONFIRM",
            )
    if not ali1688.configured:
        raise AppError(
            "1688 开放平台未配置",
            "先在 .env 填齐 AppKey / AppSecret / AccessToken",
            code="E_SRC_UNAVAILABLE",
        )
    try:
        result = ali1688.call(f'{entry["namespace"]}/{name}', params, method=entry.get("method", "POST"))
    except AppError as exc:
        return _err(exc)
    return ok({
        "api_name": name,
        "title": entry["title"],
        "kind": entry["kind"],
        "namespace": entry["namespace"],
        "params": params,
        "data": result.get("data"),
        "raw": result.get("raw"),
        "called_at": _now_iso(),
        "confirmation": {
            "required": entry["kind"] == "write",
            "confirmed": bool(body.get("confirm")),
        },
    }, {"workspace_id": _ws(), "source": "1688_openapi", "no_auto_side_effect": True})


@bp.get("/connectors")
def connectors():
    ws = _ws()
    batches = db.query("SELECT id, mode, status, total, created, updated, skipped, conflict, created_at "
                       "FROM sourcing_batches WHERE workspace_id = ? ORDER BY id DESC LIMIT 3", (ws,))
    tiktok = {
        "status": "not_connected",
        "label": "未接入（学员自填）",
        "note": "本机不做真实 TikTok 调用；分享给学员后，由学员在自己的 .env / 自己的店铺系统里填凭证，平台适配器再拉取。",
        "requires": ["TikTok Shop App Key", "App Secret", "店铺授权 access_token", "region/shop_id"],
        "live_calls": False,
    }
    return ok({
        "workspace_id": ws,
        "ali1688": ali1688.status(),
        "ali1688_last_batches": batches,
        "tiktok": tiktok,
        "model": {"mode": settings.llm_mode, "mock": settings.is_mock, "key_present": settings.key_present},
        "db": {"path": str(settings.DB_PATH), "tables": len(db.TABLE_NAMES)},
    })


def _run_job(job_id: int, ws: str, payload: dict) -> None:
    try:
        db.execute("UPDATE ops_jobs SET status = 'running', updated_at = ? WHERE id = ?", (_now_iso(), job_id))
        mode = payload.get("mode") or "keyword"
        result = {}
        if mode == "offer":
            offer_ids = payload.get("offer_ids") or []
            if not offer_ids:
                raw_ref = str(payload.get("ref") or "").strip()
                offer_ids = [raw_ref] if raw_ref else []
            if not offer_ids:
                raise BadRequest("缺少 offer 编号", "offer 模式要传 offer_ids 或 ref", code="E_OPS_PARAM")
            result = offer_service.collect(
                "ali1688_openapi",
                {"mode": "detail", "offer_ids": offer_ids},
                workspace_id=ws,
                actor="worker",
                limit=min(len(offer_ids), 50),
                persist=True,
            )
            result["note"] = "已按 1688 分销商详写入候选池；缺字段留在 missing，不用默认值补"
        elif mode == "keyword":
            keyword = str(payload.get("keyword") or payload.get("ref") or "").strip()
            if not keyword:
                raise BadRequest("缺少 keyword", "关键词同步需要 keyword", code="E_OPS_PARAM")
            result = offer_service.collect(
                "ali1688_openapi",
                {"mode": "search", "keyword": keyword, "page": 1, "page_size": 50},
                workspace_id=ws,
                actor="worker",
                limit=50,
                persist=True,
            )
            result["note"] = "已按 1688 关键词搜索写入候选池；重量/尺寸等需补商详"
        elif mode == "favorites":
            result = {
                "fetched": 0,
                "note": "收藏夹增量需要 1688 买家收藏接口映射；未配置 ALI1688_READ_APIS 时不抓取、不编候选",
            }
        else:
            raise BadRequest(f"未知同步模式：{mode}", "mode 只能是 keyword/offer/favorites", code="E_OPS_PARAM")
        db.execute("UPDATE ops_jobs SET status = 'done', result_json = ?, updated_at = ? WHERE id = ?",
                   (json.dumps(result, ensure_ascii=False), _now_iso(), job_id))
        events.emit("ops.sourcing_sync", "job", job_id, result, actor="worker", workspace_id=ws)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        message = getattr(exc, "message", None) or str(exc)
        db.execute("UPDATE ops_jobs SET status = 'failed', error = ?, updated_at = ? WHERE id = ?",
                   (message, _now_iso(), job_id))
        events.emit("ops.sourcing_sync_failed", "job", job_id, {"error": message}, actor="worker", workspace_id=ws)


@bp.post("/sourcing_sync")
def sourcing_sync():
    ws = _ws()
    body = _body()
    mode = str(body.get("mode") or "keyword").strip()
    if mode not in {"keyword", "offer", "favorites"}:
        raise BadRequest("mode 只能是 keyword/offer/favorites", "关键词/商品ID/收藏夹", code="E_OPS_PARAM")
    if mode in {"keyword", "offer"} and not ali1688.configured and settings.ALI1688_MODE in {"auto", "openapi"}:
        # 没凭证不排队空跑，直接给可执行提示
        if settings.ALI1688_MODE == "openapi" or not ali1688.configured:
            raise AppError(
                "1688 开放平台未配置，不能做增量同步",
                "在系统页填 ALI1688_APP_KEY / APP_SECRET / ACCESS_TOKEN；或把 ALI1688_MODE 改成 scrape 用详情页抓取（仅单条/关键词）",
                code="E_SRC_UNAVAILABLE",
            )
    job_id = db.execute(
        "INSERT INTO ops_jobs (workspace_id, kind, status, payload_json, created_at, updated_at) "
        "VALUES (?, 'sourcing_sync', 'queued', ?, ?, ?)",
        (ws, json.dumps(body, ensure_ascii=False), _now_iso(), _now_iso()),
    )
    thread = threading.Thread(target=_run_job, args=(job_id, ws, body), daemon=True)
    thread.start()
    return ok({"job_id": job_id, "status": "queued"}, {"workspace_id": ws, "poll": f"/api/v1/ops/jobs?job_id={job_id}"})


@bp.get("/jobs")
def jobs():
    ws = _ws()
    job_id = _arg_int("job_id")
    if job_id:
        row = db.query_one("SELECT * FROM ops_jobs WHERE workspace_id = ? AND id = ?", (ws, job_id))
        if not row:
            raise NotFound("任务不存在", "刷新任务列表", code="E_OPS_JOB")
        row["payload"] = _json(row.pop("payload_json", None), {})
        row["result"] = _json(row.pop("result_json", None), {})
        return ok(row, {"workspace_id": ws})
    rows = db.query("SELECT id, kind, status, error, created_at, updated_at FROM ops_jobs "
                    "WHERE workspace_id = ? ORDER BY id DESC LIMIT 30", (ws,))
    return ok(rows, {"workspace_id": ws})


# ---------------------------------------------------------------- 采集台 · 关键词组与轮次

def _group_row(row: dict) -> dict:
    item = dict(row)
    item["keywords"] = _json(item.pop("keywords_json", None), [])
    return item


@bp.get("/collect_groups")
def collect_groups():
    ws = _ws()
    rows = [_group_row(r) for r in db.query(
        "SELECT * FROM ops_collect_groups WHERE workspace_id = ? ORDER BY id DESC", (ws,)
    )]
    for group in rows:
        rounds = db.query(
            "SELECT id, keyword, round_no, status, collected, kept, dup, snapshot_ref, snapshot_id, started_at, finished_at "
            "FROM ops_collect_rounds WHERE workspace_id = ? AND group_id = ? ORDER BY id DESC",
            (ws, group["id"])
        )
        group["rounds"] = rounds
        group["round_count"] = len(rounds)
        group["last_round"] = rounds[0] if rounds else None
    return ok(rows, {"workspace_id": ws, "total": len(rows), "max_keywords": 30, "target_per_keyword": 300})


@bp.post("/collect_group_save")
def collect_group_save():
    ws = _ws()
    body = _body()
    name = str(body.get("name") or "").strip()
    keywords = body.get("keywords") or []
    if isinstance(keywords, str):
        keywords = [k.strip() for k in keywords.replace("\n", ",").split(",") if k.strip()]
    if not name:
        raise BadRequest("缺少集合名称", "例如“玄关柜 · 美区冬季”", code="E_OPS_PARAM")
    if not isinstance(keywords, list) or not keywords:
        raise BadRequest("至少填 1 个关键词", "英文关键词，逗号或换行分隔", code="E_OPS_PARAM")
    keywords = [str(k).strip() for k in keywords if str(k).strip()]
    if len(keywords) > 30:
        raise BadRequest("关键词最多 30 个", "拆成两个集合；单关键词目标 300 条", code="E_OPS_PARAM")
    try:
        target = int(body.get("target_per_keyword") or 300)
    except (TypeError, ValueError) as exc:
        raise BadRequest("target_per_keyword 必须是整数", "建议 300，上限 300", code="E_OPS_PARAM") from exc
    target = max(20, min(300, target))
    now = _now_iso()
    gid = body.get("id")
    if gid:
        row = db.query_one("SELECT id FROM ops_collect_groups WHERE id = ? AND workspace_id = ?", (int(gid), ws))
        if not row:
            raise NotFound("集合不存在", "刷新后重试", code="E_OPS_GROUP")
        db.execute(
            "UPDATE ops_collect_groups SET name = ?, keywords_json = ?, target_per_keyword = ?, note = ?, updated_at = ? "
            "WHERE id = ? AND workspace_id = ?",
            (name, json.dumps(keywords, ensure_ascii=False), target, body.get("note"), now, int(gid), ws),
        )
        new_id = int(gid)
    else:
        new_id = db.execute(
            "INSERT INTO ops_collect_groups (workspace_id, name, keywords_json, target_per_keyword, note, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ws, name, json.dumps(keywords, ensure_ascii=False), target, body.get("note"), now, now),
        )
    events.emit("ops.collect_group_save", "collect_group", new_id, {"name": name, "keywords": len(keywords)},
                actor="api", workspace_id=ws)
    return ok({"group_id": new_id, "keywords": keywords}, {"workspace_id": ws})


@bp.post("/collect_round_open")
def collect_round_open():
    ws = _ws()
    body = _body()
    gid = body.get("group_id")
    if not gid:
        raise BadRequest("缺少 group_id", "先从关键词组进来", code="E_OPS_PARAM")
    group = db.query_one("SELECT * FROM ops_collect_groups WHERE id = ? AND workspace_id = ?", (int(gid), ws))
    if not group:
        raise NotFound("关键词组不存在", "刷新后重试", code="E_OPS_GROUP")
    keyword = str(body.get("keyword") or "").strip()
    if not keyword:
        keywords = _json(group.get("keywords_json"), [])
        keyword = keywords[0] if keywords else ""
    if not keyword:
        raise BadRequest("该组没有关键词", "先在组里加关键词", code="E_OPS_PARAM")
    snapshot_ref = str(body.get("snapshot_ref") or "").strip() or None
    snapshot_id = None
    if snapshot_ref:
        row = db.query_one("SELECT id FROM video_snapshots WHERE workspace_id = ? AND (snapshot_ref = ? OR id = ?)",
                           (ws, snapshot_ref, int(snapshot_ref) if snapshot_ref.isdigit() else -1))
        snapshot_id = row["id"] if row else None
    round_no = _count("SELECT COUNT(*) FROM ops_collect_rounds WHERE workspace_id = ? AND group_id = ?", (ws, int(gid))) + 1
    new_id = db.execute(
        "INSERT INTO ops_collect_rounds (workspace_id, group_id, keyword, round_no, snapshot_ref, snapshot_id, "
        "status, started_at) VALUES (?, ?, ?, ?, ?, ?, 'observing', ?)",
        (ws, int(gid), keyword, round_no, snapshot_ref, snapshot_id, _now_iso()),
    )
    events.emit("ops.collect_round_open", "collect_round", new_id,
                {"group_id": int(gid), "keyword": keyword, "round_no": round_no}, actor="api", workspace_id=ws)
    return ok({"round_id": new_id, "round_no": round_no, "snapshot_bound": bool(snapshot_id)},
              {"workspace_id": ws, "note": "轮次只记录观察窗口；实际采集走 TikTok 采集台/快照导入"})


@bp.get("/collect_rounds")
def collect_rounds():
    ws = _ws()
    gid = _arg_int("group_id")
    sql = "SELECT * FROM ops_collect_rounds WHERE workspace_id = ?"
    params = [ws]
    if gid:
        sql += " AND group_id = ?"
        params.append(gid)
    sql += " ORDER BY id DESC LIMIT 50"
    rows = db.query(sql, tuple(params))
    for row in rows:
        if row.get("snapshot_id"):
            row["snapshot_videos"] = _count("SELECT COUNT(*) FROM video_items WHERE workspace_id = ? AND snapshot_id = ?",
                                             (ws, row["snapshot_id"]))
        else:
            row["snapshot_videos"] = None
    comparison = None
    if len(rows) >= 2:
        a, b = rows[1], rows[0]
        comparison = _compare_rounds(ws, a, b)
    return ok({"rounds": rows, "comparison": comparison}, {"workspace_id": ws})


def _round_ids(ws: str, round_row: dict) -> set[str]:
    if not round_row.get("snapshot_id"):
        return set()
    rows = db.query("SELECT video_id FROM video_items WHERE workspace_id = ? AND snapshot_id = ?",
                    (ws, round_row["snapshot_id"]))
    return {str(r["video_id"]) for r in rows if r.get("video_id")}


def _compare_rounds(ws: str, a: dict, b: dict) -> dict:
    ids_a, ids_b = _round_ids(ws, a), _round_ids(ws, b)
    if not ids_a and not ids_b:
        return {"available": False, "note": "两轮都没有绑定快照，无法对比；先绑定快照再采一轮"}
    new_ids = sorted(ids_b - ids_a)
    overlap = sorted(ids_a & ids_b)
    missing = sorted(ids_a - ids_b)
    return {
        "available": True,
        "from_round": a.get("round_no"), "to_round": b.get("round_no"),
        "new": len(new_ids), "overlap": len(overlap), "missing": len(missing),
        "new_examples": new_ids[:5], "missing_examples": missing[:5],
    }


# ---------------------------------------------------------------- 单条分析与人工审核

CHANNELS = (
    {"key": "whisper", "label": "Whisper 转写", "status": "待补", "note": "未配置语音识别通道；不在本机编逐字稿"},
    {"key": "vision", "label": "Vision OCR", "status": "待补", "note": "未配置视觉 OCR；画面文字不猜"},
    {"key": "omni", "label": "视频/音频理解", "status": "待补", "note": "Flash/Argon 窗口注释需要模型 Key；当前不可用"},
    {"key": "desktop", "label": "桌面会员通道", "status": "待补", "note": "需人工在桌面端取关键帧与原音轨；本机不代跑"},
)


def _review_item(ws: str, item_id: int) -> dict:
    item = db.query_one("SELECT * FROM video_items WHERE id = ? AND workspace_id = ?", (int(item_id), ws))
    if not item:
        raise NotFound(f"视频不存在：#{item_id}", "刷新采集台/视频库后重选", code="E_OPS_VIDEO")
    case = db.query_one("SELECT * FROM video_cases WHERE workspace_id = ? AND video_item_id = ? ORDER BY id DESC LIMIT 1",
                        (ws, int(item_id)))
    decision = db.query_one(
        "SELECT * FROM ops_review_decisions WHERE workspace_id = ? AND video_item_id = ? ORDER BY id DESC LIMIT 1",
        (ws, int(item_id))
    )
    shots = _json(decision.get("shots_json"), []) if decision else []
    analysis = db.query_one(
        "SELECT id, title, script_json, status, ai_disclosed FROM content_items WHERE workspace_id = ? AND type = 'video' "
        "AND id = (SELECT content_item_id FROM m5_video_items WHERE id = ? AND workspace_id = ?) LIMIT 1",
        (ws, int(item_id), ws)
    )
    analysis_payload = _json(analysis.get("script_json"), {}) if analysis else None
    similar = db.query(
        "SELECT id, title, author_handle, likes, cover_path FROM video_items WHERE workspace_id = ? AND id != ? "
        "AND (product_id = ? OR title = ?) ORDER BY COALESCE(likes,0) DESC LIMIT 5",
        (ws, int(item_id), item.get("product_id"), item.get("title"))
    ) if item.get("product_id") or item.get("title") else []
    return {
        "item": item,
        "case": case,
        "decision": decision,
        "shots": shots,
        "analysis": {
            "available": bool(analysis_payload),
            "content_item_id": analysis.get("id") if analysis else None,
            "payload": analysis_payload,
            "note": "" if analysis_payload else "待补：该条还没跑结构化拆解；可先人工填镜头表再判定",
        },
        "channels": [
            {**c, "status": ("未配置" if settings.is_mock else "待人工触发")} for c in CHANNELS
        ],
        "similar": similar,
        "overlap_note": "同商品/同标题的相似案例附在上面；相似度不当作重复结论",
    }


@bp.get("/review_queue")
def review_queue():
    ws = _ws()
    rows = _review_rows(ws, 200)
    return ok(rows, {
        "workspace_id": ws, "total": len(rows),
        "rule": "只列未人工确认的结构案例；规则推断不等于看过画面",
        "approved_count": _count("SELECT COUNT(*) FROM video_cases WHERE workspace_id = ? AND credibility = 'human_verified'", (ws,)),
    })


@bp.get("/review_item")
def review_item():
    ws = _ws()
    item_id = _arg_int("id", required=True)
    return ok(_review_item(ws, int(item_id)), {"workspace_id": ws})


@bp.post("/review_start")
def review_start():
    ws = _ws()
    body = _body()
    item_id = body.get("video_item_id") or body.get("id")
    if not item_id:
        raise BadRequest("缺少 video_item_id", "从采集台/视频库选一条", code="E_OPS_PARAM")
    item = db.query_one("SELECT * FROM video_items WHERE id = ? AND workspace_id = ?", (int(item_id), ws))
    if not item:
        raise NotFound("视频不存在", "刷新后重试", code="E_OPS_VIDEO")
    existing = db.query_one("SELECT id FROM video_cases WHERE workspace_id = ? AND video_item_id = ?", (ws, int(item_id)))
    if existing:
        return ok({"case_id": existing["id"], "created": False}, {"workspace_id": ws})
    case_id = db.execute(
        "INSERT INTO video_cases (workspace_id, video_item_id, hook, structure_json, selling_points_json, "
        "evidence_json, cta, credibility, notes, is_test, created_at, updated_at, title, product_id) "
        "VALUES (?, ?, ?, '{}', '[]', '{}', NULL, 'unreviewed', NULL, 0, ?, ?, ?, ?)",
        (ws, int(item_id), item.get("title"), _now_iso(), _now_iso(), item.get("title"), item.get("product_id")),
    )
    events.emit("ops.review_start", "video_case", case_id, {"video_item_id": int(item_id)}, actor="api", workspace_id=ws)
    return ok({"case_id": case_id, "created": True}, {"workspace_id": ws})


@bp.post("/review_decide")
def review_decide():
    ws = _ws()
    body = _body()
    item_id = body.get("video_item_id") or body.get("id")
    decision = str(body.get("decision") or "").strip()
    if not item_id:
        raise BadRequest("缺少 video_item_id", "从审核工作区提交", code="E_OPS_PARAM")
    if decision not in {"approve", "reject", "mixed", "observe"}:
        raise BadRequest("decision 只能是 approve/reject/mixed/observe", "通过 / 驳回 / 混合 / 仅观察", code="E_OPS_PARAM")
    item = db.query_one("SELECT * FROM video_items WHERE id = ? AND workspace_id = ?", (int(item_id), ws))
    if not item:
        raise NotFound("视频不存在", "刷新后重试", code="E_OPS_VIDEO")
    shots = body.get("shots") or []
    if not isinstance(shots, list):
        raise BadRequest("shots 必须是数组", "每镜 {start,end,label,accept,note}", code="E_OPS_PARAM")
    notes = str(body.get("notes") or "")
    reviewer = str(body.get("reviewer") or "human")
    second = body.get("second_review") or {"status": "待补", "note": "未配置第二模型；本机不做独立复核"}
    decision_id = db.execute(
        "INSERT INTO ops_review_decisions (workspace_id, video_item_id, decision, reviewer, notes, shots_json, "
        "second_review_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (ws, int(item_id), decision, reviewer, notes, json.dumps(shots, ensure_ascii=False),
         json.dumps(second, ensure_ascii=False), _now_iso()),
    )
    case = db.query_one("SELECT * FROM video_cases WHERE workspace_id = ? AND video_item_id = ? ORDER BY id DESC LIMIT 1",
                        (ws, int(item_id)))
    credibility = {"approve": "human_verified", "reject": "rejected", "mixed": "mixed", "observe": "observe"}[decision]
    structure = {"shots": shots, "decision": decision, "reviewed_at": _now_iso(), "reviewer": reviewer}
    if case:
        db.execute(
            "UPDATE video_cases SET hook = ?, structure_json = ?, credibility = ?, notes = ?, evidence_json = ?, "
            "updated_at = ? WHERE id = ? AND workspace_id = ?",
            (item.get("title"), json.dumps(structure, ensure_ascii=False), credibility, notes,
             json.dumps({"shots": len(shots), "decision_id": decision_id}, ensure_ascii=False),
             _now_iso(), case["id"], ws),
        )
        case_id = case["id"]
    else:
        case_id = db.execute(
            "INSERT INTO video_cases (workspace_id, video_item_id, hook, structure_json, selling_points_json, "
            "evidence_json, cta, credibility, notes, is_test, created_at, updated_at, title, product_id) "
            "VALUES (?, ?, ?, ?, '[]', ?, NULL, ?, ?, 0, ?, ?, ?, ?)",
            (ws, int(item_id), item.get("title"), json.dumps(structure, ensure_ascii=False),
             json.dumps({"shots": len(shots), "decision_id": decision_id}, ensure_ascii=False),
             credibility, notes, _now_iso(), _now_iso(), item.get("title"), item.get("product_id")),
        )
    events.emit("ops.review_decide", "video_case", case_id,
                {"video_item_id": int(item_id), "decision": decision, "shots": len(shots)}, actor="api", workspace_id=ws)
    return ok({"case_id": case_id, "decision": decision, "credibility": credibility, "second_review": second},
              {"workspace_id": ws})


# ---------------------------------------------------------------- 自动发布开关

@bp.get("/autopilot")
def autopilot_get():
    ws = _ws()
    return ok(_autopilot(ws), {"workspace_id": ws})


@bp.post("/autopilot_save")
def autopilot_save():
    ws = _ws()
    body = _body()
    enabled = 1 if body.get("enabled") else 0
    per_day = max(1, min(3, int(body.get("per_day") or 3)))
    slots = body.get("slots") or ["06:30", "11:30", "16:30"]
    if not isinstance(slots, list) or not slots:
        raise BadRequest("slots 必须是数组", '例如 ["06:30","11:30","16:30"]', code="E_OPS_PARAM")
    slots = [str(s).strip() for s in slots][:3]
    image_min = max(2, min(5, int(body.get("image_min") or 2)))
    image_max = max(image_min, min(5, int(body.get("image_max") or 5)))
    if enabled:
        accounts = _count("SELECT COUNT(*) FROM accounts WHERE workspace_id = ? AND platform = 'tiktok' AND status = 'active'", (ws,))
        if not accounts:
            raise BadRequest("没有可用的 TikTok 账号，不能开启自动发布", "先在系统页绑定账号；本机不代连平台", code="E_OPS_AUTOPILOT")
    now = _now_iso()
    row = db.query_one("SELECT id FROM ops_autopilot WHERE workspace_id = ? AND platform = 'tiktok'", (ws,))
    if row:
        db.execute(
            "UPDATE ops_autopilot SET enabled = ?, per_day = ?, slots_json = ?, image_min = ?, image_max = ?, "
            "music_policy = ?, note = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
            (enabled, per_day, json.dumps(slots, ensure_ascii=False), image_min, image_max,
             body.get("music_policy") or "whitelist", body.get("note"), now, row["id"], ws),
        )
        pid = row["id"]
    else:
        pid = db.execute(
            "INSERT INTO ops_autopilot (workspace_id, enabled, platform, per_day, slots_json, image_min, image_max, "
            "music_policy, note, updated_at) VALUES (?, ?, 'tiktok', ?, ?, ?, ?, ?, ?, ?)",
            (ws, enabled, per_day, json.dumps(slots, ensure_ascii=False), image_min, image_max,
             body.get("music_policy") or "whitelist", body.get("note"), now),
        )
    events.emit("ops.autopilot", "ops_autopilot", pid, {"enabled": bool(enabled), "per_day": per_day},
                actor="api", workspace_id=ws)
    return ok(_autopilot(ws), {"workspace_id": ws})
