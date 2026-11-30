"""W7 图文工作台业务层：选品 → 图组模板 → 生成 → 六项 QA → 入库 → 导出。

硬约束（契约）：
- 生成只走 core.llm.run("image.gen"/"image.edit")，不碰 SDK / URL；
- 每条提示词过 core.guard.check("image_prompt")，不过就地阻断并带 fix；
- 商品属性只从 products / product_fields 读，缺字段显式报缺，不许 AI 补；
- 每次生成写 asset_lineage（父图 / 模型 / prompt），每次写操作写 events；
- 演示数据一律 is_test=1，标题带【演示】。
"""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import Any

from config import settings
from core import db, events, guard, llm, workspace
from core.errors import BadRequest, NotFound

from . import media, phash, schema, templates

QA_CHECKS = (
    ("composition", "构图"),
    ("ratio_ok", "比例"),
    ("material_texture", "材质纹理"),
    ("text_correct", "文字正确"),
    ("no_extras", "无多余物"),
    ("no_watermark", "无水印/无侵权元素"),
)

CORE_FIELDS = ("dimension", "material", "weight")

DEMO_PRODUCTS: tuple[dict[str, Any], ...] = (
    {
        "source_ref": "G3-DEMO-001",
        "title": "【演示】可折叠收纳箱 72L（非真实商品）",
        "category_id": "home-storage",
        "cost_cny": "48.00",
        "weight_g": 1800,
        "dims_json": json.dumps({"length": 60, "width": 40, "height": 30, "unit": "cm"}, ensure_ascii=False),
        "fields": [
            ("dimension", "60 × 40 × 30 cm", "import", 0.92),
            ("material", "牛津布 + PP 中空板", "import", 0.90),
            ("weight", "1.8 kg", "import", 0.90),
            ("capacity", "72 L", "manual", 0.85),
            ("color", "深灰", "manual", 0.88),
            ("load", "50 kg 静压", "manual", 0.80),
            ("feature", "可折叠、侧开口、带防尘盖", "manual", 0.80),
        ],
    },
    {
        "source_ref": "G3-DEMO-002",
        "title": "【演示】车载无线吸尘器 120W（非真实商品，字段故意不全）",
        "category_id": "car-care",
        "cost_cny": "96.00",
        "weight_g": 620,
        "dims_json": "",
        "fields": [
            ("voltage", "12 V", "import", 0.90),
            ("power", "120 W", "import", 0.90),
            ("weight", "0.62 kg", "manual", 0.70),
            ("feature", "无刷电机、可拆滤芯", "manual", 0.70),
        ],
    },
)


# ---------------------------------------------------------------- 基础读取

def _ws() -> str:
    return workspace.resolve_workspace()


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _loads(text: str | None, fallback: Any = None):
    if not text:
        return fallback
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return fallback


def _fields(product_id: int, ws: str) -> dict[str, dict]:
    rows = db.query(
        "SELECT key, value, source, confidence, updated_at FROM product_fields "
        "WHERE workspace_id = ? AND product_id = ? ORDER BY id",
        (ws, int(product_id)),
    )
    return {row["key"]: row for row in rows}


def _product(product_id: int, ws: str) -> dict:
    row = db.query_one("SELECT * FROM products WHERE id = ? AND workspace_id = ?", (int(product_id), ws))
    if not row:
        raise NotFound(
            f"商品不存在：{product_id}",
            "先在「商品档案」里导入或种演示商品；跨工作区的商品读不到",
            code="E_M4_PRODUCT_NOT_FOUND",
        )
    return row


def _completeness(attrs: dict[str, dict]) -> int:
    present = sum(1 for key in CORE_FIELDS if key in attrs)
    return int(round(present / len(CORE_FIELDS) * 100))


def _gaps(attrs: dict[str, dict]) -> list[dict]:
    return [
        {"field": key, "label": templates.FIELD_LABELS.get(key, key)}
        for key in CORE_FIELDS if key not in attrs
    ]


def list_products(ws: str | None = None) -> list[dict]:
    ws = ws or _ws()
    schema.ensure()
    rows = db.query("SELECT * FROM products WHERE workspace_id = ? ORDER BY id", (ws,))
    out = []
    for row in rows:
        fields = _fields(row["id"], ws)
        attrs = templates.canonical_attrs(fields, row)
        out.append({
            "id": row["id"], "title": row["title"], "category_id": row["category_id"],
            "status": row["status"], "source_type": row["source_type"], "source_ref": row["source_ref"],
            "is_test": bool(row["is_test"]), "completeness": _completeness(attrs),
            "missing": _gaps(attrs), "fields_count": len(fields),
            "updated_at": row["updated_at"],
        })
    return out


