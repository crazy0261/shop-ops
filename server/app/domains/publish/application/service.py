"""B4 发布用例：计划、12 项预检、授权作废、三轨与扫描。"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from random import randint

import psycopg

from app.domains.publish.domain import rules
from app.domains.publish.infrastructure import repo


class PublishNotFound(LookupError):
    pass


class PublishBadRequest(ValueError):
    pass


class PublishInvalid(ValueError):
    pass


class PublishConflict(RuntimeError):
    pass


PAYLOAD_KEYS = (
    "copy",
    "hashtags",
    "media",
    "cover_ok",
    "music",
    "disclosure",
    "ai_label",
    "product_id",
    "asset_key",
)
IMMUTABLE_STATUSES = ("publishing", "published", "to_verify", "archived")


def _uuid(value, field: str, *, required: bool = True) -> uuid.UUID | None:
    if value is None or value == "":
        if required:
            raise PublishBadRequest(f"缺少 {field}")
        return None
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except ValueError as exc:
        raise PublishBadRequest(f"{field} 不合法") from exc


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _payload(raw: Mapping | None) -> dict:
    return {key: raw.get(key) for key in PAYLOAD_KEYS if key in (raw or {})}


def _snapshot(row: Mapping, payload: Mapping | None = None) -> dict:
    body = dict(payload if payload is not None else (row["payload"] or {}))
    body.update(
        {
            "store_id": str(row["store_id"]),
            "account_id": str(row["account_id"]),
            "scheduled_at": _iso(row["scheduled_at"]),
            "timezone": row["timezone"],
        }
    )
    return body


def _plan_no(conn: psycopg.Connection, content_type: str) -> str:
    prefix = "VID" if content_type == "video" else "IMG"
    for _ in range(8):
        candidate = f"{prefix}-{_now():%Y%m%d}-{randint(1000, 9999)}"
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pub_plans WHERE plan_no = %s", (candidate,))
            if cur.fetchone() is None:
                return candidate
    raise PublishConflict("计划号生成失败，请重试")


# --------------------------------------------------------------------------
# 序列化
# --------------------------------------------------------------------------
def _remote_status(conn: psycopg.Connection, plan_id: uuid.UUID) -> str:
    remote = repo.get_remote(conn, plan_id)
    return "not_submitted" if remote is None else remote["remote_status"]


def _summary(conn: psycopg.Connection, row: Mapping) -> dict:
    precheck = repo.get_precheck(conn, row["id"], row["version"])
    return {
        "id": str(row["id"]),
        "plan_no": row["plan_no"],
        "store_id": str(row["store_id"]),
        "account_id": str(row["account_id"]),
        "content_type": row["content_type"],
        "source_kind": row["source_kind"],
        "source_id": None if row["source_id"] is None else str(row["source_id"]),
        "local_status": row["local_status"],
        "remote_status": _remote_status(conn, row["id"]),
        "version": row["version"],
        "channel": row["channel"],
        "scheduled_at": _iso(row["scheduled_at"]),
        "timezone": row["timezone"],
        "country": row["country"],
        "language": row["language"],
        "payload": row["payload"] or {},
        "precheck_passed": None if precheck is None else precheck["passed"],
        "quota": {"source": "待补", "note": "平台未返回配额，不按 15/8 估算"},
    }


def plan_detail(conn: psycopg.Connection, plan_id: uuid.UUID) -> dict:
    row = repo.get_plan(conn, plan_id)
    if row is None:
        raise PublishNotFound("计划不存在")
    authorization = repo.get_authorization(conn, plan_id, row["version"])
    receipt = repo.get_receipt(conn, plan_id)
    handoff = repo.get_handoff(conn, plan_id)
    remote = repo.get_remote(conn, plan_id)
    platform = repo.latest_event(conn, plan_id, "publish.platform_prechecked")
    precheck = repo.get_precheck(conn, plan_id, row["version"])
    events = repo.list_events(conn, plan_id)
    return {
        **_summary(conn, row),
        "precheck": None
        if precheck is None
        else {
            "version": precheck["version"],
            "passed": precheck["passed"],
            "items": precheck["items"],
            "created_at": _iso(precheck["created_at"]),
        },
        "authorization": None
        if authorization is None
        else {
            "version": authorization["version"],
            "authorized_by": authorization["authorized_by"],
            "authorized_at": _iso(authorization["authorized_at"]),
        },
        "receipt": None
        if receipt is None
        else {
            "platform_post_id": receipt["platform_post_id"],
            "raw_text": receipt["raw_text"],
            "simulated": receipt["simulated"],
            "created_at": _iso(receipt["created_at"]),
            "note": "沙箱回执，不是真实平台帖子" if receipt["simulated"] else "",
        },
        "handoff": None
        if handoff is None
        else {
            "instruction": handoff["instruction"],
            "filled_post_url": handoff["filled_post_url"],
            "filled_at": _iso(handoff["filled_at"]),
        },
        "remote": None
        if remote is None
        else {
            "remote_status": remote["remote_status"],
            "raw": remote["raw"],
            "fetched_at": _iso(remote["fetched_at"]),
        },
        "platform_precheck": None
        if platform is None
        else {**platform["detail"], "created_at": _iso(platform["created_at"])},
        "events": [
            {
                "event": event["event"],
                "from_status": event["from_status"],
                "to_status": event["to_status"],
                "detail": event["detail"],
                "created_at": _iso(event["created_at"]),
            }
            for event in events[-50:]
        ],
    }


def list_plans(conn: psycopg.Connection, store_id: uuid.UUID) -> dict:
    rows = repo.list_plans(conn, store_id)
    return {"items": [_summary(conn, row) for row in rows], "total": len(rows)}


# --------------------------------------------------------------------------
# 建计划 / 改计划
# --------------------------------------------------------------------------
def create_plan(
    conn: psycopg.Connection,
    *,
    store_id,
    account_id,
    content_type: str,
    source_kind: str,
    source_id=None,
    channel: str = "sandbox",
    scheduled_at=None,
    timezone_name: str | None = None,
    language: str | None = None,
    payload: Mapping | None = None,
) -> dict:
    store = _uuid(store_id, "store_id")
    account = _uuid(account_id, "account_id")
    store_row = repo.get_store(conn, store)
    if store_row is None:
        raise PublishNotFound("店铺不存在")
    account_row = repo.get_account(conn, account)
    if account_row is None or account_row["store_id"] != store:
        raise PublishBadRequest("发布账号不存在或不属于该店铺")
    if content_type not in rules.CONTENT_TYPES:
        raise PublishBadRequest("内容类型只能是视频 / 图文")
    if source_kind not in rules.SOURCE_KINDS:
        raise PublishBadRequest("来源只能是视频生产单 / 图组 / 手工上传")
    if channel not in rules.CHANNELS:
        raise PublishBadRequest("渠道只能是真实 / 沙箱 / 浏览器交接")
    plan_id = repo.insert_plan(
        conn,
        store_id=store,
        account_id=account,
        plan_no=_plan_no(conn, content_type),
        content_type=content_type,
        source_kind=source_kind,
        source_id=_uuid(source_id, "source_id", required=False),
        channel=channel,
        scheduled_at=scheduled_at,
        timezone=timezone_name,
        country=store_row["country"],
        language=language,
        payload=_payload(payload),
    )
    repo.insert_event(
        conn,
        plan_id=plan_id,
        event="publish.plan.created",
        from_status=None,
        to_status="draft",
        detail={"content_type": content_type, "source_kind": source_kind},
    )
    return plan_detail(conn, plan_id)


def update_plan(
    conn: psycopg.Connection,
    *,
    plan_id: uuid.UUID,
    version: int,
    changes: Mapping,
) -> dict:
    row = repo.get_plan(conn, plan_id)
    if row is None:
        raise PublishNotFound("计划不存在")
    if row["local_status"] in IMMUTABLE_STATUSES:
        raise PublishConflict("已发布 / 待核对 / 发布中的计划不可改；请新建草稿")
    if version != row["version"]:
        raise PublishConflict("版本冲突，请刷新后重试")

    old_payload = dict(row["payload"] or {})
    new_payload = dict(old_payload)
    for key in PAYLOAD_KEYS:
        if key in changes:
            new_payload[key] = changes[key]
    account_id = row["account_id"]
    if changes.get("account_id"):
        candidate = _uuid(changes["account_id"], "account_id")
        account_row = repo.get_account(conn, candidate)
        if account_row is None or account_row["store_id"] != row["store_id"]:
            raise PublishBadRequest("发布账号不存在或不属于该店铺")
        account_id = candidate
    scheduled_at = row["scheduled_at"]
    if "scheduled_at" in changes:
        scheduled_at = changes["scheduled_at"]
    timezone_name = row["timezone"]
    if "timezone" in changes:
        timezone_name = changes["timezone"]

    new_row = {
        **row,
        "account_id": account_id,
        "scheduled_at": scheduled_at,
        "timezone": timezone_name,
    }
    reasons = rules.invalidation_reasons(
        old=_snapshot(row, old_payload),
        new=_snapshot(new_row, new_payload),
    )
    next_version = row["version"] + 1
    if row["local_status"] == "authorized" and not reasons:
        status = row["local_status"]
    elif row["local_status"] == "authorized":
        status = "ready"
    else:
        status = "draft"
    repo.update_plan(
        conn,
        plan_id,
        account_id=account_id,
        local_status=status,
        version=next_version,
        scheduled_at=scheduled_at,
        timezone=timezone_name,
        payload=new_payload,
    )
    if reasons and row["local_status"] == "authorized":
        repo.insert_event(
            conn,
            plan_id=plan_id,
            event="publish.authorization_invalidated",
            from_status="authorized",
            to_status="ready",
            detail={"reasons": reasons, "from_version": row["version"], "to_version": next_version},
        )
    else:
        repo.insert_event(
            conn,
            plan_id=plan_id,
            event="publish.plan.updated",
            from_status=row["local_status"],
            to_status=status,
            detail={"from_version": row["version"], "to_version": next_version},
        )
    return plan_detail(conn, plan_id)


# --------------------------------------------------------------------------
# 12 项预检 / 平台预检
# --------------------------------------------------------------------------
def _precheck_context(conn: psycopg.Connection, row: Mapping) -> dict:
    store = repo.get_store(conn, row["store_id"])
    account = repo.get_account(conn, row["account_id"])
    payload = row["payload"] or {}
    asset_key = payload.get("asset_key")
    return {
        "content_type": row["content_type"],
        "store_ok": store is not None and store["status"] == "enabled",
        "account_ok": account is not None and account["auth_status"] == "authorized",
        "product_id": payload.get("product_id"),
        "media": payload.get("media"),
        "cover_ok": payload.get("cover_ok"),
        "copy": payload.get("copy"),
        "hashtags": payload.get("hashtags"),
        "music": payload.get("music"),
        "disclosure": payload.get("disclosure"),
        "ai_label": payload.get("ai_label"),
        "scheduled_at": row["scheduled_at"],
        "timezone": row["timezone"],
        "conflict_15m": repo.account_conflict(
            conn,
            plan_id=row["id"],
            account_id=row["account_id"],
            scheduled_at=row["scheduled_at"],
            minutes=rules.CONFLICT_ACCOUNT_MINUTES,
        ),
        "conflict_24h": repo.asset_conflict(
            conn,
            plan_id=row["id"],
            asset_key=asset_key,
            scheduled_at=row["scheduled_at"],
            hours=rules.CONFLICT_ASSET_HOURS,
        ),
        "duplicate": repo.duplicate_plan(
            conn,
            plan_id=row["id"],
            account_id=row["account_id"],
            asset_key=asset_key,
        ),
    }


def run_precheck(conn: psycopg.Connection, plan_id: uuid.UUID) -> dict:
    row = repo.get_plan(conn, plan_id)
    if row is None:
        raise PublishNotFound("计划不存在")
    if row["local_status"] in IMMUTABLE_STATUSES:
        raise PublishConflict("已发布 / 待核对 / 发布中的计划不能再跑预检")
    items = rules.run_prechecks(_precheck_context(conn, row))
    passed = rules.precheck_passed(items)
    warnings = rules.precheck_warnings(items)
    previous = repo.get_precheck(conn, plan_id, row["version"])
    changed = previous is not None and previous["items"] != items

    version = row["version"]
    status = row["local_status"]
    if changed and row["local_status"] == "authorized":
        version = row["version"] + 1
        status = "ready"
        repo.update_plan(
            conn,
            plan_id,
            account_id=row["account_id"],
            local_status=status,
            version=version,
            scheduled_at=row["scheduled_at"],
            timezone=row["timezone"],
            payload=row["payload"] or {},
        )
        repo.insert_event(
            conn,
            plan_id=plan_id,
            event="publish.authorization_invalidated",
            from_status="authorized",
            to_status="ready",
            detail={"reasons": ["预检重跑后计划值变化"], "from_version": row["version"], "to_version": version},
        )
    else:
        if passed:
            status = "ready" if row["content_type"] == "image" else "prechecked"
        elif row["local_status"] in ("prechecked", "ready"):
            status = "draft"
        repo.set_status(conn, plan_id, status)

    repo.upsert_precheck(
        conn, plan_id=plan_id, version=version, items=items, passed=passed
    )
    repo.insert_event(
        conn,
        plan_id=plan_id,
        event="publish.prechecked",
        from_status=row["local_status"],
        to_status=status,
        detail={
            "version": version,
            "passed": passed,
            "warnings": warnings,
            "failed": [item["id"] for item in items if not item["passed"]],
        },
    )
    return {
        "items": items,
        "passed": passed,
        "warnings": warnings,
        "version": version,
        "local_status": status,
    }


def platform_precheck(conn: psycopg.Connection, plan_id: uuid.UUID) -> dict:
    row = repo.get_plan(conn, plan_id)
    if row is None:
        raise PublishNotFound("计划不存在")
    if row["content_type"] == "image":
        raise PublishInvalid("图文固定「无平台预检」，只做本地 12 项 + 人工核对")
    if row["local_status"] in IMMUTABLE_STATUSES:
        raise PublishConflict("已发布 / 待核对 / 发布中的计划不能再跑平台预检")
    payload = row["payload"] or {}
    media_pass, media_detail = rules.media_ok(payload.get("media"))
    if not media_pass:
        passed = False
        raw = f"SIM-PLATFORM-PRECHECK: 不通过 · {media_detail} · 原文未改写"
    elif not payload.get("product_id"):
        passed = False
        raw = "SIM-PLATFORM-PRECHECK: 不通过 · 缺少商品编号 · 原文未改写"
    else:
        passed = True
        raw = "SIM-PLATFORM-PRECHECK: 通过 · 平台原文未改写"
    valid_until = _now() + rules.PLATFORM_PRECHECK_TTL
    repo.insert_event(
        conn,
        plan_id=plan_id,
        event="publish.platform_prechecked",
        from_status=row["local_status"],
        to_status="ready" if passed else row["local_status"],
        detail={
            "version": row["version"],
            "passed": passed,
            "raw_text": raw,
            "valid_until": valid_until.isoformat(),
        },
    )
    if passed and row["local_status"] == "prechecked":
        repo.set_status(conn, plan_id, "ready")
    return {
        "passed": passed,
        "raw_text": raw,
        "valid_until": valid_until.isoformat(),
        "version": row["version"],
    }


# --------------------------------------------------------------------------
# 授权 / 作废
# --------------------------------------------------------------------------
def authorize(
    conn: psycopg.Connection,
    *,
    plan_id: uuid.UUID,
    version: int,
    acknowledged: bool,
    authorized_by: str,
) -> dict:
    row = repo.get_plan(conn, plan_id)
    if row is None:
        raise PublishNotFound("计划不存在")
    if version != row["version"]:
        raise PublishConflict("版本冲突：旧版本的预检不能用于授权")
    if not acknowledged:
        raise PublishInvalid("必须勾选已知悉才能确认发布")
    if row["local_status"] != "ready":
        raise PublishConflict("只有待发状态才能确认授权")
    if row["scheduled_at"] is None:
        raise PublishInvalid("先设置排期再确认授权")
    if row["content_type"] == "video":
        latest = repo.latest_event(conn, plan_id, "publish.platform_prechecked")
        if latest is None:
            raise PublishInvalid("视频计划必须先通过平台预检")
        detail = latest["detail"] or {}
        if not detail.get("passed") or int(detail.get("version", 0)) != row["version"]:
            raise PublishInvalid("平台预检未通过或版本已变化，不能确认")
        valid_until_raw = detail.get("valid_until")
        valid_until = (
            datetime.fromisoformat(valid_until_raw) if isinstance(valid_until_raw, str) else None
        )
        if rules.platform_precheck_expired(valid_until, _now()):
            raise PublishInvalid("平台预检已过期，必须重跑")
    repo.insert_authorization(
        conn, plan_id=plan_id, version=row["version"], authorized_by=authorized_by
    )
    repo.set_status(conn, plan_id, "authorized")
    repo.insert_event(
        conn,
        plan_id=plan_id,
        event="publish.authorized",
        from_status=row["local_status"],
        to_status="authorized",
        detail={"version": row["version"], "authorized_by": authorized_by},
    )
    return plan_detail(conn, plan_id)


def revoke_authorization(conn: psycopg.Connection, plan_id: uuid.UUID) -> dict:
    row = repo.get_plan(conn, plan_id)
    if row is None:
        raise PublishNotFound("计划不存在")
    if row["local_status"] != "authorized":
        raise PublishConflict("只有已授权状态才能人工作废")
    repo.set_status(conn, plan_id, "ready")
    repo.insert_event(
        conn,
        plan_id=plan_id,
        event="publish.authorization_revoked",
        from_status="authorized",
        to_status="ready",
        detail={"version": row["version"]},
    )
    return plan_detail(conn, plan_id)


# --------------------------------------------------------------------------
# 发布执行（沙箱 / 浏览器 / 真实）
# --------------------------------------------------------------------------
def _execute(conn: psycopg.Connection, row: Mapping) -> None:
    plan_id = row["id"]
    channel = row["channel"]
    if channel == "real":
        # 本版没有创作者凭据：真实通道失败即失败，不自动改沙箱、不重试。
        repo.upsert_remote(conn, plan_id=plan_id, remote_status="not_submitted", raw={"reason": "真实通道未接入"})
        repo.set_status(conn, plan_id, "failed")
        repo.insert_event(
            conn,
            plan_id=plan_id,
            event="publish.failed",
            from_status="publishing",
            to_status="failed",
            detail={"reason": "真实通道未接入", "channel": "real"},
        )
        return
    if channel == "browser":
        instruction = (
            f"浏览器交接单：{row['plan_no']} · {row['content_type']} · "
            f"{row['timezone'] or '待补'} · 人工发布后回填帖子地址"
        )
        repo.upsert_handoff(conn, plan_id=plan_id, instruction=instruction)
        repo.upsert_remote(conn, plan_id=plan_id, remote_status="not_submitted", raw={"channel": "browser"})
        repo.set_status(conn, plan_id, "to_verify")
        repo.insert_event(
            conn,
            plan_id=plan_id,
            event="publish.handoff_created",
            from_status="publishing",
            to_status="to_verify",
            detail={"instruction": instruction},
        )
        return
    # 沙箱：确定性回执，simulated=true，绝不洗成真实。
    kind = "V" if row["content_type"] == "video" else "IMG"
    post_id = f"SBX-{kind}-{row['plan_no']}-{randint(1000, 9999)}"
    repo.insert_receipt(
        conn,
        plan_id=plan_id,
        platform_post_id=post_id,
        raw_text="沙箱回执：不是真实平台帖子（simulated=true）",
        simulated=True,
    )
    status = rules.publish_succeeded(row["content_type"])
    remote = "success" if row["content_type"] == "video" else "to_verify"
    repo.upsert_remote(conn, plan_id=plan_id, remote_status=remote, raw={"simulated": True})
    repo.set_status(conn, plan_id, status)
    repo.insert_event(
        conn,
        plan_id=plan_id,
        event="publish.executed",
        from_status="publishing",
        to_status=status,
        detail={"platform_post_id": post_id, "simulated": True, "remote_status": remote},
    )


def publish_now(conn: psycopg.Connection, plan_id: uuid.UUID) -> dict:
    row = repo.get_plan(conn, plan_id)
    if row is None:
        raise PublishNotFound("计划不存在")
    if row["local_status"] != "authorized":
        raise PublishConflict("只有已授权计划才能立即发布")
    repo.set_status(conn, plan_id, "publishing")
    repo.insert_event(
        conn,
        plan_id=plan_id,
        event="publish.triggered",
        from_status="authorized",
        to_status="publishing",
        detail={"version": row["version"], "mode": "now"},
    )
    refreshing = repo.get_plan(conn, plan_id)
    assert refreshing is not None
    _execute(conn, refreshing)
    return plan_detail(conn, plan_id)


def scan_due(conn: psycopg.Connection, now: datetime | None = None) -> dict:
    """R-13/R-14：30 秒扫描；同计划同版本只处理一次；跨过排期按漏发。"""
    moment = now or _now()
    rows = repo.list_due(conn, moment)
    published = 0
    missed = 0
    for row in rows:
        action = rules.missed_or_publish(row["scheduled_at"], moment)
        if action == "missed":
            repo.set_status(conn, row["id"], "missed")
            repo.insert_event(
                conn,
                plan_id=row["id"],
                event="publish.missed",
                from_status="authorized",
                to_status="missed",
                detail={
                    "reason": "服务未运行，跨过排期",
                    "scheduled_at": _iso(row["scheduled_at"]),
                    "note": "漏发只记不补，不占配额，不自动挪时间",
                },
            )
            missed += 1
            continue
        repo.set_status(conn, row["id"], "publishing")
        repo.insert_event(
            conn,
            plan_id=row["id"],
            event="publish.triggered",
            from_status="authorized",
            to_status="publishing",
            detail={"version": row["version"], "mode": "scan"},
        )
        refreshing = repo.get_plan(conn, row["id"])
        assert refreshing is not None
        _execute(conn, refreshing)
        published += 1
    return {"processed": len(rows), "published": published, "missed": missed}


def reschedule(
    conn: psycopg.Connection,
    *,
    plan_id: uuid.UUID,
    scheduled_at,
    timezone_name: str,
) -> dict:
    row = repo.get_plan(conn, plan_id)
    if row is None:
        raise PublishNotFound("计划不存在")
    if row["local_status"] not in ("missed", "failed"):
        raise PublishConflict("只有漏发 / 失败的计划才能重排")
    if scheduled_at is None:
        raise PublishBadRequest("重新排期必须给新时间")
    repo.update_plan(
        conn,
        plan_id,
        account_id=row["account_id"],
        local_status="ready",
        version=row["version"] + 1,
        scheduled_at=scheduled_at,
        timezone=timezone_name or row["timezone"],
        payload=row["payload"] or {},
    )
    repo.insert_event(
        conn,
        plan_id=plan_id,
        event="publish.rescheduled",
        from_status=row["local_status"],
        to_status="ready",
        detail={"scheduled_at": _iso(scheduled_at), "timezone": timezone_name},
    )
    return plan_detail(conn, plan_id)


def query_status(conn: psycopg.Connection, plan_id: uuid.UUID) -> dict:
    row = repo.get_plan(conn, plan_id)
    if row is None:
        raise PublishNotFound("计划不存在")
    if row["content_type"] == "image":
        repo.upsert_remote(conn, plan_id=plan_id, remote_status="to_verify", raw={"reason": "平台无状态接口"})
        return {
            "remote_status": "to_verify",
            "local_status": row["local_status"],
            "note": "图文平台无状态接口，只能人工到后台核对",
        }
    remote = repo.get_remote(conn, plan_id)
    status = "not_submitted" if remote is None else remote["remote_status"]
    if status == "failed" and row["local_status"] == "published":
        repo.set_status(conn, plan_id, "failed")
        repo.insert_event(
            conn,
            plan_id=plan_id,
            event="publish.remote_failed",
            from_status="published",
            to_status="failed",
            detail={"remote_status": "failed"},
        )
    return {
        "remote_status": status,
        "local_status": repo.get_plan(conn, plan_id)["local_status"],
        "note": "远端态独立存储，不覆盖本地态",
    }


def handoff_return(
    conn: psycopg.Connection, *, plan_id: uuid.UUID, post_url: str
) -> dict:
    row = repo.get_plan(conn, plan_id)
    if row is None:
        raise PublishNotFound("计划不存在")
    url = (post_url or "").strip()
    if not url:
        raise PublishBadRequest("回填必须填帖子地址")
    if row["local_status"] not in ("to_verify", "publishing"):
        raise PublishConflict("只有待核对 / 发布中的计划才能回填")
    repo.upsert_handoff(
        conn,
        plan_id=plan_id,
        instruction=(repo.get_handoff(conn, plan_id) or {}).get("instruction", "人工交接单"),
        filled_post_url=url,
        filled_at=_now(),
    )
    repo.set_status(conn, plan_id, "published")
    repo.upsert_remote(conn, plan_id=plan_id, remote_status="success", raw={"manual": True, "post_url": url})
    repo.insert_event(
        conn,
        plan_id=plan_id,
        event="publish.handoff_filled",
        from_status=row["local_status"],
        to_status="published",
        detail={"post_url": url, "confirmed_by": "human"},
    )
    return plan_detail(conn, plan_id)


def receipt(conn: psycopg.Connection, plan_id: uuid.UUID) -> dict:
    row = repo.get_plan(conn, plan_id)
    if row is None:
        raise PublishNotFound("计划不存在")
    record = repo.get_receipt(conn, plan_id)
    if record is None:
        raise PublishNotFound("还没有回执")
    return {
        "plan_no": row["plan_no"],
        "platform_post_id": record["platform_post_id"],
        "raw_text": record["raw_text"],
        "simulated": record["simulated"],
        "created_at": _iso(record["created_at"]),
        "note": "沙箱回执，不是真实平台帖子" if record["simulated"] else "",
    }


def accounts(conn: psycopg.Connection, store_id: uuid.UUID) -> dict:
    rows = repo.list_accounts(conn, store_id)
    return {
        "items": [
            {
                "id": str(row["id"]),
                "platform_handle": row["platform_handle"],
                "display_name": row["display_name"],
                "auth_status": row["auth_status"],
                "quota_text": row["quota_text"],
            }
            for row in rows
        ]
    }


def tracks(conn: psycopg.Connection) -> dict:
    return {
        "items": [
            {"key": "real", "available": False, "reason": "未配置创作者凭据；真实失败不会自动改沙箱"},
            {"key": "sandbox", "available": True, "reason": "确定性回执 SBX-*，simulated=true"},
            {"key": "browser", "available": True, "reason": "人工发布后回填帖子地址"},
        ],
        "quota": {"source": "待补", "note": "平台未返回配额，不按 15/8 估算"},
        "gaps": [
            "无隐私级别参数：发出去即公开",
            "视频无 AI 标识字段：只能写进文案",
            "无付费合作披露参数：需到平台后台补标",
        ],
    }
