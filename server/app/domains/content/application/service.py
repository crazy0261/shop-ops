"""B3 内容生产用例：采集去重、图组五段、视频八段与交接草稿。

接口与页面都只做展示；能不能交、能不能生成、能不能进组，全部在这里判。
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

import psycopg

from app.core import events
from app.domains.content.domain import rules
from app.domains.content.infrastructure import repo


class ContentNotFound(LookupError):
    pass


class ContentInvalid(ValueError):
    pass


class ContentConflict(RuntimeError):
    pass


def _uuid(value: str | uuid.UUID | None, field: str, *, required: bool = True) -> uuid.UUID | None:
    if value is None or value == "":
        if required:
            raise ContentInvalid(f"缺少 {field}")
        return None
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except ValueError as exc:
        raise ContentInvalid(f"{field} 不合法") from exc


def _decimal(value) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


# --------------------------------------------------------------------------
# 采集样本
# --------------------------------------------------------------------------
def _facts(row: Mapping) -> rules.SampleFacts:
    narrative = row["narrative"] or {}
    metrics = row["metrics"] or {}
    return rules.SampleFacts(
        fingerprint=row["fingerprint"],
        duration_sec=row["duration_sec"],
        author=row["author"],
        template=narrative.get("template"),
        likes=metrics.get("likes"),
        views=metrics.get("views"),
        metrics=metrics,
    )


def _status_map(rows: Sequence[Mapping]) -> dict[uuid.UUID, str]:
    """按采集顺序重算四类状态：降级 → 判重 → 配额；只算不删。"""
    kept: list[rules.SampleFacts] = []
    kept_ids: list[uuid.UUID] = []
    statuses: dict[uuid.UUID, str] = {}
    for row in rows:
        facts = _facts(row)
        status = rules.dedupe_status(facts, kept)
        statuses[row["id"]] = status
        if status == rules.STATUS_KEPT:
            kept.append(facts)
            kept_ids.append(row["id"])
    for sample_id, status in zip(kept_ids, rules.apply_quota(kept)):
        if status != rules.STATUS_KEPT:
            statuses[sample_id] = status
    return statuses


def library_counts(conn: psycopg.Connection, channel: str | None = None) -> dict[str, int]:
    rows = repo.list_samples(conn, channel)
    return rules.count_statuses(list(_status_map(rows).values()))


def _cover_payload(raw: Mapping | None) -> tuple[dict, str]:
    raw = raw or {}
    has_url = bool(raw.get("url"))
    state = rules.cover_state(
        official=bool(raw.get("official")) and has_url,
        temporary_frame=bool(raw.get("temporary_frame")) and has_url,
    )
    payload = {
        "state": state,
        "label": rules.cover_label(state),
        "url": rules.cover_url(state, raw.get("url")),
        "note": "非官方封面" if state == rules.COVER_TEMPORARY else None,
    }
    return payload, state


def _sample_payload(row: Mapping, status: str) -> dict:
    narrative = row["narrative"] or {}
    cover = narrative.get("cover") or {
        "state": rules.COVER_MISSING,
        "label": rules.cover_label(rules.COVER_MISSING),
        "url": None,
        "note": None,
    }
    return {
        "id": str(row["id"]),
        "channel": row["channel"],
        "external_id": row["external_id"],
        "author": row["author"],
        "title": row["title"],
        "fingerprint": row["fingerprint"],
        "duration_sec": None if row["duration_sec"] is None else str(row["duration_sec"]),
        "metrics": row["metrics"],
        "metrics_missing": row["metrics_missing"],
        "copyright": row["copyright"],
        "copyright_note": row["copyright_note"],
        "template": narrative.get("template"),
        "has_goods": bool(narrative.get("goods")),
        "cover": cover,
        "status": status,
        "status_label": {
            rules.STATUS_KEPT: "保留",
            rules.STATUS_DUPLICATE: "判重命中",
            rules.STATUS_QUOTA_DROPPED: "配额剔除",
            rules.STATUS_DEGRADED: "降级（缺指纹）",
        }[status],
        "collected_at": _iso(row["collected_at"]),
    }


def list_samples(
    conn: psycopg.Connection,
    *,
    channel: str | None = None,
    status: str | None = None,
    min_likes: int | None = None,
) -> dict:
    rows = repo.list_samples(conn, channel)
    statuses = _status_map(rows)
    items = []
    for row in rows:
        key = statuses[row["id"]]
        if status is not None and key != status:
            continue
        if min_likes is not None and not rules.meets_min_likes(
            (row["metrics"] or {}).get("likes"), min_likes
        ):
            continue
        items.append(_sample_payload(row, key))
    counts = rules.count_statuses(list(statuses.values()))
    return {"items": items, "total": len(items), "counts": counts}


def get_sample(conn: psycopg.Connection, sample_id: uuid.UUID) -> dict:
    rows = repo.list_samples(conn, None)
    statuses = _status_map(rows)
    row = repo.get_sample(conn, sample_id)
    if row is None:
        raise ContentNotFound("样本不存在")
    return _sample_payload(row, statuses.get(sample_id, rules.STATUS_KEPT))


def update_sample_copyright(
    conn: psycopg.Connection,
    *,
    sample_id: uuid.UUID,
    copyright: str,
    copyright_note: str | None,
) -> dict:
    """C-06：单条版权与备注；后两者必须写备注。"""
    rules.validate_copyright(copyright, copyright_note)
    if repo.get_sample(conn, sample_id) is None:
        raise ContentNotFound("样本不存在")
    repo.update_sample_copyright(
        conn, sample_id, copyright=copyright, copyright_note=copyright_note
    )
    events.record(
        conn,
        name="content.sample.copyright",
        aggregate_type="content_sample",
        aggregate_id=sample_id,
        payload={"copyright": copyright},
    )
    return get_sample(conn, sample_id)


def _validate_channel(channel: str) -> str:
    if channel not in ("ins", "tiktok"):
        raise ContentInvalid("渠道只能是 ins / tiktok")
    return channel


def collect_samples(
    conn: psycopg.Connection,
    *,
    channel: str,
    targets: list[str] | str,
    per_target: int | None,
    min_likes: int | None,
    connected: bool,
    copyright: str,
    copyright_note: str | None,
    samples: Sequence[Mapping],
) -> dict:
    """C-01/C-02：一次采集一个批次；同（渠道, 来源标识）幂等更新。"""
    channel = _validate_channel(channel)
    blocked = rules.collect_blocked_reason(connected=connected)
    if blocked is not None:
        raise ContentInvalid(blocked)
    target_list = rules.parse_targets(targets) if isinstance(targets, str) else list(targets)
    if not target_list:
        raise rules.RuleViolation("至少填一个采集目标")
    if len(target_list) > rules.MAX_TARGETS:
        raise rules.RuleViolation(f"采集目标最多 {rules.MAX_TARGETS} 个，当前 {len(target_list)} 个")
    per_target = rules.normalize_per_target(per_target)
    rules.validate_copyright(copyright, copyright_note)

    skipped: list[str] = []
    imported = 0
    for raw in samples:
        external_id = str(raw.get("external_id") or "").strip()
        if not external_id:
            skipped.append("缺来源标识")
            continue
        sample_copyright = str(raw.get("copyright") or copyright)
        sample_note = raw.get("copyright_note", copyright_note)
        rules.validate_copyright(sample_copyright, sample_note)
        if not rules.meets_min_likes((raw.get("metrics") or {}).get("likes"), min_likes):
            skipped.append(f"{external_id}：未达到最低点赞")
            continue
        metrics, missing = rules.sanitize_metrics(channel, raw.get("metrics") or {})
        cover, cover_state = _cover_payload(raw.get("cover"))
        narrative = dict(raw.get("narrative") or {})
        narrative.setdefault("template", raw.get("template"))
        narrative["cover"] = cover
        if cover_state == rules.COVER_MISSING:
            narrative["cover_missing"] = True
        if not (raw.get("fingerprint") or "").strip():
            narrative["degraded"] = True
        repo.upsert_sample(
            conn,
            channel=channel,
            external_id=external_id,
            author=raw.get("author"),
            title=raw.get("title"),
            fingerprint=raw.get("fingerprint"),
            duration_sec=_decimal(raw.get("duration_sec")),
            metrics=metrics,
            metrics_missing=missing,
            copyright=sample_copyright,
            copyright_note=sample_note,
            narrative=narrative,
        )
        imported += 1

    counts = library_counts(conn, channel)
    batch_id = repo.insert_batch(
        conn,
        channel=channel,
        targets=target_list,
        per_target=per_target,
        counts=counts,
    )
    events.record(
        conn,
        name="content.batch.created",
        aggregate_type="content_batch",
        aggregate_id=batch_id,
        payload={"channel": channel, "imported": imported, "counts": counts},
    )
    return {
        "batch_id": str(batch_id),
        "channel": channel,
        "targets": target_list,
        "per_target": per_target,
        "imported": imported,
        "skipped": skipped,
        "counts": counts,
    }


def dedupe(conn: psycopg.Connection, *, channel: str | None = None) -> dict:
    if channel is not None:
        _validate_channel(channel)
    counts = library_counts(conn, channel)
    events.record(
        conn,
        name="content.dedupe.rerun",
        aggregate_type="content_library",
        aggregate_id=uuid.uuid5(uuid.NAMESPACE_URL, "content-library"),
        payload={"channel": channel, "counts": counts},
    )
    return {"channel": channel, "counts": counts}


# --------------------------------------------------------------------------
# 图组
# --------------------------------------------------------------------------
def _product_signature(product: Mapping) -> str:
    return rules.product_signature(
        {
            "title": product["title"],
            "status": product["status"],
            "category_id": str(product["category_id"]) if product["category_id"] else None,
            "origin": product["origin"],
            "updated_at": _iso(product["updated_at"]),
        }
    )


def _serialize_set(row: Mapping) -> dict:
    return {
        "id": str(row["id"]),
        "product_id": str(row["product_id"]),
        "store_id": None if row["store_id"] is None else str(row["store_id"]),
        "status": row["status"],
        "style_thread_id": row["style_thread_id"],
        "qa_passed_count": row["qa_passed_count"],
        "copyright": row["copyright"],
        "copyright_note": row["copyright_note"],
        "created_at": _iso(row["created_at"]),
    }


def _serialize_asset(row: Mapping) -> dict:
    return {
        "id": str(row["id"]),
        "set_id": str(row["set_id"]),
        "file_id": str(row["file_id"]),
        "role": row["role"],
        "qa": row["qa"],
        "parent_asset_id": None
        if row["parent_asset_id"] is None
        else str(row["parent_asset_id"]),
        "region_ratio": None if row["region_ratio"] is None else str(row["region_ratio"]),
        "created_at": _iso(row["created_at"]),
    }


def _validate_asset_input(
    conn: psycopg.Connection, raw: Mapping, *, allow_set_id: uuid.UUID | None = None
) -> dict:
    file_id = _uuid(raw.get("file_id"), "file_id")
    file_row = repo.get_file(conn, file_id)
    if file_row is None:
        raise ContentInvalid("文件不存在，图片必须是真实文件")
    qa = dict(raw.get("qa") or {})
    qa["reviewer"] = raw.get("reviewer")
    if raw.get("placeholder") is not None:
        qa["placeholder"] = bool(raw.get("placeholder"))
    problems = rules.validate_qa(qa, raw.get("reviewer"))
    if problems:
        raise ContentInvalid("；".join(problems))
    if rules.is_placeholder_asset(qa):
        raise ContentInvalid("占位图不能进组，也不能作父图")
    ratio = _decimal(raw.get("region_ratio"))
    if not rules.region_within_limit(ratio):
        raise ContentInvalid("局部改图区域超过 45%")
    parent_id = _uuid(raw.get("parent_asset_id"), "parent_asset_id", required=False)
    if parent_id is not None:
        parent = repo.get_asset(conn, parent_id)
        if parent is None:
            raise ContentInvalid("父图不存在")
        if allow_set_id is not None and parent["set_id"] != allow_set_id:
            raise ContentInvalid("父图不属于当前图组")
        if rules.is_placeholder_asset(parent["qa"]):
            raise ContentInvalid("占位图不能作父图")
    return {
        "file_id": file_id,
        "role": str(raw.get("role") or "gallery"),
        "qa": qa,
        "reviewer": raw.get("reviewer"),
        "parent_asset_id": parent_id,
        "region_ratio": ratio,
    }


def style_thread(conn: psycopg.Connection, product_id: uuid.UUID) -> dict:
    """R-11：给页面一个与当前档案匹配的 active 风格线程；档案一改即 stale。"""
    product = repo.get_product(conn, product_id)
    if product is None:
        raise ContentNotFound("商品不存在")
    return {
        "product_signature": _product_signature(product),
        "light": "自然光",
        "background": "浅色净底",
        "shot": "45 度俯拍",
        "palette": "米白 + 原木",
        "negative": "文字、水印、价格、绝对化用语",
        "state": rules.THREAD_ACTIVE,
    }


def create_set(
    conn: psycopg.Connection,
    *,
    product_id,
    store_id,
    copyright: str,
    copyright_note: str | None,
    assets: Sequence[Mapping],
    style_thread: Mapping | None = None,
) -> dict:
    product = repo.get_product(conn, _uuid(product_id, "product_id"))
    if product is None:
        raise ContentNotFound("商品不存在")
    rules.validate_copyright(copyright, copyright_note)
    if len(assets) < 2:
        raise ContentInvalid("至少 2 张通过 QA 的成品才能建组")
    prepared = [_validate_asset_input(conn, raw) for raw in assets]
    store = _uuid(store_id, "store_id", required=False)
    thread_id = None
    if style_thread:
        signature = _product_signature(product)
        if rules.thread_state(style_thread, signature) != rules.THREAD_ACTIVE:
            raise ContentInvalid("风格线程与商品档案不一致（stale），请先重绑")
        import json

        thread_id = json.dumps(dict(style_thread), ensure_ascii=False, sort_keys=True)
    set_id = repo.insert_set(
        conn,
        product_id=product["id"],
        store_id=store,
        status="qa",
        style_thread_id=thread_id,
        qa_passed_count=len(prepared),
        copyright=copyright,
        copyright_note=copyright_note,
    )
    for item in prepared:
        repo.insert_asset(
            conn,
            set_id=set_id,
            file_id=item["file_id"],
            role=item["role"],
            qa=item["qa"],
            parent_asset_id=item["parent_asset_id"],
            region_ratio=item["region_ratio"],
        )
    events.record(
        conn,
        name="content.set.created",
        aggregate_type="content_set",
        aggregate_id=set_id,
        store_id=store,
        payload={"product_id": str(product["id"]), "assets": len(prepared)},
    )
    return set_detail(conn, set_id)


def set_detail(conn: psycopg.Connection, set_id: uuid.UUID) -> dict:
    row = repo.get_set(conn, set_id)
    if row is None:
        raise ContentNotFound("图组不存在")
    assets = repo.list_assets(conn, set_id)
    return {
        **_serialize_set(row),
        "assets": [_serialize_asset(asset) for asset in assets],
    }


def list_sets(conn: psycopg.Connection) -> dict:
    rows = repo.list_sets(conn)
    return {"items": [_serialize_set(row) for row in rows], "total": len(rows)}


def _model_configured() -> bool:
    """B3 只登记生成请求；真实产物由 B9 模型网关回写，这里绝不伪造。"""
    return bool(os.environ.get("SHOPOPS_MODEL_KEY") or os.environ.get("ARK_API_KEY"))


def add_set_assets(
    conn: psycopg.Connection,
    *,
    set_id: uuid.UUID,
    version: int | None,
    actions: Sequence[Mapping],
) -> dict:
    row = repo.get_set(conn, set_id)
    if row is None:
        raise ContentNotFound("图组不存在")
    if row["status"] in ("handoff", "blocked"):
        raise ContentConflict("已交接或已阻断的图组不能再改")
    product = repo.get_product(conn, row["product_id"])
    if product is None:
        raise ContentNotFound("商品不存在")
    results: list[dict] = []
    for action in actions:
        kind = str(action.get("kind") or "attach")
        if kind == "attach":
            prepared = _validate_asset_input(conn, action, allow_set_id=set_id)
            asset_id = repo.insert_asset(
                conn,
                set_id=set_id,
                file_id=prepared["file_id"],
                role=prepared["role"],
                qa=prepared["qa"],
                parent_asset_id=prepared["parent_asset_id"],
                region_ratio=prepared["region_ratio"],
            )
            results.append({"kind": "attach", "asset_id": str(asset_id)})
        elif kind == "generate":
            base = str(action.get("base_fingerprint") or "").strip()
            if not base:
                raise ContentInvalid("生成必须指定底图指纹")
            thread = action.get("style_thread")
            if not thread:
                raise ContentInvalid("生成前必须绑定风格线程")
            signature = _product_signature(product)
            state = rules.thread_state(thread, signature)
            if state == rules.THREAD_STALE:
                raise ContentConflict("风格线程已 stale：商品档案已更新，请先重绑")
            if state == rules.THREAD_MISSING:
                raise ContentInvalid("生成前必须绑定风格线程")
            if repo.find_generation_by_base(conn, product["id"], base) is not None:
                raise ContentConflict("该底图已用过：同一底图只能进一次生成任务")
            params = {
                "base_fingerprint": base,
                "style_thread": dict(thread),
                "ratio": action.get("ratio"),
                "prompt": action.get("prompt"),
                "placeholder": True,
            }
            generation_id = repo.insert_generation(
                conn,
                product_id=product["id"],
                model=action.get("model"),
                seed=action.get("seed"),
                params=params,
                status="succeeded",
            )
            results.append(
                {
                    "kind": "generate",
                    "generation_id": str(generation_id),
                    "base_fingerprint": base,
                    "placeholder": True,
                    "model_configured": _model_configured(),
                    "reason": "未配置模型密钥：只出占位，不能 QA、不能进组"
                    if not _model_configured()
                    else "B3 只登记生成请求，真实产物由 B9 模型网关回写",
                }
            )
        else:
            raise ContentInvalid(f"不支持的动作：{kind}")

    assets = repo.list_assets(conn, set_id)
    passed = sum(
        1
        for asset in assets
        if rules.qa_passed(asset["qa"], (asset["qa"] or {}).get("reviewer"))
    )
    repo.update_set_status(
        conn, set_id, status="qa" if row["status"] != "handoff" else "handoff",
        qa_passed_count=passed,
    )
    events.record(
        conn,
        name="content.set.updated",
        aggregate_type="content_set",
        aggregate_id=set_id,
        store_id=row["store_id"],
        payload={"actions": len(actions), "qa_passed_count": passed},
    )
    return {**set_detail(conn, set_id), "results": results}


def _whitelist_open() -> bool:
    return os.environ.get("CONTENT_IMAGE_WHITELIST", "").lower() in ("1", "true", "yes")


def handoff_set(
    conn: psycopg.Connection,
    *,
    set_id: uuid.UUID,
    store_id,
    account_id,
) -> dict:
    row = repo.get_set(conn, set_id)
    if row is None:
        raise ContentNotFound("图组不存在")
    store = _uuid(store_id, "store_id", required=False)
    account = _uuid(account_id, "account_id")
    assets = repo.list_assets(conn, set_id)
    passed = sum(
        1
        for asset in assets
        if rules.qa_passed(asset["qa"], (asset["qa"] or {}).get("reviewer"))
    )
    has_store = False
    store_row = None
    if store is not None:
        store_row = repo.get_store(conn, store)
        has_store = store_row is not None and store_row["status"] == "enabled"
    decision = rules.handoff_conditions(
        asset_count=len(assets),
        passed_count=passed,
        copyright=row["copyright"],
        has_store=has_store,
        whitelist_open=_whitelist_open(),
    )
    if decision["blocking"]:
        raise ContentInvalid("；".join(item["label"] for item in decision["blocking"]))

    existing = repo.find_plan(conn, source_kind="set", source_id=set_id)
    if existing is not None:
        return {
            "already_handed_off": True,
            "plan_id": str(existing["id"]),
            "plan_no": existing["plan_no"],
            "local_status": existing["local_status"],
            "quota_unchanged": True,
            "conditions": decision["conditions"],
        }

    assert store is not None and store_row is not None
    plan_no = f"IMG-{datetime.now(timezone.utc):%Y%m%d}-{set_id.hex[:8].upper()}"
    plan_id = repo.insert_plan(
        conn,
        store_id=store,
        account_id=account,
        plan_no=plan_no,
        content_type="image",
        source_kind="set",
        source_id=set_id,
        channel=decision["channel"],
        country=store_row["country"],
        language=None,
    )
    repo.update_set_status(conn, set_id, status="handoff")
    events.record(
        conn,
        name="content.set.handed_off",
        aggregate_type="content_set",
        aggregate_id=set_id,
        store_id=store,
        payload={"plan_id": str(plan_id), "plan_no": plan_no, "channel": decision["channel"]},
    )
    return {
        "already_handed_off": False,
        "plan_id": str(plan_id),
        "plan_no": plan_no,
        "local_status": "draft",
        "channel": decision["channel"],
        "quota_unchanged": True,
        "conditions": decision["conditions"],
    }


# --------------------------------------------------------------------------
# 视频八段
# --------------------------------------------------------------------------
STAGE_LABELS = {
    "direction": "方向",
    "prompt": "提示词",
    "qc": "质检",
    "generate": "生成",
    "return": "回传",
    "diagnose": "诊断",
    "publish": "发布",
    "blocked": "阻断",
}


def _serialize_production(row: Mapping) -> dict:
    return {
        "id": str(row["id"]),
        "store_id": str(row["store_id"]),
        "product_id": str(row["product_id"]),
        "set_id": None if row["set_id"] is None else str(row["set_id"]),
        "stage": row["stage"],
        "stage_label": STAGE_LABELS.get(row["stage"], row["stage"]),
        "rework_count": row["rework_count"],
        "blocked_reason": row["blocked_reason"],
        "created_at": _iso(row["created_at"]),
    }


def create_production(
    conn: psycopg.Connection,
    *,
    store_id,
    product_id,
    set_id=None,
    audience: str | None = None,
    scene: str | None = None,
    selling_points: Sequence[str] | None = None,
    duration_sec=None,
    ratio: str | None = None,
) -> dict:
    store = _uuid(store_id, "store_id")
    store_row = repo.get_store(conn, store)
    if store_row is None:
        raise ContentNotFound("店铺不存在")
    if store_row["status"] != "enabled":
        raise ContentConflict("店铺已停用")
    product = repo.get_product(conn, _uuid(product_id, "product_id"))
    if product is None:
        raise ContentNotFound("商品不存在")
    set_ref = _uuid(set_id, "set_id", required=False)
    if set_ref is not None and repo.get_set(conn, set_ref) is None:
        raise ContentNotFound("图组不存在")
    if ratio is not None and ratio not in rules.ALLOWED_RATIOS:
        raise ContentInvalid("比例只能是 9:16 / 1:1 / 16:9")
    production_id = repo.insert_production(
        conn, store_id=store, product_id=product["id"], set_id=set_ref
    )
    repo.insert_production_event(
        conn,
        production_id=production_id,
        stage="direction",
        event="content.production.created",
        detail={
            "audience": audience,
            "scene": scene,
            "selling_points": list(selling_points or []),
            "duration_sec": None if duration_sec is None else str(duration_sec),
            "ratio": ratio,
        },
    )
    return production_detail(conn, production_id)


def production_detail(conn: psycopg.Connection, production_id: uuid.UUID) -> dict:
    row = repo.get_production(conn, production_id)
    if row is None:
        raise ContentNotFound("生产单不存在")
    return _serialize_production(row)


def list_productions(conn: psycopg.Connection, *, store_id, stage: str | None = None) -> dict:
    store = _uuid(store_id, "store_id")
    rows = repo.list_productions(conn, store, stage)
    return {"items": [_serialize_production(row) for row in rows], "total": len(rows)}


def _require_production(conn: psycopg.Connection, production_id: uuid.UUID) -> Mapping:
    row = repo.get_production(conn, production_id)
    if row is None:
        raise ContentNotFound("生产单不存在")
    return row


def _require_stage(row: Mapping, expected: str) -> None:
    if row["stage"] == "blocked":
        raise ContentConflict(row["blocked_reason"] or "生产单已阻断，需人工新建单重做")
    if row["stage"] != expected:
        raise ContentConflict(
            f"当前在「{STAGE_LABELS.get(row['stage'], row['stage'])}」段，"
            f"不能执行「{STAGE_LABELS.get(expected, expected)}」"
        )


def direction(conn: psycopg.Connection, production_id: uuid.UUID, *, direction_value: Mapping) -> dict:
    row = _require_production(conn, production_id)
    _require_stage(row, "direction")
    if not direction_value:
        raise ContentInvalid("三个方向必须选一个")
    repo.insert_production_event(
        conn,
        production_id=production_id,
        stage="direction",
        event="content.production.direction",
        detail={"direction": dict(direction_value)},
    )
    repo.update_production(conn, production_id, stage="prompt", rework_count=row["rework_count"])
    return production_detail(conn, production_id)


def prompt(conn: psycopg.Connection, production_id: uuid.UUID, *, text: str, reason: str | None) -> dict:
    row = _require_production(conn, production_id)
    _require_stage(row, "prompt")
    if not (text or "").strip():
        raise ContentInvalid("提示词不能为空")
    previous = repo.latest_production_event(conn, production_id, "content.production.prompt")
    version = 1 if previous is None else int((previous["detail"] or {}).get("version", 1)) + 1
    repo.insert_production_event(
        conn,
        production_id=production_id,
        stage="prompt",
        event="content.production.prompt",
        detail={"version": version, "text": text, "reason": reason},
    )
    repo.update_production(conn, production_id, stage="qc", rework_count=row["rework_count"])
    return production_detail(conn, production_id)


def qc(
    conn: psycopg.Connection, production_id: uuid.UUID, *, must_fix: Sequence[str], confirmed_by: str | None
) -> dict:
    row = _require_production(conn, production_id)
    _require_stage(row, "qc")
    if list(must_fix or []):
        raise ContentInvalid("must-fix 未清零，不能进生成")
    if not (confirmed_by or "").strip():
        raise ContentInvalid("质检确认人必填")
    repo.insert_production_event(
        conn,
        production_id=production_id,
        stage="qc",
        event="content.production.qc",
        detail={"must_fix": [], "confirmed_by": confirmed_by},
    )
    repo.update_production(conn, production_id, stage="generate", rework_count=row["rework_count"])
    return production_detail(conn, production_id)


def generate(
    conn: psycopg.Connection, production_id: uuid.UUID, *, external_link: str | None, points: int | None
) -> dict:
    row = _require_production(conn, production_id)
    _require_stage(row, "generate")
    repo.insert_production_event(
        conn,
        production_id=production_id,
        stage="generate",
        event="content.production.generate",
        detail={"external_link": external_link, "points": points, "model_configured": _model_configured()},
    )
    repo.update_production(conn, production_id, stage="return", rework_count=row["rework_count"])
    return production_detail(conn, production_id)


def _apply_failure(
    conn: psycopg.Connection,
    row: Mapping,
    *,
    stage: str,
    event: str,
    problems: list[str],
) -> dict:
    next_stage, next_count, reason = rules.rework_after_failure(row["rework_count"])
    repo.update_production(
        conn,
        row["id"],
        stage=next_stage,
        rework_count=next_count,
        blocked_reason=reason,
    )
    repo.insert_production_event(
        conn,
        production_id=row["id"],
        stage=next_stage,
        event=event,
        detail={"accepted": False, "problems": problems, "rework_count": next_count},
    )
    return {
        **production_detail(conn, row["id"]),
        "accepted": False,
        "problems": problems,
        "blocked": next_stage == "blocked",
    }


def return_video(
    conn: psycopg.Connection,
    production_id: uuid.UUID,
    *,
    duration_sec,
    width: int,
    height: int,
    ratio: str,
    watermark: str,
    file_id=None,
) -> dict:
    row = _require_production(conn, production_id)
    _require_stage(row, "return")
    created = repo.latest_production_event(conn, production_id, "content.production.created")
    expected = (created["detail"] or {}).get("duration_sec") if created else None
    problems = rules.video_return_problems(
        duration_sec=duration_sec,
        expected_sec=expected,
        width=int(width),
        height=int(height),
        ratio=ratio,
        watermark=watermark,
    )
    if problems:
        return _apply_failure(
            conn, row, stage="return", event="content.production.return", problems=problems
        )
    file_ref = _uuid(file_id, "file_id", required=False)
    if file_ref is not None and repo.get_file(conn, file_ref) is None:
        raise ContentInvalid("成片文件不存在")
    repo.insert_production_event(
        conn,
        production_id=production_id,
        stage="return",
        event="content.production.return",
        detail={
            "accepted": True,
            "duration_sec": str(duration_sec),
            "width": width,
            "height": height,
            "ratio": ratio,
            "watermark": watermark,
            "file_id": None if file_ref is None else str(file_ref),
        },
    )
    repo.update_production(conn, production_id, stage="diagnose", rework_count=row["rework_count"])
    return {**production_detail(conn, production_id), "accepted": True, "problems": []}


def diagnose(
    conn: psycopg.Connection,
    production_id: uuid.UUID,
    *,
    passed: bool,
    note: str | None,
) -> dict:
    row = _require_production(conn, production_id)
    _require_stage(row, "diagnose")
    if passed:
        repo.insert_production_event(
            conn,
            production_id=production_id,
            stage="diagnose",
            event="content.production.diagnose",
            detail={"passed": True, "note": note},
        )
        repo.update_production(
            conn, production_id, stage="publish", rework_count=row["rework_count"]
        )
        return {**production_detail(conn, production_id), "accepted": True, "problems": []}
    return _apply_failure(
        conn,
        row,
        stage="diagnose",
        event="content.production.diagnose",
        problems=[note or "诊断不通过"],
    )


def handoff_production(
    conn: psycopg.Connection,
    *,
    production_id: uuid.UUID,
    store_id,
    account_id,
) -> dict:
    row = _require_production(conn, production_id)
    _require_stage(row, "publish")
    store = _uuid(store_id, "store_id")
    account = _uuid(account_id, "account_id")
    store_row = repo.get_store(conn, store)
    if store_row is None or store_row["status"] != "enabled":
        raise ContentConflict("店铺不可用，不能交接")
    existing = repo.find_plan(conn, source_kind="production", source_id=production_id)
    if existing is not None:
        return {
            "already_handed_off": True,
            "plan_id": str(existing["id"]),
            "plan_no": existing["plan_no"],
            "quota_unchanged": True,
        }
    plan_no = f"VID-{datetime.now(timezone.utc):%Y%m%d}-{production_id.hex[:8].upper()}"
    plan_id = repo.insert_plan(
        conn,
        store_id=store,
        account_id=account,
        plan_no=plan_no,
        content_type="video",
        source_kind="production",
        source_id=production_id,
        channel=rules.HANDOFF_WHITELIST_OPEN if _whitelist_open() else rules.HANDOFF_WHITELIST_CLOSED,
        country=store_row["country"],
        language=None,
    )
    events.record(
        conn,
        name="content.video.handed_off",
        aggregate_type="content_production",
        aggregate_id=production_id,
        store_id=store,
        payload={"plan_id": str(plan_id), "plan_no": plan_no},
    )
    return {
        "already_handed_off": False,
        "plan_id": str(plan_id),
        "plan_no": plan_no,
        "quota_unchanged": True,
    }


def production_trace(conn: psycopg.Connection, production_id: uuid.UUID) -> dict:
    row = _require_production(conn, production_id)
    events_rows = repo.list_production_events(conn, production_id)
    return {
        **_serialize_production(row),
        "events": [
            {
                "id": str(item["id"]),
                "stage": item["stage"],
                "event": item["event"],
                "detail": item["detail"],
                "created_at": _iso(item["created_at"]),
            }
            for item in events_rows
        ],
    }