def product_detail(product_id: int, ws: str | None = None) -> dict:
    ws = ws or _ws()
    schema.ensure()
    product = _product(product_id, ws)
    fields = _fields(product_id, ws)
    attrs = templates.canonical_attrs(fields, product)
    assets = list_assets(product_id, ws)
    return {
        "product": product,
        "fields": [
            {"key": key, "value": row["value"], "source": row["source"],
             "confidence": row["confidence"], "updated_at": row["updated_at"]}
            for key, row in fields.items()
        ],
        "attrs": attrs,
        "completeness": _completeness(attrs),
        "missing": _gaps(attrs),
        "assets": assets,
        "is_test": bool(product["is_test"]),
    }


# ---------------------------------------------------------------- 演示种子

def _ensure_demo_base(ws: str, actor: str) -> int | None:
    """给“替换式改图”准备一张有本地文件的父图。

    程序生成的灰阶底图，origin=manual、product_id 为空：它不是商品图、不是 AIGC，
    只用于证明“必须有本地父图才能局部替换”，不进任何上架图组。
    """
    existing = db.query_one(
        "SELECT id FROM media_assets WHERE workspace_id = ? AND kind = 'base' AND origin = 'manual' "
        "ORDER BY id LIMIT 1", (ws,)
    )
    if existing:
        return int(existing["id"])
    data = phash.demo_png(512, 512, "gradient")
    saved = media.save_bytes(
        workspace_id=ws, product_id=None, kind="base", filename="演示底图_512.png", data=data,
        origin="manual",
        license_note="程序生成的灰阶底图（非商品实拍、非AIGC）；仅作替换式改图父图，禁止上架",
        phash_value=None,
    )
    events.emit("m4.demo.base_created", "asset", saved["asset_id"],
                {"path": saved["path"], "note": "替换式改图父图"}, actor=actor, workspace_id=ws)
    return int(saved["asset_id"])


def seed_demo(ws: str | None = None, actor: str = "m4") -> dict:
    """只写 is_test=1 的演示商品；已存在就跳过（幂等）。"""
    ws = ws or _ws()
    schema.ensure()
    created, skipped = [], []
    for demo in DEMO_PRODUCTS:
        existing = db.query_one(
            "SELECT id FROM products WHERE workspace_id = ? AND source_ref = ?", (ws, demo["source_ref"])
        )
        if existing:
            skipped.append({"source_ref": demo["source_ref"], "product_id": existing["id"]})
            continue
        ts = db.now_iso()
        pid = db.execute(
            "INSERT INTO products (workspace_id, source_type, source_ref, title, category_id, cost_cny, weight_g, "
            "dims_json, status, is_test, created_at, updated_at) VALUES (?, 'manual', ?, ?, ?, ?, ?, ?, 'ready', 1, ?, ?)",
            (ws, demo["source_ref"], demo["title"], demo["category_id"], demo["cost_cny"],
             demo["weight_g"], demo["dims_json"], ts, ts),
        )
        for key, value, source, confidence in demo["fields"]:
            db.execute(
                "INSERT INTO product_fields (workspace_id, product_id, key, value, source, confidence, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (ws, pid, key, value, source, confidence, ts),
            )
        events.emit(
            "m4.demo.seeded", "product", pid,
            {"title": demo["title"], "fields": len(demo["fields"]), "is_test": 1},
            actor=actor, workspace_id=ws,
        )
        created.append({"product_id": pid, "title": demo["title"]})
    base_asset_id = _ensure_demo_base(ws, actor)
    return {"created": created, "skipped": skipped, "is_test": 1, "base_asset_id": base_asset_id,
            "note": "演示商品只用于联调，禁止把标题/价格/参数当成真实商品信息对外使用"}


# ---------------------------------------------------------------- 出图计划

def _attrs_for_guard(attrs: dict[str, dict], required: tuple[str, ...]) -> tuple[dict, dict]:
    values, sources = {}, {}
    for key in required:
        if key not in attrs:
            continue
        values[key] = attrs[key]["value"]
        sources[key] = {"source": attrs[key]["source"], "confidence": attrs[key]["confidence"]}
    return values, sources


