"""B2B 生成、双闸门与版本失效。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

import psycopg

from app.core import events
from app.domains.listing.domain import prechecks, rules
from app.domains.listing.infrastructure import repo


class ListingNotFound(LookupError):
    pass


class ListingInvalid(ValueError):
    pass


class ListingConflict(RuntimeError):
    pass


def _value(evidence: Mapping, key: str) -> str | None:
    row = evidence.get(key)
    if row is None or row["is_missing"] or row["value_raw"] is None:
        return None
    return str(row["value_raw"])


def _dims(value: str | None) -> dict:
    if value is None:
        return {"length": 0, "width": 0, "height": 0}
    parts = [part.strip() for part in value.replace("×", "x").split("x")]
    numbers = []
    for part in parts[:3]:
        try:
            numbers.append(int(Decimal(part)))
        except (InvalidOperation, ValueError):
            numbers.append(0)
    while len(numbers) < 3:
        numbers.append(0)
    return {"length": numbers[0], "width": numbers[1], "height": numbers[2]}


def _attributes(evidence: Mapping) -> dict:
    attrs: dict[str, dict] = {}
    for key, row in evidence.items():
        if row["is_missing"] or row["value_raw"] is None:
            continue
        attrs[key] = {
            "value": str(row["value_raw"]),
            "source": row["source_type"],
            "confidence": None if row["confidence"] is None else float(row["confidence"]),
        }
    return attrs


def build_payload(
    conn: psycopg.Connection,
    product: Mapping,
    store: Mapping,
) -> dict:
    evidence = repo.latest_evidence(conn, product["id"])
    category = repo.get_category(conn, product["category_id"])
    variants = repo.list_variants(conn, product["id"])
    language = rules.country_language(store["country"])
    color = _value(evidence, "color")
    material = _value(evidence, "material")
    title = rules.build_title(str(product["title"]), color, material)
    main_image = _value(evidence, "main_image")
    price = repo.market_price(conn, product["id"])
    price_cents = None
    if price is not None:
        price_cents = int(Decimal(str(price)) * 100)
    stock = sum(int(variant["stock"] or 0) for variant in variants)
    attributes = _attributes(evidence)
    description = _value(evidence, "description") or ""
    bullets = _value(evidence, "sell_points")
    bullet_list = [item.strip() for item in bullets.split("|") if item.strip()] if bullets else []
    keywords = _value(evidence, "keywords") or ""
    payload = {
        "title": title,
        "description": description,
        "bullets": bullet_list,
        "keywords": keywords,
        "brand": _value(evidence, "brand"),
        "images": [{"width": 800, "height": 800}] if main_image else [],
        "attributes": attributes,
        "skus": [
            {
                "sku": variant["merchant_sku"] or "",
                "variant": variant["variant_name"] or "",
            }
            for variant in variants
        ],
        "package": {
            "weight_g": _value(evidence, "package_weight_g") or _value(evidence, "weight_g"),
            "dimensions": _dims(_value(evidence, "dimensions")),
        },
        "compliance": {"dangerous": False, "battery": False, "carcinogen": False, "declaration": False},
        "platform_errors": [],
        "scheduled_at": None,
        "category_required": [] if category is None else list(category["required_fields"]),
        "category_leaf": None if category is None else category["path"],
        "category_verified": False,
        "language": language,
        "price_cents": price_cents,
        "stock": stock,
    }
    violations = rules.copy_gate(
        " ".join([title, description, *bullet_list]), language
    ) + rules.attribute_gate(attributes)
    payload["gate_violations"] = violations
    return payload


def create_listing(
    conn: psycopg.Connection, *, store_id: uuid.UUID, product_id: uuid.UUID
) -> tuple[Mapping, bool]:
    store = repo.get_store(conn, store_id)
    if store is None:
        raise ListingNotFound("店铺不存在")
    if store["status"] != "enabled":
        raise ListingConflict("店铺已停用")
    if rules.country_language(store["country"]) is None:
        raise ListingInvalid("国家映射缺失，不能生成 Listing")
    product = repo.get_product(conn, product_id)
    if product is None:
        raise ListingNotFound("商品不存在")
    existing = repo.get_by_store_product(conn, store_id, product_id)
    if existing is not None:
        return existing, True
    payload = build_payload(conn, product, store)
    listing_id = repo.insert_listing(
        conn,
        store_id=store_id,
        product_id=product_id,
        title=payload["title"],
        status="draft",
        version=1,
        category_leaf=payload.get("category_leaf"),
        price=payload["price_cents"],
        currency="USD",
        language=payload["language"],
        payload=payload,
    )
    events.record(
        conn,
        name="listing.created",
        aggregate_type="listing",
        aggregate_id=listing_id,
        store_id=store_id,
        payload={"product_id": str(product_id), "gate_violations": len(payload["gate_violations"])},
    )
    return repo.get_listing(conn, listing_id), False


PATCH_KEYS = {
    "title", "description", "bullets", "keywords", "brand", "images",
    "attributes", "skus", "package", "compliance", "platform_errors",
    "scheduled_at", "category_verified", "category_required",
    "price_cents", "stock", "language", "category_leaf",
}


def patch_listing(
    conn: psycopg.Connection,
    *,
    listing_id: uuid.UUID,
    version: int,
    changes: Mapping,
) -> Mapping:
    listing = repo.get_listing(conn, listing_id)
    if listing is None:
        raise ListingNotFound("Listing 不存在")
    if listing["status"] not in ("draft", "prechecked", "ready"):
        raise ListingConflict("当前状态不允许修改")
    if version != listing["version"]:
        raise ListingConflict("版本冲突，请刷新后重试")
    payload = dict(listing["source_snapshot"] or {})
    unknown = set(changes) - PATCH_KEYS
    if unknown:
        raise ListingInvalid(f"不支持的字段：{', '.join(sorted(unknown))}")
    payload.update({key: value for key, value in changes.items() if value is not None})
    title = str(payload.get("title") or listing["title"])
    category_leaf = payload.get("category_leaf")
    price = payload.get("price_cents")
    language = payload.get("language") or listing["language"]
    repo.update_listing(
        conn,
        listing_id,
        title=title,
        status="draft",
        version=listing["version"] + 1,
        payload=payload,
    )
    if category_leaf is not None or price is not None or language is not None:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE lst_listings
                SET category_leaf = COALESCE(%s, category_leaf),
                    price = COALESCE(%s, price),
                    language = COALESCE(%s, language)
                WHERE id = %s
                """,
                (category_leaf, price, language, listing_id),
            )
    events.record(
        conn,
        name="listing.updated",
        aggregate_type="listing",
        aggregate_id=listing_id,
        store_id=listing["store_id"],
        payload={"from_version": listing["version"], "to_version": listing["version"] + 1},
    )
    updated = repo.get_listing(conn, listing_id)
    assert updated is not None
    return updated


