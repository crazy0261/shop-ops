"""W9 发布台：账号矩阵、周历排期、冲突检测、双轨发布、限速配额、证据回读。

硬口径（与 2E 一致）：
- 只对 is_test=1 的测试账号/测试店发布；真实账号一律拒绝
- 永远停在人确认前：publish 必须显式传 confirm=true，浏览器轨只产出交接单
- 未过审只能 SELF_ONLY，账号须私密；过审状态来自 listing.precheck_json 或预检闸门
- 每次尝试写 events；发布成功必须回读平台侧证据（沙箱下标记 simulated=true）
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from config import settings
from core import db, events, guard
from core.errors import AppError, BadRequest, NotFound
from core.workspace import current_workspace

# ---------------------------------------------------------------- 常量

RATE_LIMIT_PER_MIN = 6          # 每 token 6 次/分钟（按账号 token 计）
PLATFORM_ACCOUNT_DAILY_LIMIT = 15  # 平台公示约 15 条/账号
PLATFORM_CLIENT_DAILY_LIMIT = 15   # 全 Client 共享，按剩余额度算
CONFLICT_WINDOW_MINUTES = 15       # 同账号同时段冲突窗口
MAX_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = (60, 300, 900)

EVIDENCE_SUBDIR = "W9_publish"
LOCAL_DAILY_LIMIT = min(PLATFORM_ACCOUNT_DAILY_LIMIT, settings.GUARD_PUBLISH_DAILY_LIMIT)

JOB_STATUSES = (
    "draft", "precheck", "ready", "awaiting_confirm",
    "submitted", "live", "failed", "blocked",
)
FINAL_STATUSES = ("submitted", "live")

# 平台 403 错误码字典（2E 第 5 条）
PLATFORM_ERRORS: dict[str, dict[str, Any]] = {
    "spam_risk_too_many_posts": {
        "title": "账号被判定发帖过频",
        "meaning": "平台风控认为该 token 短时间发帖过多，继续发会升级处罚",
        "action": "该账号当日停发，冷却至少 24 小时；之后降到每天 1–3 条，并换不同开场与素材",
        "retryable": False,
    },
    "reached_active_user_cap": {
        "title": "该 Client 当日活跃用户额度用尽",
        "meaning": "全 Client 共享的发布额度已用完，不是单个账号的问题",
        "action": "把剩余排期推到次日 00:00 后；或换一个独立 Client/应用凭证；不要反复重试刷额度",
        "retryable": False,
    },
    "unaudited_client_can_only_post_to_private_accounts": {
        "title": "未过审 Client 只能发私密账号",
        "meaning": "应用未完成平台审核，只能 SELF_ONLY（私密可见），不能公开分发",
        "action": "把发布对象改成私密账号并设 privacy=SELF_ONLY；想公开分发先生成内容预检证据并走平台审核",
        "retryable": False,
    },
}

INTERNAL_ERRORS: dict[str, dict[str, Any]] = {
    "E_PUB_NEEDS_CONFIRM": {
        "title": "缺少人确认",
        "meaning": "发布必须由人在页面上点确认，接口不替人做最终决定",
        "action": "在发布台点「确认发布」后再调用；不要用脚本自动点最终发布",
        "retryable": False,
    },
    "E_PUB_REAL_ACCOUNT": {
        "title": "真实账号被禁止",
        "meaning": "本项目只允许 is_test=1 的测试账号/沙箱",
        "action": "换测试账号；真实店、真实凭证不许进这个工作台",
        "retryable": False,
    },
    "E_PUB_RATE": {
        "title": "触发本地每分钟限速",
        "meaning": f"同一账号 token 超过 {RATE_LIMIT_PER_MIN} 次/分钟",
        "action": "等 60 秒再发；或换不同 token 的账号；不要并发狂刷",
        "retryable": True,
    },
    "E_PUB_QUOTA": {
        "title": "当日配额用尽",
        "meaning": "账号每日上限或 Client 共享额度已满",
        "action": "换账号 / 把 scheduled_at 推到次日 00:00 后 / 降频；不要改本地时间绕过",
        "retryable": False,
    },
    "E_PUB_CONFLICT": {
        "title": "同账号同时段冲突",
        "meaning": "同一账号在 15 分钟窗口内已排了另一条",
        "action": "错开至少 15 分钟；或换账号；一个账号一天可排多条但不要挤在同一时段",
        "retryable": False,
    },
    "E_PUB_DUPLICATE": {
        "title": "同账号重复素材",
        "meaning": "同一账号 24 小时内已排/发过完全相同的素材",
        "action": "换素材或重剪；同素材重复投会被平台去重降流",
        "retryable": False,
    },
    "E_PUB_VARIANT": {
        "title": "变异度不足",
        "meaning": "同账号最近 3 条里，本条与已发内容的开场/结构/视觉少于两处不同",
        "action": "至少改两处：重写前 3 秒钩子、换镜头结构、换封面/素材，再预检",
        "retryable": False,
    },
    "E_PUB_UNREVIEWED": {
        "title": "未过审却要公开发布",
        "meaning": "合规预检未通过，公开发布会被平台拦或降权",
        "action": "修完 violations 或改成 SELF_ONLY + 私密账号",
        "retryable": False,
    },
    "E_PUB_NETWORK": {
        "title": "网络/超时（可重试）",
        "meaning": "请求没有拿到平台明确回执，可能未发出也可能已发出",
        "action": "先查 platform_ref 是否有值；没有才按退避重试 1/5/15 分钟；有值绝不重发",
        "retryable": True,
    },
    "E_PUB_UPSTREAM_5XX": {
        "title": "平台 5xx（可重试）",
        "meaning": "平台侧临时故障，未形成明确发布结果",
        "action": "按 1/5/15 分钟退避重试；最多 3 次；仍失败转人工",
        "retryable": True,
    },
    "E_PUB_FORBIDDEN": {
        "title": "平台 403 拒绝",
        "meaning": "平台明确拒绝本次发布，通常带具体错误码",
        "action": "按 platform_code 对应的处置建议执行；业务型 403 不自动重试",
        "retryable": False,
    },
    "E_PUB_BROWSER_HANDOFF": {
        "title": "浏览器轨停在最后一步",
        "meaning": "浏览器轨不会自动点最终发布，只生成交接单等人操作",
        "action": "人工在可见浏览器完成最后一步，再把帖子 ID/截图登记回来",
        "retryable": False,
    },
}


# ---------------------------------------------------------------- 表结构（模块前缀）

DDL = (
    """
    CREATE TABLE IF NOT EXISTS m6_job_meta (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        job_id      INTEGER NOT NULL,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL,
        content_hash TEXT,
        variant_similarity TEXT,
        variant_detail_json TEXT,
        precheck_json TEXT,
        next_retry_at TEXT,
        last_error  TEXT,
        handoff_path TEXT,
        is_test     INTEGER NOT NULL DEFAULT 1,
        UNIQUE(workspace_id, job_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS m6_publish_attempts (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        workspace_id TEXT NOT NULL DEFAULT 'demo',
        account_id  INTEGER,
        job_id      INTEGER,
        kind        TEXT NOT NULL,
        detail_json TEXT,
        created_at  TEXT NOT NULL,
        is_test     INTEGER NOT NULL DEFAULT 1
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_m6_job_meta_job ON m6_job_meta(workspace_id, job_id)",
    "CREATE INDEX IF NOT EXISTS idx_m6_attempts_account ON m6_publish_attempts(workspace_id, account_id, created_at)",
)


def ensure_schema() -> None:
    conn = db.connect()
    for ddl in DDL:
        conn.execute(ddl)
    conn.commit()


# ---------------------------------------------------------------- 时间与格式

def _now() -> datetime:
    """当前本地时间；测试可 monkeypatch 这个函数来模拟退避窗口。"""
    return datetime.now().astimezone()


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise BadRequest(
            f"scheduled_at 不是合法 ISO8601：{value}",
            "形如 2026-11-23T09:00:00+08:00；前端用 datetime-local 时后端补时区",
            code="E_PUB_BAD_TIME",
        ) from exc
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return dt


def _day_str(dt: datetime) -> str:
    return dt.astimezone().date().isoformat()


# ---------------------------------------------------------------- 查询辅助

def _job_meta(job_id: int, ws: str) -> dict:
    row = db.query_one(
        "SELECT * FROM m6_job_meta WHERE workspace_id = ? AND job_id = ?", (ws, int(job_id))
    )
    if not row:
        return {}
    for key in ("variant_detail_json", "precheck_json"):
        if row.get(key):
            try:
                row[key.replace("_json", "")] = json.loads(row[key])
            except (TypeError, ValueError):
                row[key.replace("_json", "")] = {}
    return row


def _upsert_meta(ws: str, job_id: int, **fields) -> None:
    existing = db.query_one(
        "SELECT id FROM m6_job_meta WHERE workspace_id = ? AND job_id = ?", (ws, int(job_id))
    )
    now = _iso(_now())
    if not existing:
        db.execute(
            "INSERT INTO m6_job_meta (workspace_id, job_id, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (ws, int(job_id), now, now),
        )
    if fields:
        allowed = {
            "content_hash", "variant_similarity", "variant_detail_json", "precheck_json",
            "next_retry_at", "last_error", "handoff_path",
        }
        assignments = []
        params: list[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False, default=str)
            assignments.append(f"{key} = ?")
            params.append(value)
        if assignments:
            params.extend([now, ws, int(job_id)])
            db.execute(
                f"UPDATE m6_job_meta SET {', '.join(assignments)}, updated_at = ? "
                "WHERE workspace_id = ? AND job_id = ?",
                params,
            )


def _get_job(ws: str, job_id: int) -> dict:
    row = db.query_one(
        "SELECT * FROM publish_jobs WHERE workspace_id = ? AND id = ?", (ws, int(job_id))
    )
    if not row:
        raise NotFound(
            f"发布单不存在：{job_id}",
            "刷新发布台列表确认 id；跨工作区的发布单不能操作",
            code="E_PUB_JOB_NOT_FOUND",
        )
    row["meta"] = _job_meta(job_id, ws)
    return row


def _account(ws: str, account_id: int) -> dict:
    row = db.query_one(
        "SELECT * FROM accounts WHERE workspace_id = ? AND id = ?", (ws, int(account_id))
    )
    if not row:
        raise NotFound(
            f"账号不存在：{account_id}",
            "先在账号矩阵建测试账号（is_test=1），再排期",
            code="E_PUB_ACCOUNT_NOT_FOUND",
        )
    if int(row.get("is_test") or 0) != 1:
        raise AppError(
            f"账号 {row.get('handle') or account_id} 不是测试账号",
            "本项目只允许 is_test=1 的测试账号/沙箱；真实账号不许在此发布",
            code="E_PUB_REAL_ACCOUNT",
            http_status=403,
        )
    return row


def _content_item(ws: str, ref_id: Any) -> dict:
    row = db.query_one(
        "SELECT * FROM content_items WHERE workspace_id = ? AND id = ?", (ws, int(ref_id))
    )
    if not row:
        raise NotFound(
            f"内容不存在：{ref_id}",
            "内容来自 G3 content_items；先让内容页产出 status=ready 且 ai_disclosed=1 的视频/图文",
            code="E_PUB_CONTENT_NOT_FOUND",
        )
    return row


def _listing(ws: str, ref_id: Any) -> dict:
    row = db.query_one(
        "SELECT * FROM listings WHERE workspace_id = ? AND id = ?", (ws, int(ref_id))
    )
    if not row:
        raise NotFound(
            f"Listing 不存在：{ref_id}",
            "Listing 来自 G2 listings；先让上架包产出 status=ready 且预检通过的 listing",
            code="E_PUB_LISTING_NOT_FOUND",
        )
    return row


def _json_load(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


def _precheck_passed(listing: dict | None) -> bool:
    if not listing:
        return False
    data = _json_load(listing.get("precheck_json"), {})
    status = str(data.get("status") or data.get("result") or "").lower()
    return status in {"pass", "passed", "ok", "ready"}


def _status_label(status: str) -> str:
    return {
        "draft": "草稿", "precheck": "预检中", "ready": "待确认", "awaiting_confirm": "等人点最后一步",
        "submitted": "已提交", "live": "已发布", "failed": "失败", "blocked": "被拦",
    }.get(status, status)


# ---------------------------------------------------------------- 内容指纹与变异度

def _fingerprint(ws: str, job: dict) -> dict[str, str]:
    content_type = job.get("content_type")
    if content_type == "product":
        listing = _listing(ws, job.get("ref_id"))
        bullets = _json_load(listing.get("bullets_json"), [])
        desc = listing.get("desc") or ""
        title = (listing.get("title") or "").strip().lower()
        return {
            "hook": re.sub(r"\s+", " ", title)[:60],
            "structure": f"{len(bullets)}|{listing.get('category_path') or ''}|{listing.get('lang')}",
            "visual": hashlib.sha1(desc.encode("utf-8")).hexdigest()[:12],
        }
    item = _content_item(ws, job.get("ref_id"))
    script = _json_load(item.get("script_json"), {})
    storyboard = _json_load(item.get("storyboard_json"), {})
    assets = _json_load(item.get("asset_ids_json"), [])
    hook = str(script.get("hook") or item.get("title") or "").strip().lower()
    structure = str(script.get("structure") or storyboard.get("structure") or "").strip().lower()
    visual = str(script.get("visual") or (assets[0] if assets else "")).strip().lower()
    return {
        "hook": re.sub(r"\s+", " ", hook)[:80],
        "structure": re.sub(r"\s+", " ", structure)[:120],
        "visual": visual[:80],
    }


def _content_hash(fp: dict[str, str]) -> str:
    raw = "|".join(f"{k}:{fp.get(k, '')}" for k in ("hook", "structure", "visual"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _dimension_similarity(current: dict[str, str], other: dict[str, str]) -> tuple[float, dict[str, bool]]:
    """把「开场/结构/视觉至少两处不同」翻成 guard 能吃的相似度。

    同 0 项 -> 0；同 1 项 -> 0.35；同 2 项 -> 0.96（会被 guard 拦）；同 3 项 -> 1.0。
    """
    same = {key: bool(current.get(key) and current.get(key) == other.get(key)) for key in ("hook", "structure", "visual")}
    count = sum(1 for value in same.values() if value)
    similarity = {0: 0.0, 1: 0.35, 2: 0.96, 3: 1.0}[count]
    return similarity, same


def _recent_published(ws: str, account_id: int, exclude_job_id: int) -> list[dict]:
    rows = db.query(
        "SELECT * FROM publish_jobs WHERE workspace_id = ? AND account_id = ? AND id <> ? "
        "AND status IN ('submitted','live') ORDER BY scheduled_at DESC, id DESC LIMIT 3",
        (ws, int(account_id), int(exclude_job_id)),
    )
    return rows


def _variant_check(ws: str, job: dict) -> dict:
    current = _fingerprint(ws, job)
    recent = _recent_published(ws, job["account_id"], job["id"])
    comparisons = []
    for other in recent:
        try:
            other_fp = _fingerprint(ws, other)
        except AppError:
            continue
        similarity, same = _dimension_similarity(current, other_fp)
        comparisons.append({
            "job_id": other["id"],
            "similarity": round(similarity, 4),
            "same_dimensions": [k for k, v in same.items() if v],
            "different_dimensions": [k for k, v in same.items() if not v],
        })
    max_similarity = max((c["similarity"] for c in comparisons), default=0.0)
    return {
        "fingerprint": current,
        "content_hash": _content_hash(current),
        "similarity": max_similarity,
        "comparisons": comparisons,
        "recent_count": len(comparisons),
    }


# ---------------------------------------------------------------- 配额与限速

def _jobs_on_day(ws: str, day: str) -> list[dict]:
    return db.query(
        "SELECT id, account_id, status FROM publish_jobs WHERE workspace_id = ? "
        "AND substr(scheduled_at, 1, 10) = ? AND status IN ('submitted','live')",
        (ws, day),
    )


def _used_on_day(ws: str, day: str, account_id: int | None = None) -> int:
    rows = _jobs_on_day(ws, day)
    if account_id is not None:
        return sum(1 for row in rows if int(row["account_id"] or 0) == int(account_id))
    return len(rows)


def _rate_used(ws: str, account_id: int) -> int:
    window_start = _iso(_now() - timedelta(seconds=60))
    rows = db.query(
        "SELECT COUNT(*) AS n FROM m6_publish_attempts WHERE workspace_id = ? AND account_id = ? "
        "AND kind = 'request' AND created_at >= ?",
        (ws, int(account_id), window_start),
    )
    return int(rows[0]["n"]) if rows else 0


def _log_attempt(ws: str, account_id: int | None, job_id: int | None, kind: str, detail: dict | None = None) -> None:
    db.execute(
        "INSERT INTO m6_publish_attempts (workspace_id, account_id, job_id, kind, detail_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (ws, account_id, job_id, kind, json.dumps(detail or {}, ensure_ascii=False, default=str), _iso(_now())),
    )


def quota_snapshot(ws: str | None = None, day: str | None = None) -> dict:
    ws = ws or current_workspace()
    day = day or _day_str(_now())
    accounts = db.query(
        "SELECT id, handle, env_profile, status, is_test FROM accounts WHERE workspace_id = ? ORDER BY id", (ws,)
    )
    account_rows = []
    for acc in accounts:
        used = _used_on_day(ws, day, acc["id"])
        rate_used = _rate_used(ws, acc["id"])
        account_rows.append({
            "account_id": acc["id"],
            "handle": acc["handle"],
            "env_profile": acc["env_profile"],
            "is_test": bool(acc["is_test"]),
            "used": used,
            "limit": LOCAL_DAILY_LIMIT,
            "remaining": max(0, LOCAL_DAILY_LIMIT - used),
            "rate_used_1m": rate_used,
            "rate_limit": RATE_LIMIT_PER_MIN,
            "rate_remaining": max(0, RATE_LIMIT_PER_MIN - rate_used),
        })
    client_used = _used_on_day(ws, day)
    return {
        "date": day,
        "accounts": account_rows,
        "client": {
            "used": client_used,
            "limit": PLATFORM_CLIENT_DAILY_LIMIT,
            "remaining": max(0, PLATFORM_CLIENT_DAILY_LIMIT - client_used),
            "shared": True,
        },
        "limits": {
            "platform_account_daily": PLATFORM_ACCOUNT_DAILY_LIMIT,
            "local_guard_daily": settings.GUARD_PUBLISH_DAILY_LIMIT,
            "effective_account_daily": LOCAL_DAILY_LIMIT,
            "platform_client_daily": PLATFORM_CLIENT_DAILY_LIMIT,
            "rate_per_minute": RATE_LIMIT_PER_MIN,
        },
        "note": "平台公示约 15 条/账号且全 Client 共享；本地上限取 min(15, 本地闸门配置)，只会更保守",
    }


# ---------------------------------------------------------------- 预检

def _integrity_violations(ws: str, job: dict) -> list[dict]:
    violations: list[dict] = []
    content_type = job.get("content_type")
    if content_type == "product":
        listing = _listing(ws, job.get("ref_id"))
        if str(listing.get("status") or "").lower() not in {"ready", "submitted", "live"}:
            violations.append({
                "code": "E_PUB_LISTING_NOT_READY",
                "message": f"Listing #{listing['id']} 状态是 {listing.get('status')}，不是 ready",
                "fix": "先在上架包跑到 status=ready 并过 precheck，再排期",
            })
        if listing.get("store_id"):
            store = db.query_one(
                "SELECT * FROM stores WHERE workspace_id = ? AND id = ?", (ws, int(listing["store_id"]))
            )
            if store and int(store.get("is_test") or 0) != 1:
                violations.append({
                    "code": "E_PUB_REAL_STORE",
                    "message": f"店铺 {store.get('shop_id')} 不是测试店",
                    "fix": "只能对 is_test=1 的测试店发布；真实店请移出本工作台",
                })
        gate = guard.check("listing_text", {
            "title": listing.get("title"),
            "bullets": _json_load(listing.get("bullets_json"), []),
            "desc": listing.get("desc"),
            "lang": listing.get("lang"),
        })
        violations.extend(gate["violations"])
    else:
        item = _content_item(ws, job.get("ref_id"))
        if str(item.get("status") or "").lower() not in {"ready", "published", "live"}:
            violations.append({
                "code": "E_PUB_CONTENT_NOT_READY",
                "message": f"内容 #{item['id']} 状态是 {item.get('status')}，不是 ready",
                "fix": "先在内容生产页跑到 ready，再过 video_script 闸门",
            })
        if content_type == "video" and int(item.get("ai_disclosed") or 0) != 1:
            violations.append({
                "code": "E_PUB_AI_UNDISCLOSED",
                "message": "视频没有 AI 披露标记",
                "fix": "在脚本里补 AI 披露方案并把 ai_disclosed 置 1；平台要求 AI 生成内容明示",
            })
        script = _json_load(item.get("script_json"), {})
        gate = guard.check("video_script", script)
        violations.extend(gate["violations"])
    return violations


def precheck_job(ws: str, job_id: int, actor: str = "api") -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    job = _get_job(ws, job_id)
    if job["status"] in FINAL_STATUSES:
        return {"pass": True, "already_final": True, "job": _public_job(job)}
    _account(ws, job["account_id"])
    dt = _parse_dt(job.get("scheduled_at"))
    day = _day_str(dt) if dt else _day_str(_now())
    variant = _variant_check(ws, job)
    precheck_passed = _precheck_passed(_listing(ws, job["ref_id"])) if job["content_type"] == "product" else True
    if job["content_type"] != "product":
        item = _content_item(ws, job["ref_id"])
        precheck_passed = str(item.get("status") or "").lower() in {"ready", "published", "live"}
    privacy = "PUBLIC" if precheck_passed else "SELF_ONLY"
    used = _used_on_day(ws, day, job["account_id"])
    payload = {
        "account_id": job["account_id"],
        "privacy_level": privacy,
        "precheck_passed": precheck_passed,
        "precheck": {"status": "pass" if precheck_passed else "pending"},
        "daily_limit": LOCAL_DAILY_LIMIT,
        "last_24h_publish_count": used,
        "variant_similarity": variant["similarity"],
        "content_hash": variant["content_hash"],
        "recent_content_hashes": [
            _content_hash(_fingerprint(ws, other)) for other in _recent_published(ws, job["account_id"], job["id"])
        ],
    }
    guard_result = guard.check("publish_payload", payload)
    violations = _integrity_violations(ws, job) + guard_result["violations"]

    result = {
        "pass": not violations,
        "violations": violations,
        "privacy_level": privacy,
        "precheck_passed": precheck_passed,
        "variant": {
            "similarity": variant["similarity"],
            "recent_count": variant["recent_count"],
            "comparisons": variant["comparisons"],
            "fingerprint": variant["fingerprint"],
        },
        "quota": {
            "date": day,
            "account_used": used,
            "account_limit": LOCAL_DAILY_LIMIT,
            "account_remaining": max(0, LOCAL_DAILY_LIMIT - used),
            "client_used": _used_on_day(ws, day),
            "client_limit": PLATFORM_CLIENT_DAILY_LIMIT,
        },
    }
    new_status = "ready" if not violations else "blocked"
    db.execute(
        "UPDATE publish_jobs SET status = ?, error_code = ? WHERE workspace_id = ? AND id = ?",
        (new_status, violations[0]["code"] if violations else None, ws, int(job_id)),
    )
    _upsert_meta(
        ws, job_id,
        content_hash=variant["content_hash"],
        variant_similarity=str(variant["similarity"]),
        variant_detail_json={"comparisons": variant["comparisons"], "fingerprint": variant["fingerprint"]},
        precheck_json={"pass": not violations, "violations": violations, "privacy_level": privacy,
                       "checked_at": _iso(_now()), "quota": result["quota"]},
        last_error=violations[0]["code"] if violations else None,
    )
    events.emit(
        "publish.precheck",
        "publish_job", job_id,
        {"pass": not violations, "violation_codes": [v["code"] for v in violations],
         "variant_similarity": variant["similarity"], "privacy_level": privacy},
        actor=actor, workspace_id=ws,
    )
    result["job"] = _public_job(_get_job(ws, job_id))
    return result


# ---------------------------------------------------------------- 创建排期

def _conflict_violation(ws: str, account_id: int, scheduled_at: datetime, exclude_job_id: int | None = None) -> dict | None:
    rows = db.query(
        "SELECT id, scheduled_at FROM publish_jobs WHERE workspace_id = ? AND account_id = ? "
        "AND status NOT IN ('failed','blocked')",
        (ws, int(account_id)),
    )
    for row in rows:
        if exclude_job_id and int(row["id"]) == int(exclude_job_id):
            continue
        dt = _parse_dt(row.get("scheduled_at"))
        if not dt:
            continue
        if abs((dt - scheduled_at).total_seconds()) <= CONFLICT_WINDOW_MINUTES * 60:
            return {
                "code": "E_PUB_CONFLICT",
                "message": f"账号在该时段已排了发布单 #{row['id']}（{row.get('scheduled_at')}）",
                "fix": f"错开至少 {CONFLICT_WINDOW_MINUTES} 分钟，或换一个账号；发布单 #{row['id']} 不会被覆盖",
            }
    return None


def _duplicate_violation(ws: str, account_id: int, content_type: str, ref_id: Any, scheduled_at: datetime, exclude_job_id: int | None = None) -> dict | None:
    window_start = _iso(scheduled_at - timedelta(hours=24))
    window_end = _iso(scheduled_at + timedelta(hours=24))
    rows = db.query(
        "SELECT id, scheduled_at, status FROM publish_jobs WHERE workspace_id = ? AND account_id = ? "
        "AND content_type = ? AND ref_id = ? AND scheduled_at BETWEEN ? AND ?",
        (ws, int(account_id), content_type, str(ref_id), window_start, window_end),
    )
    for row in rows:
        if exclude_job_id and int(row["id"]) == int(exclude_job_id):
            continue
        return {
            "code": "E_PUB_DUPLICATE",
            "message": f"同账号 24 小时内已排/发过同一素材（发布单 #{row['id']}）",
            "fix": "换素材或重剪；完全相同的文件重复投会被平台去重降流",
        }
    return None


def create_job(ws: str | None, payload: dict, actor: str = "api", allow_past: bool = False) -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    content_type = str(payload.get("content_type") or "").strip()
    if content_type not in {"product", "video", "image"}:
        raise BadRequest(
            f"content_type 只能是 product/video/image，收到 {content_type!r}",
            "商品发 listing；视频/图文发 content_items",
            code="E_PUB_BAD_CONTENT_TYPE",
        )
    account_id = payload.get("account_id")
    if not account_id:
        raise BadRequest("缺少 account_id", "先在账号矩阵选一个 is_test=1 的测试账号", code="E_PUB_NO_ACCOUNT")
    account = _account(ws, int(account_id))
    if content_type == "product":
        if not payload.get("ref_id"):
            raise BadRequest("商品发布必须给 ref_id（listing id）", "从 listings 里选一条 status=ready 的 listing",
                             code="E_PUB_NO_REF")
        _listing(ws, payload["ref_id"])
    else:
        if not payload.get("ref_id"):
            raise BadRequest("内容发布必须给 ref_id（content_items id）", "从内容页选一条 status=ready 的内容",
                             code="E_PUB_NO_REF")
        _content_item(ws, payload["ref_id"])

    scheduled_at = _parse_dt(payload.get("scheduled_at"))
    if not scheduled_at:
        raise BadRequest("缺少 scheduled_at", "用 ISO8601，如 2026-11-23T09:00:00+08:00", code="E_PUB_NO_TIME")
    if not allow_past and scheduled_at < _now() - timedelta(minutes=1):
        raise BadRequest(
            f"scheduled_at 在过去：{_iso(scheduled_at)}",
            "改到未来时间；沙箱回填历史数据由 simulate_7day 内部处理",
            code="E_PUB_PAST",
        )

    conflict = _conflict_violation(ws, account["id"], scheduled_at)
    if conflict:
        raise AppError(conflict["message"], conflict["fix"], code=conflict["code"], http_status=409)
    duplicate = _duplicate_violation(ws, account["id"], content_type, payload["ref_id"], scheduled_at)
    if duplicate:
        raise AppError(duplicate["message"], duplicate["fix"], code=duplicate["code"], http_status=409)

    channel = str(payload.get("channel") or "api")
    if channel not in {"api", "browser"}:
        raise BadRequest("channel 只能是 api 或 browser", "API 轨走沙箱；浏览器轨只生成交接单", code="E_PUB_BAD_CHANNEL")
    job_id = db.execute(
        "INSERT INTO publish_jobs (workspace_id, content_type, ref_id, account_id, channel, scheduled_at, "
        "status, platform_ref, evidence_path, error_code, attempts) VALUES (?, ?, ?, ?, ?, ?, 'draft', NULL, NULL, NULL, 0)",
        (ws, content_type, str(payload["ref_id"]), int(account["id"]), channel, _iso(scheduled_at)),
    )
    _upsert_meta(ws, job_id, is_test=1)
    events.emit(
        "publish.job.created",
        "publish_job", job_id,
        {"content_type": content_type, "ref_id": str(payload["ref_id"]),
         "account_id": account["id"], "channel": channel, "scheduled_at": _iso(scheduled_at)},
        actor=actor, workspace_id=ws,
    )
    return _public_job(_get_job(ws, job_id))


# ---------------------------------------------------------------- 发布执行

def _evidence_dir() -> Path:
    settings.ensure_dirs()
    path = settings.EVIDENCE_DIR / EVIDENCE_SUBDIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_evidence(job: dict, payload: dict) -> str:
    directory = _evidence_dir()
    stamp = _now().strftime("%Y%m%d_%H%M%S")
    name = f"job_{int(job['id']):04d}_{stamp}.json"
    path = directory / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return str(path)


def _platform_ref(job: dict) -> str:
    return f"SBX-{_now().strftime('%Y%m%d')}-{int(job['id']):04d}"


def _privacy_from_meta(job: dict) -> str:
    data = (job.get("meta") or {}).get("precheck") or {}
    return str(data.get("privacy_level") or "SELF_ONLY")


def _simulated_receipt(job: dict, privacy: str) -> dict:
    return {
        "http_status": 200,
        "post_id": _platform_ref(job),
        "status": "PUBLISHED",
        "privacy_level": privacy,
        "readback": {
            "checked_at": _iso(_now()),
            "checks": [
                {"name": "post_id exists", "pass": True},
                {"name": "account matches", "pass": True},
                {"name": "privacy matches", "pass": True},
            ],
            "status": "live",
        },
    }


def _fail_job(ws: str, job: dict, code: str, message: str, hint: str, extra: dict | None = None,
              platform_code: str | None = None, actor: str = "api") -> None:
    db.execute(
        "UPDATE publish_jobs SET status = 'failed', error_code = ?, attempts = attempts + 1 "
        "WHERE workspace_id = ? AND id = ?",
        (code, ws, int(job["id"])),
    )
    attempt_no = int(job.get("attempts") or 0) + 1
    next_at = None
    if attempt_no < MAX_ATTEMPTS and code in {"E_PUB_NETWORK", "E_PUB_UPSTREAM_5XX"}:
        seconds = RETRY_BACKOFF_SECONDS[min(attempt_no - 1, len(RETRY_BACKOFF_SECONDS) - 1)]
        next_at = _iso(_now() + timedelta(seconds=seconds))
    _upsert_meta(ws, job["id"], next_retry_at=next_at, last_error=code)
    _log_attempt(ws, job.get("account_id"), job["id"], "error",
                 {"code": code, "platform_code": platform_code, "next_retry_at": next_at})
    evidence = _write_evidence(job, {
        "kind": "publish_failure",
        "mode": "sandbox",
        "simulated": True,
        "warning": "沙箱模拟失败回执，不代表真实平台结果",
        "job_id": job["id"], "error_code": code, "platform_code": platform_code,
        "message": message, "hint": hint, "extra": extra or {}, "at": _iso(_now()),
    })
    db.execute(
        "UPDATE publish_jobs SET evidence_path = ? WHERE workspace_id = ? AND id = ?",
        (evidence, ws, int(job["id"])),
    )
    events.emit(
        "publish.failed",
        "publish_job", job["id"],
        {"code": code, "platform_code": platform_code, "attempt": attempt_no,
         "next_retry_at": next_at, "evidence_path": evidence},
        actor=actor, workspace_id=ws,
    )


def publish_job(ws: str | None, job_id: int, confirm: bool = False, simulate_error: str | None = None,
                platform_code: str | None = None, actor: str = "api") -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    job = _get_job(ws, job_id)
    if not confirm:
        raise AppError(
            "发布必须由人确认，接口不替你点最后一步",
            "在发布台点「确认发布」（confirm=true）；浏览器轨只生成交接单，等人自己在浏览器点",
            code="E_PUB_NEEDS_CONFIRM",
            http_status=409,
        )
    if job["status"] in FINAL_STATUSES:
        raise AppError(
            f"发布单 #{job_id} 已经是 {job['status']}，不重复发",
            f"平台回执：{job.get('platform_ref') or '（无）'}；重复发会造成同质化/重复扣配额",
            code="E_PUB_ALREADY_PUBLISHED",
            http_status=409,
        )
    if job.get("platform_ref"):
        raise AppError(
            f"发布单 #{job_id} 已有平台回执，绝不能重发",
            "先核对 platform_ref 与证据；确属误发请到平台后台处理，不要在这里再发一次",
            code="E_PUB_ALREADY_PUBLISHED",
            http_status=409,
        )
    account = _account(ws, job["account_id"])
    scheduled = _parse_dt(job.get("scheduled_at"))
    day = _day_str(scheduled) if scheduled else _day_str(_now())

    # 限速：每 token 6 次/分钟
    if _rate_used(ws, account["id"]) >= RATE_LIMIT_PER_MIN:
        events.emit("publish.rate_blocked", "publish_job", job_id,
                    {"account_id": account["id"], "window_s": 60, "limit": RATE_LIMIT_PER_MIN},
                    actor=actor, workspace_id=ws)
        raise AppError(
            f"账号 {account['handle']} 最近 60 秒已发 {RATE_LIMIT_PER_MIN} 次，触发限速",
            "等 60 秒再发；或换另一个 token 的账号；不要并发刷，平台会判 spam_risk",
            code="E_PUB_RATE", http_status=429,
        )

    # 当日配额：账号 + 全 Client 共享
    account_used = _used_on_day(ws, day, account["id"])
    client_used = _used_on_day(ws, day)
    if account_used >= LOCAL_DAILY_LIMIT or client_used >= PLATFORM_CLIENT_DAILY_LIMIT:
        reason = (f"账号今日已发 {account_used}/{LOCAL_DAILY_LIMIT} 条" if account_used >= LOCAL_DAILY_LIMIT
                  else f"全 Client 今日已发 {client_used}/{PLATFORM_CLIENT_DAILY_LIMIT} 条（共享额度）")
        events.emit("publish.quota_blocked", "publish_job", job_id,
                    {"account_used": account_used, "account_limit": LOCAL_DAILY_LIMIT,
                     "client_used": client_used, "client_limit": PLATFORM_CLIENT_DAILY_LIMIT,
                     "day": day},
                    actor=actor, workspace_id=ws)
        raise AppError(
            f"{reason}，已达上限，本次不发",
            f"换账号 / 把 scheduled_at 推到 {day} 次日 00:00 后 / 降频到每天 1–3 条；"
            "平台公示约 15 条/账号且全 Client 共享，本地上限更保守，不要改本地时间绕过",
            code="E_PUB_QUOTA", http_status=409,
        )

    # 每次真正的发布尝试都先预检（不许绕过闸门）
    pre = precheck_job(ws, job_id, actor=actor)
    if not pre["pass"]:
        raise AppError(
            "合规预检没过，已阻断发布",
            "按 violations 的 fix 逐条改；未过审只能 SELF_ONLY，不能公开分发",
            code=(pre["violations"][0]["code"] if pre["violations"] else "E_PUB_UNREVIEWED"),
            http_status=409,
            extra={"violations": pre["violations"]},
        )
    job = _get_job(ws, job_id)
    privacy = pre["privacy_level"]

    # 浏览器轨：停在最后一步，只给交接单
    if job["channel"] == "browser":
        handoff = _write_evidence(job, {
            "kind": "browser_handoff",
            "mode": "visible_browser",
            "auto_click": False,
            "warning": "不会自动点最终发布；请人工在可见浏览器完成并登记帖子 ID/截图",
            "job_id": job["id"], "account": account["handle"], "env_profile": account.get("env_profile"),
            "privacy_level": privacy, "scheduled_at": job.get("scheduled_at"),
            "steps": [
                "1. 打开该账号专属 env_profile 的可见浏览器（矩阵内账号不交叉互动）",
                "2. 核对内容、账号、隐私级别（未过审只能 SELF_ONLY）",
                f"3. 人工点最终发布：{job['content_type']} / 内容 #{job['ref_id']}",
                "4. 回填帖子 ID 与截图路径，状态才会变成 live",
            ],
            "at": _iso(_now()),
        })
        db.execute(
            "UPDATE publish_jobs SET status = 'awaiting_confirm', evidence_path = ? WHERE workspace_id = ? AND id = ?",
            (handoff, ws, int(job_id)),
        )
        _upsert_meta(ws, job_id, handoff_path=handoff)
        _log_attempt(ws, account["id"], job_id, "handoff", {"privacy_level": privacy})
        events.emit("publish.handoff", "publish_job", job_id,
                    {"account_id": account["id"], "handoff_path": handoff, "privacy_level": privacy},
                    actor=actor, workspace_id=ws)
        return {
            "status": "awaiting_confirm", "handoff_path": handoff,
            "message": "浏览器轨已停在最后一步，等人点；系统没有替你发布",
        }

    # API 轨：沙箱适配器；真实通道未配置时明确失败，不假装成功
    _log_attempt(ws, account["id"], job_id, "request", {"channel": "api", "privacy_level": privacy})
    error_map = {
        "spam_risk_too_many_posts": ("E_PUB_FORBIDDEN", PLATFORM_ERRORS["spam_risk_too_many_posts"]),
        "reached_active_user_cap": ("E_PUB_FORBIDDEN", PLATFORM_ERRORS["reached_active_user_cap"]),
        "unaudited_client_can_only_post_to_private_accounts": (
            "E_PUB_FORBIDDEN", PLATFORM_ERRORS["unaudited_client_can_only_post_to_private_accounts"]),
        "network": ("E_PUB_NETWORK", INTERNAL_ERRORS["E_PUB_NETWORK"]),
        "server": ("E_PUB_UPSTREAM_5XX", INTERNAL_ERRORS["E_PUB_UPSTREAM_5XX"]),
    }
    if simulate_error:
        key = "spam_risk_too_many_posts" if simulate_error == "platform_403" else simulate_error
        mapping = error_map.get(key)
        if not mapping:
            raise BadRequest(f"未知的模拟错误：{simulate_error}",
                             "只用 network / server / platform_403 或三个平台错误码",
                             code="E_PUB_BAD_SIMULATION")
        code, info = mapping
        pcode = key if key in PLATFORM_ERRORS else platform_code
        _fail_job(ws, job, code, info["meaning"], info["action"], {"simulated_error": key},
                  platform_code=pcode, actor=actor)
        raise AppError(
            f"{info['title']}：{info['meaning']}",
            info["action"], code=code, http_status=403 if code == "E_PUB_FORBIDDEN" else 502,
            extra={"platform_code": pcode, "job_id": int(job_id), "retryable": info["retryable"]},
        )

    receipt = _simulated_receipt(job, privacy)
    evidence = _write_evidence(job, {
        "kind": "publish_evidence",
        "mode": "sandbox",
        "simulated": True,
        "warning": "沙箱模拟回执，不代表真实平台发布；真实发帖一律禁止",
        "job_id": job["id"], "account": account["handle"], "account_id": account["id"],
        "env_profile": account.get("env_profile"), "content_type": job["content_type"],
        "ref_id": job["ref_id"], "scheduled_at": job.get("scheduled_at"),
        "published_at": _iso(_now()), "privacy_level": privacy, "receipt": receipt,
    })
    db.execute(
        "UPDATE publish_jobs SET status = 'live', platform_ref = ?, evidence_path = ?, error_code = NULL, "
        "attempts = attempts + 1 WHERE workspace_id = ? AND id = ?",
        (receipt["post_id"], evidence, ws, int(job_id)),
    )
    _upsert_meta(ws, job_id, next_retry_at=None, last_error=None)
    _log_attempt(ws, account["id"], job_id, "success",
                 {"platform_ref": receipt["post_id"], "evidence_path": evidence})
    events.emit(
        "publish.live",
        "publish_job", job_id,
        {"platform_ref": receipt["post_id"], "evidence_path": evidence, "simulated": True,
         "privacy_level": privacy, "attempt": int(job.get("attempts") or 0) + 1},
        actor=actor, workspace_id=ws,
    )
    return {
        "status": "live",
        "platform_ref": receipt["post_id"],
        "evidence_path": evidence,
        "privacy_level": privacy,
        "simulated": True,
        "receipt": receipt,
        "job": _public_job(_get_job(ws, job_id)),
    }


def retry_job(ws: str | None, job_id: int, confirm: bool = False, actor: str = "api",
              force: bool = False) -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    job = _get_job(ws, job_id)
    if job["status"] != "failed":
        raise AppError(
            f"发布单 #{job_id} 当前是 {job['status']}，不是 failed，无需重试",
            "只有 failed 才能重试；live/submitted 绝不能重发",
            code="E_PUB_NOT_FAILED", http_status=409,
        )
    if int(job.get("attempts") or 0) >= MAX_ATTEMPTS:
        raise AppError(
            f"发布单 #{job_id} 已尝试 {job['attempts']}/{MAX_ATTEMPTS} 次，转人工",
            "查平台后台与证据；确认没有发出后再决定，不要继续脚本重试",
            code="E_PUB_RETRY_EXHAUSTED", http_status=409,
        )
    code = job.get("error_code") or ""
    if code in PLATFORM_ERRORS or code == "E_PUB_FORBIDDEN":
        raise AppError(
            f"平台业务错误 {code} 不自动重试",
            "按错误码字典处置：停发冷却 24h / 转次日 / 改 SELF_ONLY 私密；重试只会加重风控",
            code="E_PUB_NOT_RETRYABLE", http_status=409,
            extra={"platform_code": code},
        )
    meta = job.get("meta") or {}
    next_at = _parse_dt(meta.get("next_retry_at"))
    if next_at and _now() < next_at and not force:
        raise AppError(
            f"退避窗口未到：下一次可重试 {meta.get('next_retry_at')}",
            "到点再点重试；连续失败 3 次转人工。force 仅供测试，不要在生产用",
            code="E_PUB_RETRY_WAIT", http_status=429,
            extra={"next_retry_at": meta.get("next_retry_at")},
        )
    # 先清 next_retry_at，避免成功后残留
    _upsert_meta(ws, job_id, next_retry_at=None)
    events.emit("publish.retry", "publish_job", job_id,
                {"from_error": code, "attempts": job.get("attempts"), "forced": bool(force)},
                actor=actor, workspace_id=ws)
    return publish_job(ws, job_id, confirm=confirm, actor=actor)


def mark_browser_done(ws: str | None, job_id: int, platform_ref: str, screenshot_path: str | None = None,
                      actor: str = "human") -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    job = _get_job(ws, job_id)
    if job["channel"] != "browser":
        raise BadRequest("只有浏览器轨需要人工登记完成", "API 轨由发布台自动回读证据", code="E_PUB_NOT_BROWSER")
    if job["status"] != "awaiting_confirm":
        raise AppError(f"发布单 #{job_id} 当前是 {job['status']}，不在等人确认状态",
                       "只有 awaiting_confirm 才能登记完成", code="E_PUB_BAD_STATE", http_status=409)
    if not platform_ref:
        raise BadRequest("必须填平台帖子 ID", "从浏览器发布成功页复制帖子 ID", code="E_PUB_NO_PLATFORM_REF")
    evidence = _write_evidence(job, {
        "kind": "browser_manual_evidence",
        "mode": "visible_browser",
        "simulated": False,
        "human_confirmed": True,
        "platform_ref": platform_ref,
        "screenshot_path": screenshot_path or None,
        "job_id": job["id"], "at": _iso(_now()),
        "warning": "人工确认的浏览器轨证据；截图路径需自行保存到 docs/evidence 下",
    })
    db.execute(
        "UPDATE publish_jobs SET status = 'live', platform_ref = ?, evidence_path = ?, attempts = attempts + 1 "
        "WHERE workspace_id = ? AND id = ?",
        (platform_ref, evidence, ws, int(job_id)),
    )
    _log_attempt(ws, job.get("account_id"), job_id, "success",
                 {"platform_ref": platform_ref, "evidence_path": evidence, "channel": "browser"})
    events.emit("publish.browser_confirmed", "publish_job", job_id,
                {"platform_ref": platform_ref, "evidence_path": evidence, "actor": actor},
                actor=actor, workspace_id=ws)
    return {"status": "live", "platform_ref": platform_ref, "evidence_path": evidence, "job": _public_job(_get_job(ws, job_id))}


# ---------------------------------------------------------------- 展示与种子

def _public_job(job: dict) -> dict:
    meta = job.get("meta") or {}
    return {
        "id": job["id"],
        "content_type": job["content_type"],
        "ref_id": job["ref_id"],
        "account_id": job["account_id"],
        "channel": job["channel"],
        "scheduled_at": job.get("scheduled_at"),
        "status": job["status"],
        "status_label": _status_label(job["status"]),
        "platform_ref": job.get("platform_ref"),
        "evidence_path": job.get("evidence_path"),
        "error_code": job.get("error_code"),
        "attempts": int(job.get("attempts") or 0),
        "next_retry_at": meta.get("next_retry_at"),
        "variant_similarity": meta.get("variant_similarity"),
        "privacy_level": (meta.get("precheck") or {}).get("privacy_level"),
        "handoff_path": meta.get("handoff_path"),
        "evidence_url": f"/api/v1/m6/evidence?job_id={job['id']}" if job.get("evidence_path") else None,
    }


def list_jobs(ws: str | None = None, status: str | None = None, page: int = 1, size: int = 50) -> tuple[list[dict], int]:
    ensure_schema()
    ws = ws or current_workspace()
    where = "WHERE p.workspace_id = ?"
    params: list[Any] = [ws]
    if status:
        where += " AND p.status = ?"
        params.append(status)
    total_row = db.query_one(f"SELECT COUNT(*) AS n FROM publish_jobs p {where}", params)
    total = int(total_row["n"]) if total_row else 0
    params.extend([size, (page - 1) * size])
    rows = db.query(
        f"SELECT p.*, a.handle AS account_handle, a.env_profile AS env_profile "
        f"FROM publish_jobs p LEFT JOIN accounts a ON a.id = p.account_id AND a.workspace_id = p.workspace_id "
        f"{where} ORDER BY p.scheduled_at DESC, p.id DESC LIMIT ? OFFSET ?",
        params,
    )
    for row in rows:
        row["meta"] = _job_meta(row["id"], ws)
    result = []
    for row in rows:
        item = _public_job(row)
        item["account_handle"] = row.get("account_handle")
        item["env_profile"] = row.get("env_profile")
        result.append(item)
    return result, total


def calendar(ws: str | None = None, start: str | None = None, days: int = 7) -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    days = max(1, min(int(days), 31))
    if start:
        try:
            start_date = date.fromisoformat(start)
        except ValueError as exc:
            raise BadRequest(f"start 不是 YYYY-MM-DD：{start}", "如 ?start=2026-11-17&days=7", code="E_PUB_BAD_DATE") from exc
    else:
        start_date = _now().date() - timedelta(days=days - 1)
    end_date = start_date + timedelta(days=days - 1)
    start_dt = datetime(start_date.year, start_date.month, start_date.day, tzinfo=_now().tzinfo)
    end_dt = datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59, tzinfo=_now().tzinfo)
    jobs, _ = list_jobs(ws, None, 1, 500)
    jobs = [job for job in jobs if job.get("scheduled_at")
            and start_dt <= _parse_dt(job["scheduled_at"]) <= end_dt]
    accounts = db.query("SELECT id, handle, env_profile, status, is_test FROM accounts WHERE workspace_id = ? ORDER BY id", (ws,))
    days_out = []
    for offset in range(days):
        day = (start_date + timedelta(days=offset)).isoformat()
        day_jobs = [job for job in jobs if (job.get("scheduled_at") or "")[:10] == day]
        day_jobs.sort(key=lambda job: job.get("scheduled_at") or "")
        days_out.append({"date": day, "count": len(day_jobs), "jobs": day_jobs})
    return {
        "start": start_date.isoformat(), "end": end_date.isoformat(), "days": days_out,
        "accounts": accounts,
        "week_view": True,
        "note": "一账号一天可排多条；同账号 15 分钟内冲突会被拦；同素材 24 小时内重复会被拦",
    }


def status_snapshot(ws: str | None = None) -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    jobs, total = list_jobs(ws, None, 1, 500)
    today = _day_str(_now())
    counts: dict[str, int] = {}
    for job in jobs:
        counts[job["status"]] = counts.get(job["status"], 0) + 1
    today_jobs = [job for job in jobs if (job.get("scheduled_at") or "")[:10] == today]
    options_content = db.query(
        "SELECT id, title, type, status, ai_disclosed FROM content_items WHERE workspace_id = ? ORDER BY id", (ws,)
    )
    options_listings = db.query(
        "SELECT id, title, status, product_id, store_id FROM listings WHERE workspace_id = ? ORDER BY id", (ws,)
    )
    accounts = db.query("SELECT id, handle, env_profile, status, is_test FROM accounts WHERE workspace_id = ? ORDER BY id", (ws,))
    last_live = next((job for job in jobs if job["status"] in FINAL_STATUSES), None)
    return {
        "workspace_id": ws,
        "counts": {"total": total, **counts},
        "today": {
            "date": today,
            "scheduled": len(today_jobs),
            "live_or_submitted": sum(1 for job in today_jobs if job["status"] in FINAL_STATUSES),
            "awaiting_confirm": counts.get("awaiting_confirm", 0),
            "failed": counts.get("failed", 0),
            "blocked": counts.get("blocked", 0),
        },
        "accounts": accounts,
        "options": {"content_items": options_content, "listings": options_listings, "accounts": accounts},
        "quota": quota_snapshot(ws, today),
        "last_live": last_live,
        "next_step": ("先建演示种子（全是 is_test=1）" if not accounts else
                      "点「一键回填 7 天（沙箱）」验收日历与证据链" if total == 0 else
                      "有待确认的发布单：逐条点「确认发布」；浏览器轨去人工完成最后一步"),
        "guard_note": "未过审只能 SELF_ONLY；浏览器轨永远停在最后一步，系统不替你点发布",
    }


def errors_dictionary() -> dict:
    return {
        "platform_403": [
            {"code": code, **{k: v for k, v in info.items() if k != "retryable"}, "retryable": info["retryable"]}
            for code, info in PLATFORM_ERRORS.items()
        ],
        "internal": [
            {"code": code, **{k: v for k, v in info.items() if k != "retryable"}, "retryable": info["retryable"]}
            for code, info in INTERNAL_ERRORS.items()
        ],
        "rule": "业务型 403 不自动重试；网络/5xx 才按 1/5/15 分钟退避，最多 3 次；平台回执 platform_ref 一旦有值绝不重发",
    }


def _demo_accounts(ws: str) -> list[dict]:
    handles = [f"demo_us_{i:02d}" for i in range(1, 5)]
    accounts = []
    for idx, handle in enumerate(handles, start=1):
        row = db.query_one("SELECT * FROM accounts WHERE workspace_id = ? AND handle = ?", (ws, handle))
        if not row:
            db.execute(
                "INSERT INTO accounts (workspace_id, platform, handle, env_profile, status, is_test) "
                "VALUES (?, 'tiktok', ?, ?, 'active', 1)",
                (ws, handle, f"env-demo-{idx:02d}"),
            )
            row = db.query_one("SELECT * FROM accounts WHERE workspace_id = ? AND handle = ?", (ws, handle))
        accounts.append(row)
    return accounts


def _demo_store(ws: str) -> dict:
    row = db.query_one("SELECT * FROM stores WHERE workspace_id = ? AND shop_id = ?", (ws, "TEST-SHOP-US-001"))
    if not row:
        db.execute(
            "INSERT INTO stores (workspace_id, platform, shop_id, region, auth_ref, is_test) "
            "VALUES (?, 'tiktok', 'TEST-SHOP-US-001', 'US', 'sandbox://test-store-us-001', 1)",
            (ws,),
        )
        row = db.query_one("SELECT * FROM stores WHERE workspace_id = ? AND shop_id = ?", (ws, "TEST-SHOP-US-001"))
    return row


def _demo_products(ws: str) -> list[dict]:
    specs = [
        ("G4-DEMO-PRODUCT-01", "Demo Storage Bin 01", "Home Storage", "38.50", 620, "30x20x18"),
        ("G4-DEMO-PRODUCT-02", "Demo Cable Organizer 02", "Office", "12.80", 180, "12x8x4"),
        ("G4-DEMO-PRODUCT-03", "Demo Travel Pouch 03", "Travel", "21.60", 250, "24x16x6"),
    ]
    products = []
    for source_ref, title, category, cost, weight, dims in specs:
        row = db.query_one("SELECT * FROM products WHERE workspace_id = ? AND source_ref = ?", (ws, source_ref))
        if not row:
            now = _iso(_now())
            db.execute(
                "INSERT INTO products (workspace_id, source_type, source_ref, title, category_id, cost_cny, "
                "weight_g, dims_json, status, is_test, created_at, updated_at) "
                "VALUES (?, 'manual', ?, ?, ?, ?, ?, ?, 'ready', 1, ?, ?)",
                (ws, source_ref, title, category, cost, weight,
                 json.dumps({"size": dims, "unit": "cm"}, ensure_ascii=False), now, now),
            )
            row = db.query_one("SELECT * FROM products WHERE workspace_id = ? AND source_ref = ?", (ws, source_ref))
        products.append(row)
    return products


def _demo_listings(ws: str, products: list[dict], store: dict) -> list[dict]:
    listings = []
    for product in products:
        row = db.query_one("SELECT * FROM listings WHERE workspace_id = ? AND product_id = ?",
                           (ws, product["id"]))
        if not row:
            bullets = [
                "Stackable design keeps shelves tidy",
                "Sturdy frame for everyday household use",
                "Clear label slot for quick identification",
            ]
            db.execute(
                "INSERT INTO listings (workspace_id, product_id, store_id, lang, title, bullets_json, desc, "
                "category_path, status, precheck_json, updated_at) VALUES (?, ?, ?, 'en', ?, ?, ?, ?, 'ready', ?, ?)",
                (ws, product["id"], store["id"], product["title"],
                 json.dumps(bullets, ensure_ascii=False),
                 "Demo listing for sandbox publishing only. Not a real product page.",
                 "Home & Kitchen > Storage & Organization",
                 json.dumps({"status": "pass", "sandbox": True, "note": "G4 演示预检，不代表平台审核"},
                            ensure_ascii=False),
                 _iso(_now())),
            )
            row = db.query_one("SELECT * FROM listings WHERE workspace_id = ? AND product_id = ?",
                               (ws, product["id"]))
        listings.append(row)
    return listings


def _demo_contents(ws: str, products: list[dict], count: int = 21) -> list[dict]:
    hooks = [
        "POV: your shelf finally stops looking like a disaster zone",
        "Three storage mistakes almost every renter makes",
        "I tested this bin for seven days so you do not have to",
        "Small space, zero floor clutter: here is the setup",
        "Stop buying bins before you check these four measurements",
        "The organizer that survived my moving day",
        "What fits inside a 30 by 20 centimeter bin",
    ]
    structures = [
        "hook > problem > demo > proof > soft CTA",
        "hook > three quick cuts > comparison > recap",
        "cold open > unboxing > measurements > storage test",
        "hook > before/after-free tidy montage > checklist",
        "voiceover list > close-up details > end card",
        "day-in-life > friction point > fix > recap",
        "question hook > answer > three uses > CTA",
    ]
    visuals = [
        "bright shelf wide shot", "handheld close-up", "top-down flat lay",
        "window-light counter", "moving-day hallway", "desk setup corner", "closet reorg frame",
    ]
    contents = []
    for index in range(count):
        title = f"DEMO VIDEO {index + 1:02d} · G4 sandbox seed"
        row = db.query_one("SELECT * FROM content_items WHERE workspace_id = ? AND title = ?", (ws, title))
        if row:
            contents.append(row)
            continue
        product = products[index % len(products)]
        asset_path = settings.DATA_DIR / "seed" / f"demo_asset_{index + 1:02d}.svg"
        asset_path.parent.mkdir(parents=True, exist_ok=True)
        if not asset_path.exists():
            asset_path.write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360">'
                f'<rect width="640" height="360" fill="#F7F5F0"/>'
                f'<text x="24" y="170" font-family="Arial" font-size="28" fill="#16283C">G4 DEMO ASSET {index + 1:02d}</text>'
                f'<text x="24" y="210" font-family="Arial" font-size="16" fill="#465667">sandbox placeholder, not a real product image</text>'
                f'</svg>', encoding="utf-8")
        asset = db.query_one("SELECT * FROM media_assets WHERE workspace_id = ? AND path = ?", (ws, str(asset_path)))
        if not asset:
            db.execute(
                "INSERT INTO media_assets (workspace_id, product_id, kind, path, phash, origin, license_note, "
                "is_test, created_at) VALUES (?, ?, 'image', ?, ?, 'generated', ?, 1, ?)",
                (ws, product["id"], str(asset_path), f"seed{index + 1:02d}",
                 "G4 演示种子：程序生成占位图，不是真实商品图", _iso(_now())),
            )
            asset = db.query_one("SELECT * FROM media_assets WHERE workspace_id = ? AND path = ?",
                                 (ws, str(asset_path)))
        script = {
            "hook": hooks[index % len(hooks)],
            "structure": structures[index % len(structures)],
            "visual": visuals[index % len(visuals)],
            "beats": [
                f"beat 1: {hooks[index % len(hooks)]}",
                f"beat 2: show {visuals[index % len(visuals)]} with product #{product['id']}",
                "beat 3: state only verifiable measurements from product_fields",
                "beat 4: AI disclosure on screen for 2 seconds",
            ],
            "ai_disclosure": {"mode": "caption", "text": "AI-generated demo content"},
        }
        db.execute(
            "INSERT INTO content_items (workspace_id, product_id, type, title, script_json, storyboard_json, "
            "asset_ids_json, status, ai_disclosed) VALUES (?, ?, 'video', ?, ?, ?, ?, 'ready', 1)",
            (ws, product["id"], title, json.dumps(script, ensure_ascii=False),
             json.dumps({"structure": script["structure"], "shots": 4}, ensure_ascii=False),
             json.dumps([asset["id"]], ensure_ascii=False)),
        )
        row = db.query_one("SELECT * FROM content_items WHERE workspace_id = ? AND title = ?", (ws, title))
        contents.append(row)
    return contents


def seed_demo(ws: str | None = None, actor: str = "api") -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    accounts = _demo_accounts(ws)
    store = _demo_store(ws)
    products = _demo_products(ws)
    listings = _demo_listings(ws, products, store)
    contents = _demo_contents(ws, products, 21)
    events.emit("publish.seeded", "workspace", ws,
                {"accounts": len(accounts), "stores": 1, "products": len(products),
                 "listings": len(listings), "contents": len(contents), "mode": "sandbox", "is_test": 1},
                actor=actor, workspace_id=ws)
    return {
        "workspace_id": ws, "mode": "sandbox", "is_test": 1,
        "accounts": len(accounts), "stores": 1, "products": len(products),
        "listings": len(listings), "content_items": len(contents),
        "note": "全部是 is_test=1 的演示种子；不代表真实店铺、商品或素材",
    }


def simulate_7day(ws: str | None = None, confirm: bool = False, actor: str = "api") -> dict:
    ensure_schema()
    ws = ws or current_workspace()
    if not confirm:
        raise AppError("回填 7 天会真实写发布记录（仅沙箱），必须人确认",
                       "在页面点「确认执行」；confirm=true 才继续", code="E_PUB_NEEDS_CONFIRM",
                       http_status=409)
    seed = seed_demo(ws, actor=actor)
    accounts = [row for row in db.query("SELECT * FROM accounts WHERE workspace_id = ? ORDER BY id", (ws,))
                if row.get("is_test")]
    contents = [row for row in db.query("SELECT * FROM content_items WHERE workspace_id = ? ORDER BY id", (ws,))
                if row.get("type") == "video" and str(row.get("title") or "").startswith("DEMO VIDEO")]
    if not accounts or len(contents) < 21:
        raise BadRequest("演示种子不完整", "重新调用 seed_demo 后再回填", code="E_PUB_SEED_BAD")
    end = _now().date()
    start = end - timedelta(days=6)
    slots = [(9, 0), (13, 0), (19, 0)]
    created = 0
    live = 0
    failed = 0
    per_day = []
    content_cursor = 0
    for day_offset in range(7):
        day = start + timedelta(days=day_offset)
        day_row = {"date": day.isoformat(), "created": 0, "live": 0, "failed": 0, "jobs": []}
        for slot_index, (hour, minute) in enumerate(slots):
            account = accounts[(day_offset * 3 + slot_index) % len(accounts)]
            scheduled = datetime(day.year, day.month, day.day, hour, minute, tzinfo=_now().tzinfo)
            existing = db.query_one(
                "SELECT * FROM publish_jobs WHERE workspace_id = ? AND account_id = ? AND scheduled_at = ?",
                (ws, account["id"], _iso(scheduled)),
            )
            if existing:
                if existing["status"] in FINAL_STATUSES:
                    live += 1
                    day_row["live"] += 1
                elif existing["status"] == "failed":
                    failed += 1
                    day_row["failed"] += 1
                day_row["jobs"].append({"id": existing["id"], "status": existing["status"], "reused": True})
                content_cursor = max(content_cursor, int(existing["ref_id"]) if str(existing["ref_id"]).isdigit() else 0)
                continue
            content = contents[content_cursor % len(contents)]
            content_cursor += 1
            job = create_job(ws, {
                "content_type": "video", "ref_id": content["id"], "account_id": account["id"],
                "channel": "api", "scheduled_at": _iso(scheduled),
            }, actor=actor, allow_past=True)
            created += 1
            day_row["created"] += 1
            try:
                result = publish_job(ws, job["id"], confirm=True, actor=actor)
                live += 1
                day_row["live"] += 1
                day_row["jobs"].append({"id": job["id"], "status": result["status"],
                                        "platform_ref": result["platform_ref"],
                                        "evidence_path": result["evidence_path"]})
            except AppError as exc:
                failed += 1
                day_row["failed"] += 1
                day_row["jobs"].append({"id": job["id"], "status": "failed", "code": exc.code})
        per_day.append(day_row)
    summary = {
        "mode": "sandbox",
        "warning": "沙箱模拟，不会真实发帖",
        "days": 7, "slots_per_day": 3,
        "created": created, "live": live, "failed": failed,
        "evidence_files": sum(1 for day in per_day for job in day["jobs"] if job.get("evidence_path")),
        "per_day": per_day,
        "seed": seed,
    }
    events.emit("publish.simulated_7day", "workspace", ws,
                {"created": created, "live": live, "failed": failed, "mode": "sandbox"},
                actor=actor, workspace_id=ws)
    return summary


def evidence_for_job(ws: str | None, job_id: int) -> tuple[Path, dict]:
    ws = ws or current_workspace()
    job = _get_job(ws, job_id)
    path = job.get("evidence_path")
    if not path:
        raise NotFound(f"发布单 #{job_id} 还没有证据",
                       "先发布成功并回读，或浏览器轨人工点完再登记", code="E_PUB_EVIDENCE_MISSING")
    resolved = Path(path).resolve()
    root = settings.EVIDENCE_DIR.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise AppError("证据路径越界", "证据只能存在 docs/evidence 下；检查数据库是否被手改",
                       code="E_PUB_EVIDENCE_BAD_PATH", http_status=500) from exc
    if not resolved.exists():
        raise NotFound(f"证据文件不存在：{resolved.name}", "重新发布或检查外接硬盘是否断开",
                       code="E_PUB_EVIDENCE_NOT_FOUND")
    try:
        data = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return resolved, data