def plan_group(product_id: int, platform: str = "1:1", template_keys: list[str] | None = None,
               ws: str | None = None, actor: str = "m4") -> dict:
    ws = ws or _ws()
    schema.ensure()
    try:
        platform = templates.normalize_platform(platform)
        width, height = templates.ratio_size(platform)
    except ValueError as exc:
        raise BadRequest(str(exc), "平台规格只能选 1:1 或 9:16", code="E_M4_PLATFORM") from exc

    product = _product(product_id, ws)
    fields = _fields(product_id, ws)
    attrs = templates.canonical_attrs(fields, product)
    wanted = template_keys or [t["key"] for t in templates.TEMPLATES]
    unknown = [k for k in wanted if k not in templates.TEMPLATE_BY_KEY]
    if unknown:
        raise BadRequest(f"未知模板：{unknown}", "模板只有 main/scene/detail/size/compare", code="E_M4_TEMPLATE")

    plans: list[dict] = []
    for key in wanted:
        template = templates.TEMPLATE_BY_KEY[key]
        gaps = templates.gaps_for(key, attrs)
        prompt = ""
        violations: list[dict] = []
        if not gaps:
            prompt = templates.build_prompt(key, product, attrs)
            prompt_gate = guard.check("image_prompt", {"prompt": prompt})
            violations = list(prompt_gate["violations"])
            for hit in templates.brand_hits(prompt):
                violations.append({
                    "code": "E_M4_BRAND_PROMPT",
                    "message": f"提示词命中品牌/他人 IP 词：{hit}",
                    "fix": "删掉品牌名与 IP 形象，改成通用描述；确需使用须提供授权并在回执申请新闸门类型",
                })
            values, sources = _attrs_for_guard(attrs, template["required"])
            if values:
                attr_gate = guard.check("product_attrs", {"product_id": product_id, "attrs": values, "sources": sources})
                violations.extend(attr_gate["violations"])

        status = "planned" if not gaps and not violations else "blocked"
        filename = templates.filename(product_id, key, platform)
        plan_id = db.execute(
            "INSERT INTO m4_image_plans (workspace_id, product_id, platform, template_key, seq, prompt, width, height, "
            "filename, required_json, gaps_json, guard_json, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ws, product_id, platform, key, template["seq"], prompt, width, height, filename,
             _dumps(template["required"]), _dumps(gaps), _dumps({"pass": not violations, "violations": violations}),
             status, db.now_iso()),
        )
        plans.append({
            "plan_id": plan_id, "template_key": key, "label": template["label"], "seq": template["seq"],
            "ratios": list(template["ratios"]), "required": list(template["required"]),
            "gaps": gaps, "prompt": prompt, "status": status, "filename": filename,
            "width": width, "height": height,
            "guard": {"pass": not violations, "violations": violations},
        })

    events.emit(
        "m4.plan.created", "product", product_id,
        {"platform": platform, "templates": wanted,
         "ready": sum(1 for p in plans if p["status"] == "planned"),
         "blocked": sum(1 for p in plans if p["status"] == "blocked")},
        actor=actor, workspace_id=ws,
    )
    return {"product": {"id": product["id"], "title": product["title"], "is_test": bool(product["is_test"])},
            "platform": platform, "plans": plans}


# ---------------------------------------------------------------- 生成