def run_precheck(conn: psycopg.Connection, listing_id: uuid.UUID) -> dict:
    listing = repo.get_listing(conn, listing_id)
    if listing is None:
        raise ListingNotFound("Listing 不存在")
    payload = dict(listing["source_snapshot"] or {})
    ctx = {
        "title": payload.get("title") or listing["title"],
        "language": payload.get("language") or listing["language"],
        "description": payload.get("description"),
        "bullets": payload.get("bullets"),
        "keywords": payload.get("keywords"),
        "images": payload.get("images"),
        "attributes": payload.get("attributes"),
        "category_required": payload.get("category_required"),
        "category_leaf": listing["category_leaf"] or payload.get("category_leaf"),
        "category_verified": payload.get("category_verified"),
        "brand": payload.get("brand"),
        "price_cents": payload.get("price_cents") or listing["price"],
        "stock": payload.get("stock"),
        "skus": payload.get("skus"),
        "package": payload.get("package"),
        "compliance": payload.get("compliance"),
        "platform_errors": payload.get("platform_errors"),
        "scheduled_at": _parse_time(payload.get("scheduled_at")),
    }
    result = prechecks.run_prechecks(ctx)
    gate_violations = rules.copy_gate(
        " ".join(
            [
                str(ctx.get("title") or ""),
                str(ctx.get("description") or ""),
                *[str(item) for item in (ctx.get("bullets") or [])],
            ]
        ),
        ctx.get("language"),
    ) + rules.attribute_gate(ctx.get("attributes") or {})
    passed = result.ready_allowed and not gate_violations
    repo.upsert_precheck(
        conn,
        target_id=listing_id,
        version=listing["version"],
        items=[item.__dict__ for item in result.items],
        passed=passed,
    )
    summary = result.as_dict()
    summary["gate_violations"] = gate_violations
    summary["passed"] = passed
    payload["last_precheck"] = {
        "version": listing["version"],
        "total": summary["total"],
        "hard_fail": summary["hard_fail"],
        "reminders": summary["reminders"],
        "passed": passed,
        "gate_violations": gate_violations,
        "items": summary["items"],
    }
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE lst_listings SET source_snapshot = %s::jsonb WHERE id = %s",
            (json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str), listing_id),
        )
    events.record(
        conn,
        name="listing.prechecked",
        aggregate_type="listing",
        aggregate_id=listing_id,
        store_id=listing["store_id"],
        payload={"version": listing["version"], "hard_fail": result.hard_fail},
    )
    return {**summary, "version": listing["version"]}


def _parse_time(value):
    if value is None or isinstance(value, str):
        return None
    return value


def ready_listing(conn: psycopg.Connection, listing_id: uuid.UUID, version: int) -> Mapping:
    listing = repo.get_listing(conn, listing_id)
    if listing is None:
        raise ListingNotFound("Listing 不存在")
    if version != listing["version"]:
        raise ListingConflict("版本冲突：旧预检结果不能用于放行")
    precheck = repo.get_precheck(conn, listing_id, listing["version"])
    if precheck is None:
        raise ListingConflict("当前版本尚未预检")
    summary = precheck["items"]
    hard_fail = 0
    if isinstance(summary, list):
        hard_fail = sum(1 for item in summary if item.get("hard") and not item.get("passed"))
    if hard_fail > 0:
        raise ListingInvalid(f"预检仍有 {hard_fail} 项硬错，不能放行")
    if not precheck["passed"]:
        raise ListingInvalid("预检未通过（含二次文案/属性闸门），不能放行")
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE lst_listings SET status = 'ready' WHERE id = %s", (listing_id,)
        )
    events.record(
        conn,
        name="listing.ready",
        aggregate_type="listing",
        aggregate_id=listing_id,
        store_id=listing["store_id"],
        payload={"version": version},
    )
    updated = repo.get_listing(conn, listing_id)
    assert updated is not None
    return updated
