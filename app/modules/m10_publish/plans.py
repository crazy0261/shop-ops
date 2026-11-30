"""P5 发布计划：12 项预检、双平台账号矩阵、配额/冲突、remote_status、证据。

硬口径：
- 只允许 is_test=1 的测试账号；API 轨只出 simulated=true 回执；浏览器轨只出交接单。
- 本地 status 与平台 remote_status 分开，平台回执才改 remote。
- IG 与 TikTok 的文案/比例/配额/时区分开校验。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from config import settings
from core import db, events, guard
from core.errors import AppError, BadRequest, NotFound
from core.workspace import current_workspace

from . import schema

EVIDENCE_DIR = Path(settings.EVIDENCE_DIR) / "G4v2_publish"
PLATFORMS = ("tiktok", "instagram")
CONTENT_TYPES = ("photo", "video")
TIKTOK_LIMIT = 15
IG_LIMIT = 8
CLIENT_LIMIT = 15
CONFLICT_MINUTES = 15
DUPLICATE_HOURS = 24
LOCAL_STATUS = ("draft", "ready", "preparing", "publishing", "published", "failed", "archived")
REMOTE_STATUS = ("unsubmitted", "preparing", "scheduled", "processing", "published", "verification_needed", "rejected")
ALLOWED_MUSIC = ("none", "auto", "specified", "original")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _json(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "America/Los_Angeles")
    except ZoneInfoNotFoundError as exc:
        raise BadRequest("时区不合法", "用 IANA 名称，如 America/Los_Angeles", code="E_TZ") from exc


def _dt(value: str | None, tz_name: str) -> datetime:
    zone = _tz(tz_name)
    if not value:
        return (datetime.now().astimezone().astimezone(zone) + timedelta(hours=1)).replace(second=0, microsecond=0)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise BadRequest("scheduled_at 不是 ISO8601", "如 2026-11-17T09:00:00-08:00", code="E_SCHEDULE") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=zone)
    return parsed.astimezone(zone)


def _plan_no(ws: str, platform: str, when: datetime) -> str:
    day = when.strftime("%Y%m%d")
    prefix = f"PUB-{day}-"
    n = int((db.query_one(
        "SELECT COUNT(*) AS n FROM publish_plans WHERE workspace_id=? AND plan_no LIKE ?", (ws, prefix + "%")
    ) or {}).get("n") or 0) + 1
    return f"{prefix}{n:03d}"


def _account(ws: str, platform: str, handle: str) -> dict:
    row = db.query_one(
        "SELECT * FROM accounts WHERE workspace_id=? AND platform=? AND handle=?",
        (ws, platform, handle),
    )
    if not row:
        raise NotFound("发布账号不存在", "从账号矩阵选一个测试账号", code="E_ACCOUNT_NOT_FOUND")
    if row.get("status") != "active":
        raise AppError("账号不可用", f"当前状态 {row.get('status')}；登录态过期先处理", code="E_ACCOUNT_STATUS", http_status=409)
    if int(row.get("is_test") or 0) != 1:
        raise AppError("真实账号被禁止", "本工作台只允许 is_test=1 的测试账号", code="E_PUB_REAL_ACCOUNT", http_status=403)
    return row


def _media(ws: str, items: Any) -> list[dict]:
    if not isinstance(items, list) or not items:
        raise BadRequest("media 必须是非空数组", "传 [{path,kind,sha256}]；视频要真实 MP4", code="E_MEDIA")
    result: list[dict] = []
    for item in items:
        if isinstance(item, str):
            item = {"path": item}
        if not isinstance(item, dict):
            raise BadRequest("media 元素必须是对象或路径", "检查 media_json", code="E_MEDIA_ITEM")
        path = Path(str(item.get("path") or ""))
        if not path.exists() or not path.is_file():
            raise NotFound("媒体文件不存在", "先上传/生成再排期；不要用占位路径", code="E_MEDIA_FILE")
        sha = str(item.get("sha256") or "").strip() or _sha(path)
        kind = str(item.get("kind") or ("video" if path.suffix.lower() in (".mp4", ".mov", ".m4v") else "image"))
        result.append({**item, "path": str(path), "sha256": sha, "kind": kind,
                       "size_bytes": path.stat().st_size})
    return result


def _media_hash(media: list[dict]) -> str:
    joined = "|".join(f"{m.get('sha256')}:{m.get('kind')}" for m in media)
    return hashlib.sha256(joined.encode()).hexdigest()[:32]


def _load_media(plan: dict) -> list[dict]:
    data = _json(plan.get("media_json"), [])
    return data if isinstance(data, list) else []


def _plan_public(plan: dict) -> dict:
    out = dict(plan)
    out["media"] = _load_media(plan)
    out["hashtags"] = _json(plan.get("hashtags_json"), [])
    out["evidence"] = _json(plan.get("evidence_json"), {})
    out["preflight"] = _json(plan.get("preflight_json"), {})
    out["media_hash"] = _media_hash(out["media"]) if out["media"] else None
    return out


def get_plan(ws: str, plan_id: int) -> dict:
    schema.ensure()
    row = db.query_one("SELECT * FROM publish_plans WHERE workspace_id=? AND id=?", (ws, plan_id))
    if not row:
        raise NotFound("发布计划不存在", "从发布台列表取 id", code="E_PLAN_NOT_FOUND")
    return _plan_public(row)


def list_plans(ws: str, platform: str | None = None, status: str | None = None,
               page: int = 1, size: int = 50) -> tuple[list[dict], int]:
    schema.ensure()
    where = "WHERE workspace_id=?"
    params: list[Any] = [ws]
    if platform:
        where += " AND platform=?"
        params.append(platform)
    if status:
        where += " AND status=?"
        params.append(status)
    total = int((db.query_one(f"SELECT COUNT(*) AS n FROM publish_plans {where}", tuple(params)) or {}).get("n") or 0)
    rows = db.query(
        f"SELECT * FROM publish_plans {where} ORDER BY COALESCE(scheduled_at,created_at) DESC, id DESC LIMIT ? OFFSET ?",
        tuple(params + [size, (page - 1) * size]),
    )
    return [_plan_public(r) for r in rows], total


def create_plan(ws: str, payload: dict, actor: str = "api") -> dict:
    schema.ensure()
    platform = str(payload.get("platform") or "tiktok").lower()
    if platform not in PLATFORMS:
        raise BadRequest("platform 只能是 tiktok/instagram", "双平台分开建计划", code="E_PLATFORM")
    content_type = str(payload.get("content_type") or "video").lower()
    if content_type not in CONTENT_TYPES:
        raise BadRequest("content_type 只能是 photo/video", "视频用 video，图文用 photo", code="E_CONTENT_TYPE")
    handle = str(payload.get("account_handle") or "").strip()
    if not handle:
        raise BadRequest("缺少 account_handle", "从账号矩阵选", code="E_PUB_ACCOUNT")
    account = _account(ws, platform, handle)
    media = _media(ws, payload.get("media"))
    caption = str(payload.get("caption") or "").strip()
    if not caption:
        raise BadRequest("caption 不能为空", "写英文文案；IG 与 TikTok 分开写", code="E_CAPTION")
    tz_name = str(payload.get("scheduled_timezone") or account.get("timezone") or "America/Los_Angeles")
    when = _dt(payload.get("scheduled_at"), tz_name)
    product_id = payload.get("product_id")
    product_name = str(payload.get("product_name") or "")[:60]
    hashtags = payload.get("hashtags") or []
    if isinstance(hashtags, str):
        hashtags = [hashtags]
    hashtags = [str(h) for h in hashtags if str(h).strip()][:5]
    plan_no = _plan_no(ws, platform, when)
    now = _now()
    db.execute(
        "INSERT INTO publish_plans (workspace_id, plan_no, content_type, platform, account_handle, product_id, "
        "tiktok_product_id, source_production_id, product_name, media_json, caption, translation_zh, hashtags_json, music_mode, music_title, "
        "music_author, music_status, commercial_disclosure, ai_label, status, remote_status, scheduled_at, "
        "scheduled_timezone, remote_scheduled_at, published_at, evidence_json, evidence, version, is_test, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'draft','unsubmitted',?,?,NULL,NULL,?,?,1,1,?,?)",
        (ws, plan_no, content_type, platform, handle, int(product_id) if product_id else None,
         payload.get("tiktok_product_id"), int(payload.get("source_production_id") or 0) or None,
         product_name, _dump(media), caption,
         str(payload.get("translation_zh") or ""), _dump(hashtags),
         str(payload.get("music_mode") or "original"), payload.get("music_title"),
         payload.get("music_author"), str(payload.get("music_status") or "confirmed"),
         str(payload.get("commercial_disclosure") or "none"),
         str(payload.get("ai_label") or "AI-generated"),
         when.isoformat(timespec="minutes"), tz_name,
         _dump({"created": True, "simulated": True}), None, now, now),
    )
    plan_id = int(db.query_one("SELECT last_insert_rowid() AS id")["id"])
    _event(ws, plan_id, "plan.created", {"platform": platform, "account_handle": handle,
                                          "content_type": content_type, "plan_no": plan_no}, actor)
    return get_plan(ws, plan_id)


def _event(ws: str, plan_id: int, event_type: str, payload: dict | None = None, actor: str = "system") -> None:
    db.execute(
        "INSERT INTO publish_plan_events (workspace_id, plan_id, event_type, payload_json, actor, is_test, created_at) "
        "VALUES (?,?,?,?,?,1,?)",
        (ws, plan_id, event_type, _dump(payload or {}), actor, _now()),
    )
    events.emit(event_type, "publish_plan", plan_id, payload or {}, actor=actor, workspace_id=ws)


def update_plan(ws: str, plan: dict, payload: dict, actor: str = "api") -> dict:
    if plan["status"] in ("published", "archived"):
        raise AppError("已发布计划是提交快照，不能改", "要改内容新建草稿；不要篡改证据", code="E_PLAN_IMMUTABLE", http_status=409)
    fields = ("caption", "translation_zh", "hashtags", "music_mode", "music_title", "music_author",
              "music_status", "commercial_disclosure", "ai_label", "scheduled_at", "scheduled_timezone")
    sets: list[str] = []
    params: list[Any] = []
    for key in fields:
        if key not in payload:
            continue
        if key == "hashtags":
            sets.append("hashtags_json=?")
            params.append(_dump([str(h) for h in (payload[key] or []) if str(h).strip()]))
        elif key == "scheduled_at":
            tz_name = str(payload.get("scheduled_timezone") or plan.get("scheduled_timezone") or "America/Los_Angeles")
            sets.append("scheduled_at=?")
            params.append(_dt(payload[key], tz_name).isoformat(timespec="minutes"))
        else:
            column = {"translation_zh": "translation_zh"}.get(key, key)
            sets.append(f"{column}=?")
            params.append(str(payload[key] or ""))
    if not sets:
        raise BadRequest("没有可更新字段", "caption/translation_zh/hashtags/music/scheduled_at 至少一个", code="E_PLAN_UPDATE")
    sets.append("version=version+1")
    sets.append("preflight_json=NULL")
    sets.append("updated_at=?")
    params += [_now(), int(plan["id"])]
    db.execute(f"UPDATE publish_plans SET {', '.join(sets)} WHERE id=?", tuple(params))
    _event(ws, int(plan["id"]), "plan.updated", {"fields": list(payload.keys()), "version": int(plan["version"]) + 1}, actor)
    return get_plan(ws, int(plan["id"]))


def _quota(ws: str, plan: dict, when: datetime) -> dict:
    account = db.query_one("SELECT * FROM accounts WHERE workspace_id=? AND platform=? AND handle=?",
                           (ws, plan["platform"], plan["account_handle"]))
    limit = min(15, int((account or {}).get("daily_limit") or (8 if plan["platform"] == "instagram" else 15)))
    day_start = when.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)
    used_account = int((db.query_one(
        "SELECT COUNT(*) AS n FROM publish_plans WHERE workspace_id=? AND platform=? AND account_handle=? "
        "AND status IN ('published','preparing','publishing') AND scheduled_at >= ? AND scheduled_at < ? AND id<>?",
        (ws, plan["platform"], plan["account_handle"], day_start.isoformat(), day_end.isoformat(), int(plan["id"]))
    ) or {}).get("n") or 0)
    used_client = int((db.query_one(
        "SELECT COUNT(*) AS n FROM publish_plans WHERE workspace_id=? AND status IN ('published','preparing','publishing') "
        "AND scheduled_at >= ? AND scheduled_at < ? AND id<>?",
        (ws, day_start.isoformat(), day_end.isoformat(), int(plan["id"]))
    ) or {}).get("n") or 0)
    return {"account_limit": limit, "account_used": used_account, "account_remaining": max(0, limit - used_account),
            "client_limit": CLIENT_LIMIT, "client_used": used_client, "client_remaining": max(0, CLIENT_LIMIT - used_client)}


def _same_media_conflict(ws: str, plan: dict, when: datetime) -> list[dict]:
    rows = db.query(
        "SELECT id, plan_no, account_handle, platform, scheduled_at, status, media_json FROM publish_plans "
        "WHERE workspace_id=? AND platform=? AND id<>? AND status<>'archived'",
        (ws, plan["platform"], int(plan["id"]))
    )
    target_hash = _media_hash(_load_media(plan))
    out = []
    for row in rows:
        try:
            other_when = datetime.fromisoformat(row["scheduled_at"]) if row.get("scheduled_at") else None
        except ValueError:
            other_when = None
        if not other_when:
            continue
        delta = abs((other_when - when).total_seconds())
        if delta <= DUPLICATE_HOURS * 3600 and _media_hash(_load_media(row)) == target_hash:
            out.append({"id": row["id"], "plan_no": row.get("plan_no"), "account_handle": row.get("account_handle"),
                        "scheduled_at": row.get("scheduled_at")})
    return out


def _check_item(name: str, ok: bool, plan_value: Any, remote_value: Any, fix: str,
                severity: str = "blocked") -> dict:
    return {"name": name, "status": "ok" if ok else severity, "plan_value": plan_value,
            "remote_value": remote_value, "fix": "" if ok else fix}


def preflight(ws: str, plan: dict, actor: str = "api") -> dict:
    when = _dt(plan.get("scheduled_at"), plan.get("scheduled_timezone") or "America/Los_Angeles")
    account = db.query_one("SELECT * FROM accounts WHERE workspace_id=? AND platform=? AND handle=?",
                           (ws, plan["platform"], plan["account_handle"]))
    quota = _quota(ws, plan, when)
    media = _load_media(plan)
    hashtags = _json(plan.get("hashtags_json"), [])
    caption = str(plan.get("caption") or "")
    music = str(plan.get("music_mode") or "")
    product_id = plan.get("product_id")
    product_name = str(plan.get("product_name") or "")
    checks: list[dict] = []
    # 1 账号可用
    account_ok = bool(account) and account.get("status") == "active" and int(account.get("is_test") or 0) == 1
    quota_ok = quota["account_remaining"] > 0 and quota["client_remaining"] > 0
    checks.append(_check_item("账号可用", account_ok and quota_ok,
                              {"status": (account or {}).get("status"), "daily_remaining": quota["account_remaining"],
                               "client_remaining": quota["client_remaining"]},
                              None, "换 active 测试账号 / 推到次日 / 降频；不要改本地时间绕过", "blocked"))
    # 2 商品可挂
    product_ok = bool(product_id)
    product_tag = "not_tagged"
    if plan["platform"] == "instagram" and product_id:
        product_tag = "product_tag_unavailable"
    checks.append(_check_item("商品可挂", product_ok and product_tag != "product_tag_unavailable",
                              {"product_id": product_id, "product_name": product_name[:30], "tag": product_tag},
                              None, "不挂商品也能发，但页面必须标 product_tag_unavailable；不要假装已挂", "pending"))
    # 3 媒体存在
    media_errors = []
    for item in media:
        p = Path(item.get("path") or "")
        if not p.exists():
            media_errors.append(f"缺文件 {p.name}")
        elif item.get("sha256") and _sha(p) != item["sha256"]:
            media_errors.append(f"sha 不一致 {p.name}")
    if plan["content_type"] == "video" and any(p.suffix.lower() not in (".mp4", ".mov", ".m4v") for p in
                                              [Path(i.get("path") or "") for i in media]):
        media_errors.append("video 计划含非视频文件")
    checks.append(_check_item("媒体存在", not media_errors,
                              {"count": len(media), "errors": media_errors},
                              None, "补文件并重算 SHA；视频必须 MP4/MOV", "blocked"))
    # 4 封面
    cover_ok = bool(media) and (media[0].get("first_frame_path") or media[0].get("cover_path") or media[0].get("path"))
    checks.append(_check_item("封面正确", cover_ok, {"cover": (media[0] if media else {}).get("first_frame_path") or (media[0] if media else {}).get("path")},
                              None, "首帧/封面缺失就重导；不拿外链占位", "pending"))
    # 5 文案
    caption_ok = bool(caption.strip()) and len(caption) <= (2200 if plan["platform"] == "tiktok" else 2200)
    checks.append(_check_item("文案非空", caption_ok,
                              {"length": len(caption), "platform": plan["platform"]},
                              None, "补英文文案；IG 首行钩子与 TikTok 分开写", "blocked"))
    # 6 话题
    tags_ok = 3 <= len(hashtags) <= 5
    checks.append(_check_item("话题 3–5 个", tags_ok, {"count": len(hashtags), "hashtags": hashtags},
                              None, "补到 3–5 个；不要混平台专属标签", "pending"))
    # 7 音乐
    music_ok = music in ALLOWED_MUSIC and (music != "specified" or bool(plan.get("music_title")))
    checks.append(_check_item("音乐已确认", music_ok, {"mode": music, "title": plan.get("music_title")},
                              None, "选 none/auto/original，指定曲目就写标题与作者", "blocked"))
    # 8 商业披露
    disclosure_ok = bool(str(plan.get("commercial_disclosure") or "").strip())
    checks.append(_check_item("商业披露", disclosure_ok, {"value": plan.get("commercial_disclosure")},
                              None, "至少选 none / paid partnership", "blocked"))
    # 9 AI 标签
    ai_ok = bool(str(plan.get("ai_label") or "").strip())
    checks.append(_check_item("AI 标签", ai_ok, {"value": plan.get("ai_label")},
                              None, "AI 素材必须选；与素材事实一致", "blocked"))
    # 10 时区与档位
    try:
        zone = _tz(plan.get("scheduled_timezone") or "America/Los_Angeles")
        step = 5 if plan["platform"] == "tiktok" else 10
        tz_ok = when.tzinfo is not None and when.minute % step == 0
        tz_value = {"scheduled_at": when.isoformat(), "timezone": str(zone), "minute_step": step}
    except Exception:
        tz_ok = False
        tz_value = {}
    checks.append(_check_item("时区/档位", tz_ok, tz_value,
                              None, "TikTok 5 分钟档，IG 10 分钟档；目标时区+北京时间并排显示", "blocked"))
    # 11 冲突
    conflicts = db.query(
        "SELECT id, plan_no, scheduled_at FROM publish_plans WHERE workspace_id=? AND platform=? AND account_handle=? "
        "AND id<>? AND status<>'archived' AND scheduled_at >= ? AND scheduled_at <= ?",
        (ws, plan["platform"], plan["account_handle"], int(plan["id"]),
         (when - timedelta(minutes=CONFLICT_MINUTES)).isoformat(), (when + timedelta(minutes=CONFLICT_MINUTES)).isoformat())
    )
    media_conflicts = _same_media_conflict(ws, plan, when)
    checks.append(_check_item("同账号 15 分钟 / 同素材 24h", not conflicts and not media_conflicts,
                              {"account_conflicts": conflicts, "media_conflicts": media_conflicts},
                              None, "换时段/换账号/换素材；不要用改本地时间伪装", "blocked"))
    # 12 重复
    duplicate = db.query(
        "SELECT id, plan_no, published_at FROM publish_plans WHERE workspace_id=? AND platform=? AND account_handle=? "
        "AND id<>? AND status='published' AND media_json=? ORDER BY id DESC LIMIT 3",
        (ws, plan["platform"], plan["account_handle"], int(plan["id"]), plan.get("media_json"))
    )
    checks.append(_check_item("同账号同素材未重复", not duplicate, {"duplicates": duplicate},
                              None, "新建草稿或换素材；已发布计划不可改", "blocked"))
    passed = all(c["status"] == "ok" for c in checks if c["status"] != "pending")
    blocking = [c for c in checks if c["status"] in ("blocked", "mismatch")]
    result = {
        "plan_id": int(plan["id"]), "plan_no": plan.get("plan_no"), "version": int(plan.get("version") or 1),
        "passed": passed, "blocking_count": len(blocking), "checks": checks, "quota": quota,
        "checked_at": _now(), "platform": plan["platform"],
    }
    new_status = "ready" if passed and plan.get("status") == "draft" else plan.get("status")
    db.execute("UPDATE publish_plans SET preflight_json=?, status=?, updated_at=? WHERE id=?",
               (_dump(result), new_status, _now(), int(plan["id"])))
    _event(ws, int(plan["id"]), "plan.preflight", {"passed": passed, "blocking_count": len(blocking)}, actor)
    result["status"] = new_status
    return result


def prepare(ws: str, plan: dict, actor: str = "api") -> dict:
    result = preflight(ws, plan, actor)
    if not result["passed"]:
        raise AppError("发布前检查未通过", "按 fix 修；不要跳过 blocked", code="E_PREFLIGHT", http_status=409,
                       extra={"checks": result["checks"]})
    handoff = {
        "channel": "browser", "handoff": "browser_handoff",
        "account_handle": plan["account_handle"], "env_profile": (db.query_one(
            "SELECT env_profile FROM accounts WHERE workspace_id=? AND platform=? AND handle=?",
            (ws, plan["platform"], plan["account_handle"])) or {}).get("env_profile"),
        "form_readback": _form_readback(plan), "simulated": True,
        "note": "只填表，不点最终发布；人工回填帖子 ID/截图后才变 live",
    }
    db.execute("UPDATE publish_plans SET status='preparing', remote_status='preparing', evidence_json=?, updated_at=? WHERE id=?",
               (_dump({"browser_handoff": handoff, "preflight": result}), _now(), int(plan["id"])))
    _event(ws, int(plan["id"]), "plan.browser_handoff", handoff, actor)
    return {"plan": get_plan(ws, int(plan["id"])) | {"channel": "browser", "awaiting_confirm": True,
                                                     "handoff": handoff}, "preflight": result}


def _form_readback(plan: dict) -> dict:
    media = _load_media(plan)
    return {
        "account_handle": plan.get("account_handle"), "platform": plan.get("platform"),
        "product_id": plan.get("product_id"), "caption": plan.get("caption"),
        "hashtags": _json(plan.get("hashtags_json"), []), "media_count": len(media),
        "music_mode": plan.get("music_mode"), "commercial_disclosure": plan.get("commercial_disclosure"),
        "ai_label": plan.get("ai_label"), "scheduled_at": plan.get("scheduled_at"),
    }


def publish(ws: str, plan: dict, confirm: bool = False, channel: str = "api",
            simulate: bool = True, actor: str = "api") -> dict:
    if not confirm:
        raise AppError("发布必须人工确认", "页面点「确认发布」再调用；代码不替人做最终发布",
                       code="E_PUB_NEEDS_CONFIRM", http_status=409)
    result = preflight(ws, plan, actor)
    if not result["passed"]:
        raise AppError("发布前检查未通过", "按 fix 修；不要跳过 blocked", code="E_PREFLIGHT", http_status=409,
                       extra={"checks": result["checks"]})
    account = _account(ws, plan["platform"], plan["account_handle"])
    if channel == "browser":
        return prepare(ws, plan, actor)
    if not simulate:
        raise AppError("没有真实发布凭证", "只允许沙箱 simulated=true；真实发布需平台审核与凭证",
                       code="E_PUB_SANDBOX_ONLY", http_status=403)
    ref = f"SBX-{datetime.now().astimezone().strftime('%Y%m%d')}-{int(plan['id']):04d}"
    evidence = {
        "simulated": True, "platform": plan["platform"], "account_handle": plan["account_handle"],
        "env_profile": account.get("env_profile"), "plan_no": plan.get("plan_no"), "version": plan["version"],
        "media_sha256": [m.get("sha256") for m in _load_media(plan)],
        "preflight": result, "form_readback": _form_readback(plan),
        "platform_ref": ref, "post_url": f"sandbox://{plan['platform']}/{ref}",
        "published_at": _now(), "note": "SANDBOX ONLY；不是真实平台帖子",
    }
    save = _save_evidence(plan, evidence)
    evidence["evidence_path"] = str(save)
    db.execute(
        "UPDATE publish_plans SET status='published', remote_status='published', platform_ref=?, published_at=?, "
        "evidence_json=?, evidence=?, preflight_json=?, updated_at=? WHERE id=?",
        (ref, evidence["published_at"], _dump(evidence), str(save), _dump(result), _now(), int(plan["id"]))
    )
    _event(ws, int(plan["id"]), "plan.published", {"simulated": True, "platform_ref": ref, "evidence": str(save)}, actor)
    return {"plan": get_plan(ws, int(plan["id"])), "evidence": evidence, "simulated": True, "channel": "api"}


def _save_evidence(plan: dict, evidence: dict) -> Path:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', str(plan.get('plan_no') or plan['id']))}.json"
    path = EVIDENCE_DIR / filename
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def browser_mark_done(ws: str, plan: dict, post_url: str, screenshot: str | None, actor: str = "api") -> dict:
    if plan["status"] not in ("preparing", "publishing") or plan["remote_status"] not in ("preparing", "processing"):
        raise AppError("不是等待人工回填的状态", "浏览器轨必须先 prepare，停在最终发布前",
                       code="E_BROWSER_STATE", http_status=409)
    if not post_url:
        raise BadRequest("缺少帖子链接", "人工发布后复制帖子 URL/ID", code="E_POST_URL")
    evidence = _json(plan.get("evidence_json"), {})
    evidence["browser_result"] = {"post_url": post_url, "screenshot": screenshot,
                                  "confirmed_by_human": True, "simulated": False, "note": "人工回填，不是 API 代发"}
    save = _save_evidence(plan, evidence)
    db.execute(
        "UPDATE publish_plans SET status='published', remote_status='published', platform_ref=?, published_at=?, "
        "evidence_json=?, evidence=?, updated_at=? WHERE id=?",
        (post_url, _now(), _dump(evidence), str(save), _now(), int(plan["id"]))
    )
    _event(ws, int(plan["id"]), "plan.browser_done", {"post_url": post_url, "screenshot": screenshot}, actor)
    return {"plan": get_plan(ws, int(plan["id"])), "evidence": evidence}


def calendar(ws: str, start: str | None = None, days: int = 7) -> list[dict]:
    base = datetime.now().astimezone().date()
    if start:
        try:
            base = datetime.fromisoformat(start).date()
        except ValueError as exc:
            raise BadRequest("start 不是 YYYY-MM-DD", "如 2026-11-17", code="E_DATE") from exc
    out = []
    for i in range(days):
        day = base + timedelta(days=i)
        rows = db.query(
            "SELECT * FROM publish_plans WHERE workspace_id=? AND substr(scheduled_at,1,10)=? ORDER BY scheduled_at, id",
            (ws, day.isoformat())
        )
        out.append({"date": day.isoformat(), "plans": [_plan_public(r) for r in rows]})
    return out


def quota_snapshot(ws: str, day: str | None = None) -> dict:
    target = datetime.now().astimezone().date()
    if day:
        try:
            target = datetime.fromisoformat(day).date()
        except ValueError as exc:
            raise BadRequest("day 不是 YYYY-MM-DD", "如 2026-11-24", code="E_DATE") from exc
    accounts = db.query("SELECT * FROM accounts WHERE workspace_id=? AND platform IN ('tiktok','instagram') ORDER BY platform,id", (ws,))
    rows = []
    for account in accounts:
        limit = min(15, int(account.get("daily_limit") or (8 if account["platform"] == "instagram" else 15)))
        used = int((db.query_one(
            "SELECT COUNT(*) AS n FROM publish_plans WHERE workspace_id=? AND platform=? AND account_handle=? "
            "AND status IN ('published','preparing','publishing') AND substr(scheduled_at,1,10)=?",
            (ws, account["platform"], account["handle"], target.isoformat())
        ) or {}).get("n") or 0)
        rows.append({"platform": account["platform"], "handle": account["handle"], "label": account.get("label"),
                     "timezone": account.get("timezone"), "limit": limit, "used": used,
                     "remaining": max(0, limit - used)})
    return {"date": target.isoformat(), "accounts": rows, "client_limit": CLIENT_LIMIT}


def status(ws: str) -> dict:
    schema.ensure()
    rows = db.query("SELECT platform, status, COUNT(*) AS n FROM publish_plans WHERE workspace_id=? GROUP BY platform,status", (ws,))
    counts: dict[str, dict[str, int]] = {}
    for row in rows:
        counts.setdefault(row["platform"], {})[row["status"]] = row["n"]
    return {
        "workspace_id": ws, "counts": counts,
        "total": int((db.query_one("SELECT COUNT(*) AS n FROM publish_plans WHERE workspace_id=?", (ws,)) or {}).get("n") or 0),
        "accounts": len(db.query("SELECT id FROM accounts WHERE workspace_id=? AND platform IN ('tiktok','instagram')", (ws,))),
        "sandbox_only": True, "gmv_max_label": "GMV Max 归因含自然单，非纯付费 ROAS",
    }


def seed_demo(ws: str | None = None, actor: str = "api") -> dict:
    schema.ensure()
    ws = ws or current_workspace()
    existing = int((db.query_one("SELECT COUNT(*) AS n FROM publish_plans WHERE workspace_id=?", (ws,)) or {}).get("n") or 0)
    if existing:
        return {"workspace_id": ws, "created": 0, "existing": existing, "status": status(ws),
                "note": "已有发布计划，不重复种；页面直接读现有"}
    fixtures = Path(settings.DATA_DIR) / "media" / "fixtures"
    fixtures.mkdir(parents=True, exist_ok=True)
    evidence = Path(settings.EVIDENCE_DIR) / "G4v2_publish"
    evidence.mkdir(parents=True, exist_ok=True)
    created = 0
    tiktok_accounts = db.query("SELECT * FROM accounts WHERE workspace_id='demo' AND platform='tiktok' ORDER BY id")
    products = db.query("SELECT * FROM products WHERE workspace_id='demo' AND source_ref LIKE 'G4-DEMO-PRODUCT-%' GROUP BY source_ref ORDER BY id LIMIT 3")
    products = [db.query_one("SELECT * FROM products WHERE workspace_id='demo' AND source_ref=? ORDER BY id LIMIT 1", (p["source_ref"],))
                for p in products]
    # 21 条：7 天 × 3 条，账号轮换，素材每条一个哈希，避免同素材 24h 重复。
    for idx in range(21):
        day = datetime(2026, 11, 17, 9, 0, tzinfo=ZoneInfo("America/Los_Angeles")) + timedelta(days=idx // 3)
        hour = [9, 13, 19][idx % 3]
        when = day.replace(hour=hour, minute=0)
        account = tiktok_accounts[(idx + idx // 3) % len(tiktok_accounts)]
        product = products[idx % len(products)]
        path = _fixture(idx + 1, fixtures)
        first = _first_frame(path, fixtures)
        plan = create_plan(ws, {
            "content_type": "video", "platform": "tiktok", "account_handle": account["handle"],
            "product_id": product["id"], "product_name": product["title"],
            "media": [{"path": str(path), "kind": "video", "width": 540, "height": 960,
                       "duration_s": 3.0, "first_frame_path": str(first), "cover_path": str(first),
                       "origin": "ffmpeg_test_fixture", "demo_fixture": True}],
            "caption": f"Sandbox demo #{idx + 1}: one product, one clear use case. AI-generated fixture.",
            "translation_zh": "沙箱演示，不是真实发布", "hashtags": ["#TikTokShop", "#SandboxDemo", "#Storage"],
            "music_mode": "original", "commercial_disclosure": "none", "ai_label": "AI-generated",
            "scheduled_at": when.isoformat(timespec="minutes"), "scheduled_timezone": "America/Los_Angeles",
        }, actor)
        result = preflight(ws, plan, actor)
        if not result["passed"]:
            raise AppError("沙箱种子预检失败", "看 checks；不要跳过", code="E_SEED_PREFLIGHT", http_status=500,
                           extra={"plan_no": plan["plan_no"], "checks": result["checks"]})
        publish(ws, plan, confirm=True, channel="api", simulate=True, actor=actor)
        created += 1
    # 1 条浏览器轨：停在最终发布前，演示人工回填。
    path = _fixture(22, fixtures)
    first = _first_frame(path, fixtures)
    browser = create_plan(ws, {
        "content_type": "video", "platform": "tiktok", "account_handle": tiktok_accounts[0]["handle"],
        "product_id": products[0]["id"], "product_name": products[0]["title"],
        "media": [{"path": str(path), "kind": "video", "width": 540, "height": 960,
                   "duration_s": 3.0, "first_frame_path": str(first), "cover_path": str(first)}],
        "caption": "Sandbox browser handoff: no automatic final click.",
        "translation_zh": "浏览器轨演示", "hashtags": ["#TikTokShop", "#SandboxDemo", "#Handoff"],
        "music_mode": "original", "commercial_disclosure": "none", "ai_label": "AI-generated",
        "scheduled_at": "2026-11-24T10:00:00-08:00", "scheduled_timezone": "America/Los_Angeles",
    }, actor)
    prepare(ws, browser, actor)
    # 6 条 IG：4:5/9:16 分开，商品标签权限不足显式 pending，不假装已挂。
    ig_accounts = db.query("SELECT * FROM accounts WHERE workspace_id='demo' AND platform='instagram' ORDER BY id")
    for idx in range(6):
        day = datetime(2026, 11, 25, 10, 0, tzinfo=ZoneInfo("America/Los_Angeles")) + timedelta(days=idx // 2)
        when = day.replace(minute=(idx % 2) * 10)
        account = ig_accounts[idx % len(ig_accounts)]
        path = _fixture(30 + idx, fixtures, ratio="4:5")
        first = _first_frame(path, fixtures)
        plan = create_plan(ws, {
            "content_type": "video", "platform": "instagram", "account_handle": account["handle"],
            "product_id": products[idx % len(products)]["id"], "product_name": products[idx % len(products)]["title"],
            "media": [{"path": str(path), "kind": "video", "width": 1080, "height": 1350,
                       "duration_s": 3.0, "first_frame_path": str(first), "cover_path": str(first)}],
            "caption": f"IG sandbox #{idx + 1}: first-line hook, then context, then CTA.",
            "translation_zh": "IG 沙箱演示", "hashtags": ["#Reels", "#SandboxDemo", "#Storage"],
            "music_mode": "original", "commercial_disclosure": "none", "ai_label": "AI-generated",
            "scheduled_at": when.isoformat(timespec="minutes"), "scheduled_timezone": "America/Los_Angeles",
        }, actor)
        preflight(ws, plan, actor)
        created += 1
    events.emit("publish.seeded", "workspace", ws,
                {"plans": created, "tiktok_live": 21, "browser_awaiting": 1, "instagram_ready": 6, "is_test": 1},
                actor=actor, workspace_id=ws)
    return {"workspace_id": ws, "created": created, "tiktok_live": 21, "browser_awaiting": 1,
            "instagram_ready": 6, "status": status(ws),
            "note": "全部 is_test=1；API 回执 simulated=true；浏览器轨停在 await_confirm"}


def _fixture(index: int, root: Path, ratio: str = "9:16") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if ratio == "4:5":
        w, h = 1080, 1350
    else:
        w, h = 540, 960
    path = root / f"sandbox_{index:03d}.mp4"
    if path.exists() and path.stat().st_size > 0:
        return path
    color = ["0x1d2a3a", "0x6b5741", "0x3e5b4a", "0x7a3b35"][index % 4]
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
        "-i", f"color=c={color}:s={w}x{h}:d=3:r=30",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(path),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=45)
    except (subprocess.SubprocessError, FileNotFoundError) as exc:
        raise AppError("无法生成沙箱测试视频", "确认 ffmpeg 可用；测试视频不是产品成片", code="E_FIXTURE_FFMPEG",
                       http_status=500, extra={"error": str(exc)}) from exc
    return path


def _first_frame(video: Path, root: Path) -> Path:
    frame = root / f"{video.stem}_first.png"
    if frame.exists() and frame.stat().st_size > 0:
        return frame
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vf", "select=eq(n\\,0)", "-frames:v", "1", str(frame)],
            check=True, capture_output=True, text=True, timeout=30,
        )
    except (subprocess.SubprocessError, FileNotFoundError) as exc:
        raise AppError("无法生成沙箱首帧", "确认 ffmpeg 可用", code="E_FIXTURE_FIRST_FRAME",
                       http_status=500, extra={"error": str(exc)}) from exc
    return frame