def _record_asset(ws: str, product_id: int, plan: dict, result: dict, filename: str) -> dict:
    data = result.get("data") or {}
    images = data.get("images") or []
    first = images[0] if images else {}
    model = str(result.get("model") or "unknown")
    mock = bool(result.get("mock") or data.get("_mock"))
    url = first.get("url") or ""
    saved = None
    status = "missing"
    note = ""

    if mock:
        asset_id = media.record_mock_asset(
            workspace_id=ws, product_id=product_id, kind="image", ref=f"image/gen/{filename}",
            license_note="演示模式占位：未生成真实图片，未落盘；配置 ARK_* 后重跑才会产生真文件",
            origin="generated",
        )
        status, note = "mock", "演示模式未落盘"
    elif url and not url.startswith("mock://"):
        fetched = media.fetch_bytes(url)
        if fetched:
            content, content_type = fetched
            ext = media.ext_from_url(url, content_type)
            name = Path(filename).with_suffix(ext).name
            saved = media.save_bytes(
                workspace_id=ws, product_id=product_id, kind="image", filename=name, data=content,
                origin="generated", license_note="模型生成（image.gen）；prompt 与父图见 asset_lineage",
                phash_value=phash.phash_bytes(content),
            )
            asset_id = saved["asset_id"]
            status, note = "generated", ""
        else:
            asset_id = media.record_mock_asset(
                workspace_id=ws, product_id=product_id, kind="image", ref=f"download-failed/{filename}",
                license_note="模型返回了图片地址但下载失败：按数据缺失处理，未落盘，不许当已生成",
                origin="generated",
            )
            status, note = "missing", "模型返回地址但下载失败（数据缺失）"
    else:
        asset_id = media.record_mock_asset(
            workspace_id=ws, product_id=product_id, kind="image", ref=f"no-url/{filename}",
            license_note="模型未返回可用图片地址：按数据缺失处理，未落盘",
            origin="generated",
        )
        status, note = "missing", "模型未返回图片地址（数据缺失）"

    db.execute(
        "INSERT INTO asset_lineage (workspace_id, asset_id, parent_asset_id, op, model, prompt, created_at) "
        "VALUES (?, ?, NULL, 'gen', ?, ?, ?)",
        (ws, asset_id, model, plan["prompt"], db.now_iso()),
    )
    return {"asset_id": asset_id, "status": status, "note": note, "model": model,
            "mock": mock, "path": (saved or {}).get("path", ""), "phash": (saved or {}).get("phash")}


def generate_group(product_id: int, platform: str = "1:1", template_keys: list[str] | None = None,
                   ws: str | None = None, actor: str = "m4") -> dict:
    ws = ws or _ws()
    plan = plan_group(product_id, platform, template_keys, ws, actor=actor)
    results = []
    mock_mode = settings.is_mock
    for item in plan["plans"]:
        if item["status"] != "planned":
            results.append({**item, "asset_id": None, "generated": False,
                            "blocked_reason": "缺字段或闸门未过，未提交生成"})
            continue
        payload = {"prompt": item["prompt"], "size": f'{item["width"]}x{item["height"]}', "n": 1,
                   "seed": 20261123 + item["seq"]}
        result = llm.run("image.gen", payload, workspace_id=ws, actor="m4")
        record = _record_asset(ws, product_id, item, result, item["filename"])
        db.execute(
            "UPDATE m4_image_plans SET status = ?, asset_id = ? WHERE id = ?",
            (record["status"], record["asset_id"], item["plan_id"]),
        )
        results.append({**item, **record, "generated": record["status"] in {"generated", "mock"}})

    asset_ids = [r["asset_id"] for r in results if r.get("asset_id")]
    blocked = [r for r in results if not r.get("generated")]
    if not asset_ids:
        violation_list = [v for r in results for v in (r.get("guard") or {}).get("violations", [])]
        return {"created": False, "platform": plan["platform"], "items": results, "violations": violation_list,
                "hint": "没有任何一张可生成：先补商品字段或改写提示词；不许绕过闸门"}

    disclosure = {
        "mode": "label",
        "text": "AI 生成的商品图（发布前须人工六项 QA 通过）",
        "placement": ["图角小字或平台 AIGC 标识"],
        "platform_flag": "AIGC",
    }
    title = f"图组 · {plan['product']['title']} · {plan['platform']}"
    script = {
        "ai_disclosure": disclosure,
        "platform": plan["platform"],
        "templates": [{"key": t["template_key"], "status": t.get("status")} for t in results],
        "blocked_count": len(blocked),
        "note": "演示模式" if mock_mode else "真实通道",
    }
    item_id = db.execute(
        "INSERT INTO content_items (workspace_id, product_id, type, title, script_json, storyboard_json, "
        "asset_ids_json, status, ai_disclosed) VALUES (?, ?, 'imagery', ?, ?, NULL, ?, 'draft', 1)",
        (ws, product_id, title, _dumps(script), _dumps(asset_ids)),
    )
    events.emit(
        "m4.group.generated", "content_item", item_id,
        {"product_id": product_id, "platform": plan["platform"], "assets": len(asset_ids),
         "mock": mock_mode, "blocked": len(blocked), "ai_disclosed": 1},
        actor=actor, workspace_id=ws,
    )
    return {"created": True, "content_item_id": item_id, "platform": plan["platform"],
            "items": results, "asset_ids": asset_ids, "mock": mock_mode,
            "ai_disclosure": disclosure, "violations": [v for r in results if (r.get("guard") or {}).get("violations") for v in r["guard"]["violations"]]}


# ---------------------------------------------------------------- QA 与入库

def _check_keys(checks: dict | None) -> dict[str, bool]:
    if not isinstance(checks, dict):
        raise BadRequest("QA 必须逐项勾选六项", "传 {checks:{composition:true,...},reviewer:'姓名'}", code="E_M4_QA_PAYLOAD")
    missing = [label for key, label in QA_CHECKS if key not in checks]
    if missing:
        raise BadRequest(f"QA 缺项：{'、'.join(missing)}", "六项一项都不能少；不许默认通过", code="E_M4_QA_MISSING")
    return {key: bool(checks.get(key)) for key, _ in QA_CHECKS}


def latest_qa(asset_id: int, ws: str) -> dict | None:
    row = db.query_one(
        "SELECT * FROM m4_image_qa WHERE workspace_id = ? AND asset_id = ? ORDER BY id DESC LIMIT 1",
        (ws, int(asset_id)),
    )
    if not row:
        return None
    for key, _label in QA_CHECKS:
        row[key] = bool(row.get(key))
    row["passed"] = bool(row.get("passed"))
    return row


def _group_for_asset(asset_id: int, ws: str) -> dict | None:
    rows = db.query(
        "SELECT * FROM content_items WHERE workspace_id = ? AND type = 'imagery' ORDER BY id DESC", (ws,)
    )
    for row in rows:
        ids = _loads(row.get("asset_ids_json"), []) or []
        if int(asset_id) in [int(i) for i in ids]:
            return row
    return None


def qa_asset(asset_id: int, checks: dict | None, reviewer: str, note: str = "",
             ws: str | None = None, actor: str = "m4") -> dict:
    ws = ws or _ws()
    schema.ensure()
    asset = media.asset_row(asset_id, ws)
    if not asset:
        raise NotFound(f"素材不存在：{asset_id}", "刷新素材列表；跨工作区的素材不能 QA", code="E_M4_ASSET_NOT_FOUND")
    values = _check_keys(checks)
    reviewer = (reviewer or "").strip()
    if not reviewer:
        raise BadRequest("QA 必须留复核人", "写真实姓名或工号，便于回查；不许匿名放行", code="E_M4_QA_REVIEWER")
    passed = all(values.values())
    qa_id = db.execute(
        "INSERT INTO m4_image_qa (workspace_id, asset_id, composition, ratio_ok, material_texture, text_correct, "
        "no_extras, no_watermark, passed, reviewer, note, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (ws, int(asset_id), *[1 if values[k] else 0 for k, _ in QA_CHECKS], 1 if passed else 0,
         reviewer, (note or "")[:500], db.now_iso()),
    )
    db.execute(
        "UPDATE m4_image_plans SET status = ? WHERE workspace_id = ? AND asset_id = ?",
        ("qa_pass" if passed else "qa_fail", ws, int(asset_id)),
    )

    group = _group_for_asset(asset_id, ws)
    group_status = None
    if group:
        ids = [int(i) for i in (_loads(group.get("asset_ids_json"), []) or [])]
        all_pass = bool(ids)
        for aid in ids:
            qa = latest_qa(aid, ws)
            if not qa or not qa["passed"]:
                all_pass = False
                break
        group_status = "ready" if all_pass else "draft"
        db.execute(
            "UPDATE content_items SET status = ? WHERE id = ? AND workspace_id = ?",
            (group_status, group["id"], ws),
        )

    events.emit(
        "m4.qa.passed" if passed else "m4.qa.failed", "asset", int(asset_id),
        {"qa_id": qa_id, "reviewer": reviewer, "checks": values, "note": (note or "")[:200],
         "content_item_id": group["id"] if group else None, "group_status": group_status},
        actor=actor, workspace_id=ws,
    )
    return {
        "qa_id": qa_id, "asset_id": int(asset_id), "passed": passed, "checks": values,
        "reviewer": reviewer, "content_item_id": group["id"] if group else None,
        "group_status": group_status,
        "violations": [] if passed else [{
            "code": "E_M4_QA_BLOCKED",
            "message": "六项 QA 未全部通过，素材不能入库、图组不能转 ready",
            "fix": "按未通过项重拍/重生成（如文字错就换尺寸图提示词），改完重新 QA；不许勾选放行",
        }],
    }


def list_assets(product_id: int | None = None, ws: str | None = None) -> list[dict]:
    ws = ws or _ws()
    schema.ensure()
    sql = ("SELECT a.id, a.product_id, a.kind, a.path, a.phash, a.origin, a.license_note, a.is_test, "
           "a.created_at, p.title AS product_title FROM media_assets a "
           "LEFT JOIN products p ON p.id = a.product_id AND p.workspace_id = a.workspace_id "
           "WHERE a.workspace_id = ?")
    params: list[Any] = [ws]
    if product_id is not None:
        sql += " AND a.product_id = ?"
        params.append(int(product_id))
    sql += " ORDER BY a.id DESC LIMIT 500"
    rows = db.query(sql, params)
    for row in rows:
        row["is_test"] = bool(row["is_test"])
        row["file_exists"] = bool(row["path"]) and Path(row["path"]).exists()
        qa = latest_qa(row["id"], ws)
        row["qa"] = qa
        row["qa_passed"] = bool(qa and qa["passed"])
    return rows


# ---------------------------------------------------------------- 图组列表与导出

def list_groups(ws: str | None = None) -> list[dict]:
    ws = ws or _ws()
    schema.ensure()
    rows = db.query(
        "SELECT c.*, p.title AS product_title FROM content_items c "
        "LEFT JOIN products p ON p.id = c.product_id AND p.workspace_id = c.workspace_id "
        "WHERE c.workspace_id = ? AND c.type = 'imagery' ORDER BY c.id DESC LIMIT 100",
        (ws,),
    )
    out = []
    for row in rows:
        ids = [int(i) for i in (_loads(row.get("asset_ids_json"), []) or [])]
        passed = sum(1 for i in ids if (latest_qa(i, ws) or {}).get("passed"))
        out.append({
            "content_item_id": row["id"], "product_id": row["product_id"], "title": row["title"],
            "product_title": row["product_title"], "status": row["status"],
            "ai_disclosed": bool(row["ai_disclosed"]), "assets": len(ids),
            "qa_passed": passed, "qa_rate": int(round(passed / len(ids) * 100)) if ids else 0,
            "script": _loads(row.get("script_json"), {}),
        })
    return out


def group_detail(content_item_id: int, ws: str | None = None) -> dict:
    ws = ws or _ws()
    schema.ensure()
    row = db.query_one(
        "SELECT * FROM content_items WHERE id = ? AND workspace_id = ? AND type = 'imagery'",
        (int(content_item_id), ws),
    )
    if not row:
        raise NotFound(f"图组不存在：{content_item_id}", "刷新图组列表；跨工作区的图组读不到", code="E_M4_GROUP_NOT_FOUND")
    ids = [int(i) for i in (_loads(row.get("asset_ids_json"), []) or [])]
    assets = []
    for aid in ids:
        asset = media.asset_row(aid, ws)
        if not asset:
            continue
        qa = latest_qa(aid, ws)
        plan = db.query_one(
            "SELECT * FROM m4_image_plans WHERE workspace_id = ? AND asset_id = ? ORDER BY id DESC LIMIT 1",
            (ws, aid),
        )
        assets.append({
            "asset": asset, "qa": qa, "plan": {
                "template_key": plan["template_key"], "filename": plan["filename"], "platform": plan["platform"],
            } if plan else None,
        })
    return {"content_item": row, "assets": assets, "script": _loads(row.get("script_json"), {})}


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    text = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def _write_csv(path: Path, columns: list[tuple[str, str]], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([header for header, _ in columns])
        for row in rows:
            writer.writerow([_csv_cell(row.get(key, "")) for _, key in columns])


def export_group(content_item_id: int, ws: str | None = None, actor: str = "m4") -> dict:
    ws = ws or _ws()
    detail = group_detail(content_item_id, ws)
    product_id = detail["content_item"]["product_id"]
    platform = detail["script"].get("platform") or "1:1"
    out_dir = settings.EXPORT_DIR / str(product_id)
    out_dir.mkdir(parents=True, exist_ok=True)

    rows, copied, missing = [], [], []
    for idx, entry in enumerate(detail["assets"], start=1):
        asset, qa, plan = entry["asset"], entry["qa"], entry["plan"] or {}
        path = Path(asset["path"])
        exists = path.exists() and path.is_file()
        target_name = plan.get("filename") or f"p{product_id:03d}_{idx:02d}.png"
        if exists:
            shutil.copy2(path, out_dir / target_name)
            copied.append(target_name)
        else:
            missing.append(asset["path"])
        rows.append({
            "seq": idx, "template": plan.get("template_key") or "-", "filename": target_name,
            "platform": platform, "asset_id": asset["id"], "local_file": "是" if exists else "否（数据缺失）",
            "qa_passed": "是" if (qa or {}).get("passed") else "否", "origin": asset["origin"],
            "phash": asset["phash"] or "",
        })

    list_name = f"图组清单_p{product_id}.csv"
    prompt_name = f"提示词书_p{product_id}.csv"
    _write_csv(out_dir / list_name, [
        ("序号", "seq"), ("模板", "template"), ("文件", "filename"), ("规格", "platform"),
        ("资产ID", "asset_id"), ("已落盘", "local_file"), ("QA通过", "qa_passed"),
        ("来源", "origin"), ("pHash", "phash"),
    ], rows)

    plans = db.query(
        "SELECT * FROM m4_image_plans WHERE workspace_id = ? AND product_id = ? AND platform = ? "
        "ORDER BY seq, id DESC", (ws, product_id, platform),
    )
    seen, prompt_rows = set(), []
    for plan in plans:
        if plan["template_key"] in seen:
            continue
        seen.add(plan["template_key"])
        gate = _loads(plan["guard_json"], {}) or {}
        prompt_rows.append({
            "seq": plan["seq"], "template": plan["template_key"], "status": plan["status"],
            "required": "、".join(_loads(plan["required_json"], []) or []),
            "gaps": "、".join(g["label"] for g in (_loads(plan["gaps_json"], []) or [])),
            "guard_pass": "是" if gate.get("pass") else "否",
            "violations": "；".join(v["code"] for v in gate.get("violations", [])),
            "prompt": plan["prompt"] or "（未生成：缺字段或闸门未过）",
        })
    _write_csv(out_dir / prompt_name, [
        ("序号", "seq"), ("模板", "template"), ("状态", "status"), ("必填字段", "required"),
        ("缺字段", "gaps"), ("闸门通过", "guard_pass"), ("拦截码", "violations"), ("提示词", "prompt"),
    ], prompt_rows)

    events.emit(
        "m4.export.group", "content_item", content_item_id,
        {"product_id": product_id, "dir": str(out_dir), "copied": len(copied), "missing": len(missing)},
        actor=actor, workspace_id=ws,
    )
    return {"dir": str(out_dir), "list_csv": str(out_dir / list_name), "prompt_csv": str(out_dir / prompt_name),
            "copied": copied, "missing": missing,
            "note": "演示模式没有真实图片文件：清单照出，图片位标“数据缺失”，不拿占位图冒充成品"}


# ---------------------------------------------------------------- 替换式改图

STRICT_BANNED = ("重新设计", "整体风格", "重绘整张", "redesign", "restyle", "whole image", "repaint all")


def edit_asset(parent_asset_id: int, region: str, prompt: str, ws: str | None = None,
               actor: str = "m4") -> dict:
    ws = ws or _ws()
    schema.ensure()
    parent = media.asset_row(parent_asset_id, ws)
    if not parent:
        raise NotFound(f"父图不存在：{parent_asset_id}", "先上传或生成一张有本地文件的父图", code="E_M4_ASSET_NOT_FOUND")
    parent_path = Path(parent["path"] or "")
    if parent["path"].startswith("mock://") or not parent_path.exists():
        raise BadRequest(
            "父图没有本地文件，做不了替换式改图",
            "演示模式生成的图是占位记录；先上传一张真实父图，或配好模型通道后重生成",
            code="E_M4_NO_PARENT_FILE",
        )
    region = (region or "").strip()
    if len(region) < 2:
        raise BadRequest("替换式改图必须指定区域", "写清只改哪一块，例如“只替换背景为浅灰”“只替换右下角标签文字”", code="E_M4_REGION")
    low = (prompt or "").lower()
    if any(word.lower() in low for word in STRICT_BANNED):
        raise BadRequest(
            "提示词要求整体重绘，违反“严格替换式”",
            "只描述要改的那块区域，其余像素/构图/比例/材质必须保持不变",
            code="E_M4_NOT_STRICT",
        )

    strict_prompt = (
        f"Strict local replacement: modify only the region '{region}'. Keep every other pixel, the composition, "
        f"the aspect ratio, and the material texture exactly unchanged. {prompt}"
    )
    gate = guard.check("image_prompt", {"prompt": strict_prompt})
    if not gate["pass"]:
        return {"pass": False, "violations": gate["violations"], "generated": False}

    image_data = media.data_url(parent_path)
    if not image_data:
        raise BadRequest("父图读取失败", "确认文件还在 data/media 下", code="E_M4_PARENT_UNREADABLE")
    result = llm.run("image.edit", {"prompt": strict_prompt, "images": [image_data]}, workspace_id=ws, actor="m4")
    data = result.get("data") or {}
    mock = bool(result.get("mock") or data.get("_mock"))
    status = "mock" if mock else "generated"
    url = ((data.get("images") or [{}])[0] or {}).get("url") or ""
    saved = None
    if not mock and url:
        fetched = media.fetch_bytes(url)
        if fetched:
            content, ctype = fetched
            ext = media.ext_from_url(url, ctype)
            saved = media.save_bytes(
                workspace_id=ws, product_id=parent["product_id"], kind="image",
                filename=f"edit_{parent_asset_id}_{region[:12]}{ext}", data=content,
                origin="generated", license_note="替换式改图（image.edit）：仅改指定区域，父图见 asset_lineage",
                phash_value=phash.phash_bytes(content),
            )
            asset_id = saved["asset_id"]
        else:
            status = "missing"
    if saved is None:
        asset_id = media.record_mock_asset(
            workspace_id=ws, product_id=parent["product_id"], kind="image",
            ref=f"image/edit/{parent_asset_id}", origin="generated",
            license_note="演示模式/下载失败：未落盘，不能作为交付图",
        )
    db.execute(
        "INSERT INTO asset_lineage (workspace_id, asset_id, parent_asset_id, op, model, prompt, created_at) "
        "VALUES (?, ?, ?, 'replace', ?, ?, ?)",
        (ws, asset_id, int(parent_asset_id), str(result.get("model") or "mock"), strict_prompt, db.now_iso()),
    )
    events.emit(
        "m4.asset.edited", "asset", asset_id,
        {"parent_asset_id": int(parent_asset_id), "region": region, "status": status,
         "model": result.get("model"), "mock": mock},
        actor=actor, workspace_id=ws,
    )
    return {"pass": True, "generated": status in {"generated", "mock"}, "status": status,
            "asset_id": asset_id, "parent_asset_id": int(parent_asset_id),
            "path": (saved or {}).get("path", ""), "strict_prompt": strict_prompt,
            "violations": []}


def overview(ws: str | None = None) -> dict:
    ws = ws or _ws()
    schema.ensure()
    products = list_products(ws)
    groups = list_groups(ws)
    assets = list_assets(None, ws)
    planned = {
        int(row["asset_id"]) for row in db.query(
            "SELECT asset_id FROM m4_image_plans WHERE workspace_id = ? AND asset_id IS NOT NULL", (ws,)
        )
    }
    qa_rated = [a for a in assets if int(a["id"]) in planned]
    passed = sum(1 for a in qa_rated if a["qa_passed"])
    return {
        "workspace_id": ws,
        "products": len(products), "test_products": sum(1 for p in products if p["is_test"]),
        "gaps_products": sum(1 for p in products if p["missing"]),
        "groups": len(groups), "ready_groups": sum(1 for g in groups if g["status"] == "ready"),
        "assets": len(assets), "w7_assets": len(qa_rated), "qa_passed": passed,
        "qa_rate": int(round(passed / len(qa_rated) * 100)) if qa_rated else 0,
        "templates": templates.describe(), "qa_checks": [{"key": k, "label": v} for k, v in QA_CHECKS],
        "mock": settings.is_mock,
        "next_step": "先种演示商品 → 选品出 5 张图 → 逐张六项 QA → 导出到 exports/<product_id>/",
    }
