"""P4 视频生产线：八段状态机、方向三选、提示词版本、QC、生成卡、回传校验、诊断。

约束：
- 每次推进必须有出段证据；非法跳段返回 E_STATE。
- 回传必须用 ffprobe + 首帧抽取 + 水印人工确认；任何一项不过，停在本段并写 blocked_reason。
- 没有真实生成视频时，生产单停在 generate/return，不伪造 MP4。
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from config import settings
from core import db, events, guard
from core.errors import AppError, BadRequest, NotFound
from core.workspace import current_workspace

from . import schema

STAGES = ("brief", "direction", "prompt", "qc", "generate", "return", "review", "publish", "done")
STAGE_LABELS = {
    "brief": "需求单", "direction": "方向", "prompt": "提示词", "qc": "质检",
    "generate": "生成", "return": "回传", "review": "诊断", "publish": "待发布", "done": "已完成",
}
OWNER = {
    "brief": "人", "direction": "AI 出 · 人定", "prompt": "AI 出 · 人改", "qc": "机器查 · 人确认",
    "generate": "人（外部执行）", "return": "人", "review": "AI 诊断 · 人判定", "publish": "人", "done": "—",
}
VIDEO_DIR = Path(settings.DATA_DIR) / "media" / "videos"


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


def _ratio(width: int, height: int) -> str:
    g = math.gcd(width, height)
    return f"{width // g}:{height // g}"


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _event(ws: str, production_id: int, event_type: str, before: str | None, after: str | None,
           payload: dict | None = None, actor: str = "system") -> None:
    db.execute(
        "INSERT INTO production_events (workspace_id, production_id, event_type, from_stage, to_stage, "
        "payload_json, actor, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (ws, production_id, event_type, before, after, _dump(payload or {}), actor, _now()),
    )
    events.emit(event_type, "production", production_id,
                {"from": before, "to": after, **(payload or {})}, actor=actor, workspace_id=ws)


def _product(ws: str, product_id: int) -> dict:
    row = db.query_one("SELECT * FROM products WHERE workspace_id=? AND id=?", (ws, product_id))
    if not row:
        raise NotFound("商品不存在", "从商品档案选一个 ready 商品", code="E_PRODUCT_NOT_FOUND")
    if row.get("status") not in ("ready", "locked"):
        raise BadRequest("商品还没到 ready", "先完成商品档案并锁定图片，再建生产单", code="E_PRODUCT_NOT_READY")
    return row


def _assets(ws: str, product_id: int) -> list[dict]:
    if db.query_one("SELECT name FROM sqlite_master WHERE type='table' AND name='product_images'"):
        rows = db.query(
            "SELECT local_path AS path, sha256, 'product_image' AS origin FROM product_images "
            "WHERE workspace_id=? AND product_id=? ORDER BY sort, id LIMIT 8", (ws, product_id)
        )
        if rows:
            return [r for r in rows if r.get("path") and Path(r["path"]).exists()]
    rows = db.query(
        "SELECT path, phash, origin FROM media_assets WHERE workspace_id=? AND product_id=? ORDER BY id LIMIT 8",
        (ws, product_id),
    )
    return [r for r in rows if r.get("path") and Path(r["path"]).exists()]


def _prod_code(ws: str) -> str:
    day = datetime.now().astimezone().strftime("%Y%m%d")
    n = int((db.query_one(
        "SELECT COUNT(*) AS n FROM productions WHERE workspace_id=? AND production_code LIKE ?",
        (ws, f"PROD-{day}-%"),
    ) or {}).get("n") or 0) + 1
    return f"PROD-{day}-{n:03d}"


def _get(ws: str, production_id: int) -> dict:
    row = db.query_one(
        "SELECT p.*, pr.title AS product_title, pr.source_ref AS product_source_ref, pr.category_id AS product_category "
        "FROM productions p LEFT JOIN products pr ON pr.id=p.product_id "
        "WHERE p.workspace_id=? AND p.id=?", (ws, production_id)
    )
    if not row:
        raise NotFound("生产单不存在", "从视频生产线列表取 id", code="E_PRODUCTION_NOT_FOUND")
    return row


def _advance(ws: str, prod: dict, to_stage: str, event_type: str, payload: dict | None = None,
             actor: str = "system", prompt_id: int | None = None, video_id: int | None = None) -> dict:
    before = prod["stage"]
    if before == to_stage:
        return prod
    if to_stage not in STAGES:
        raise AppError("目标阶段不合法", f"只能是 {'/'.join(STAGES)}", code="E_STATE", http_status=409)
    db.execute(
        "UPDATE productions SET stage=?, prompt_id=COALESCE(?, prompt_id), video_id=COALESCE(?, video_id), "
        "blocked_reason=NULL, owner=?, next_action=?, updated_at=? WHERE id=?",
        (to_stage, prompt_id, video_id, OWNER.get(to_stage), _next_action(to_stage), _now(), prod["id"]),
    )
    _event(ws, prod["id"], event_type, before, to_stage, payload, actor)
    return _get(ws, prod["id"])


def _next_action(stage: str) -> str:
    return {
        "brief": "补目标/受众/场景/预算",
        "direction": "从 3 个方向里勾选",
        "prompt": "写/改 prompt 并跑质检",
        "qc": "确认 must-fix=0",
        "generate": "提交外部生成任务卡",
        "return": "回传 MP4 并校验",
        "review": "逐条诊断并判定",
        "publish": "进入发布台排期",
        "done": "收尾",
    }.get(stage, "看证据抽屉")


def create_production(ws: str, payload: dict, actor: str = "api") -> dict:
    schema.ensure()
    product_id = int(payload.get("product_id") or 0)
    product = _product(ws, product_id)
    brief = payload.get("brief") or {}
    if not isinstance(brief, dict):
        raise BadRequest("brief 必须是对象", "brief={audience,scene,selling_point,constraints,duration_s,ratio,budget_points}",
                         code="E_BRIEF")
    spec = {
        "audience": brief.get("audience") or "US TikTok shopper",
        "scene": brief.get("scene") or product.get("category_id") or "home",
        "selling_point": brief.get("selling_point") or "show only product facts from the product file",
        "constraints": brief.get("constraints") or ["no invented specs", "AI disclosure required"],
        "duration_s": float(brief.get("duration_s") or 33),
        "ratio": brief.get("ratio") or "9:16",
        "budget_points": int(brief.get("budget_points") or 60),
        "reference_cases": brief.get("reference_cases") or [],
        "batch_id": payload.get("batch_id") or f"BATCH-{datetime.now().astimezone().strftime('%Y%m%d')}",
    }
    code = _prod_code(ws)
    now = _now()
    db.execute(
        "INSERT INTO productions (workspace_id, production_code, product_id, batch_id, title, stage, status, "
        "selected_direction_id, prompt_id, video_id, spec_json, blocked_reason, owner, next_action, created_at, updated_at, is_test) "
        "VALUES (?,?,?,?,?, 'direction', 'active', NULL, NULL, NULL, ?, NULL, ?, ?, ?, ?, 1)",
        (ws, code, product_id, spec["batch_id"], f"{product['title']} · 33s", _dump(spec),
         OWNER["direction"], _next_action("direction"), now, now),
    )
    prod = _get(ws, int(db.query_one("SELECT last_insert_rowid() AS id")["id"]))
    _event(ws, prod["id"], "production.created", "brief", "direction",
           {"product_id": product_id, "spec": spec, "is_test": 1}, actor)
    # 3 个方向同时生成，实质差异在钩子/结构/场景三项中至少两项。
    directions = [
        ("problem_reveal", "问题先出现，商品后入画",
         f"先让观众看到 {product.get('category_id') or '空间'} 的真实乱点，再让商品进入同一画面。",
         "POV: the corner you keep avoiding", ["0-3s 乱点", "3-10s 商品入画", "10-25s 一次收纳", "25-33s 商品卡"],
         "用可见的前后空间变化证明整理动作，不保证容量数字", "单人、自然光、台面", "手持近景，硬切", 0.78,
         "低制作门槛，适合先测开场留存"),
        ("one_take_demo", "一镜到底，不做花活",
         "不切镜，只用一个连续动作展示产品被使用；音效和口播压到最低。",
         "One unbroken shot: pick up, place, done", ["0-3s 手入画", "3-20s 连续放置", "20-33s 定格+商品卡"],
         "展示真实动作，不补不存在的功能", "单手操作、固定机位", "俯拍 45°，无转场", 0.71,
         "方便判断商品本身的视觉吸引力"),
        ("checklist_proof", "三条检查项，先教后卖",
         "用三条可核对的检查项替代形容词；每条只讲商品档案里有的字段或‘看尺寸表’。",
         "Three checks before you buy a storage bin", ["0-3s 三条清单", "3-15s 逐条演示", "15-30s 收束"],
         "不写具体容量/承重，缺参数就让观众看详情页", "手写清单、桌面", "俯拍 + 清单特写", 0.66,
         "适合建立可信度，但节奏偏慢"),
    ]
    for key, title, concept, hook, story, value, casting, style, score, rationale in directions:
        db.execute(
            "INSERT INTO production_directions (workspace_id, production_id, direction_key, title, concept, hook, "
            "story_json, product_value, casting, style, refs_json, risk_json, rationale, score, selected, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?)",
            (ws, prod["id"], key, title, concept, hook, _dump(story), value, casting, style,
             _dump(spec.get("reference_cases") or []), _dump(["不编参数", "不伪造买家", "AI 披露"]),
             rationale, score, now),
        )
    _event(ws, prod["id"], "production.directions_generated", "direction", "direction",
           {"count": 3, "direction_keys": [d[0] for d in directions]}, actor)
    return get_production(ws, prod["id"])


def list_productions(ws: str, stage: str | None = None, page: int = 1, size: int = 50) -> tuple[list[dict], int]:
    schema.ensure()
    where = "WHERE p.workspace_id=?"
    params: list[Any] = [ws]
    if stage:
        where += " AND p.stage=?"
        params.append(stage)
    total = int((db.query_one(f"SELECT COUNT(*) AS n FROM productions p {where}", tuple(params)) or {}).get("n") or 0)
    rows = db.query(
        f"SELECT p.*, pr.title AS product_title, pr.category_id AS product_category "
        f"FROM productions p LEFT JOIN products pr ON pr.id=p.product_id {where} "
        f"ORDER BY p.updated_at DESC, p.id DESC LIMIT ? OFFSET ?",
        tuple(params + [size, (page - 1) * size]),
    )
    for row in rows:
        row["spec"] = _json(row.get("spec_json"), {})
        row["stage_label"] = STAGE_LABELS.get(row["stage"], row["stage"])
        row["owner"] = row.get("owner") or OWNER.get(row["stage"])
        row["next_action"] = row.get("next_action") or _next_action(row["stage"])
    return rows, total


def get_production(ws: str, production_id: int) -> dict:
    schema.ensure()
    prod = _get(ws, production_id)
    prod["spec"] = _json(prod.get("spec_json"), {})
    prod["stage_label"] = STAGE_LABELS.get(prod["stage"], prod["stage"])
    prod["owner"] = prod.get("owner") or OWNER.get(prod["stage"])
    prod["next_action"] = prod.get("next_action") or _next_action(prod["stage"])
    prod["directions"] = db.query(
        "SELECT * FROM production_directions WHERE workspace_id=? AND production_id=? ORDER BY id",
        (ws, production_id),
    )
    for d in prod["directions"]:
        d["story"] = _json(d.get("story_json"), [])
        d["refs"] = _json(d.get("refs_json"), [])
        d["risks"] = _json(d.get("risk_json"), [])
    prod["prompts"] = db.query(
        "SELECT * FROM prompt_versions WHERE workspace_id=? AND production_id=? ORDER BY version_no DESC",
        (ws, production_id),
    )
    for p in prod["prompts"]:
        p["sections"] = _json(p.get("sections_json"), {})
        p["checks"] = _json(p.get("checks_json"), {})
        p["image_pack"] = _json(p.get("image_pack_json"), [])
        p["risks"] = _json(p.get("risk_json"), [])
    prod["checks"] = db.query(
        "SELECT * FROM prompt_checks WHERE workspace_id=? AND production_id=? ORDER BY id DESC",
        (ws, production_id),
    )
    for c in prod["checks"]:
        c["issues"] = _json(c.get("issues_json"), [])
    prod["generations"] = db.query(
        "SELECT * FROM omni_generations WHERE workspace_id=? AND production_id=? ORDER BY id DESC",
        (ws, production_id),
    )
    for g in prod["generations"]:
        g["image_order"] = _json(g.get("image_order_json"), [])
    prod["videos"] = db.query(
        "SELECT * FROM generated_videos WHERE workspace_id=? AND production_id=? ORDER BY id DESC",
        (ws, production_id),
    )
    for v in prod["videos"]:
        v["ffprobe"] = _json(v.get("ffprobe_json"), {})
    prod["diagnoses"] = db.query(
        "SELECT * FROM video_diagnoses WHERE workspace_id=? AND production_id=? ORDER BY id DESC",
        (ws, production_id),
    )
    for d in prod["diagnoses"]:
        d["issues"] = _json(d.get("issues_json"), [])
    prod["events"] = db.query(
        "SELECT * FROM production_events WHERE workspace_id=? AND production_id=? ORDER BY id DESC LIMIT 40",
        (ws, production_id),
    )
    for e in prod["events"]:
        e["payload"] = _json(e.get("payload_json"), {})
    return prod


def select_direction(ws: str, payload: dict, actor: str = "api") -> dict:
    schema.ensure()
    prod = _get(ws, int(payload.get("production_id") or 0))
    direction_id = int(payload.get("direction_id") or 0)
    if prod["stage"] not in ("direction", "brief"):
        raise AppError("当前阶段不能选方向", "只有 direction 阶段可选；返工请从 review 回到 prompt",
                       code="E_STATE", http_status=409)
    direction = db.query_one("SELECT * FROM production_directions WHERE workspace_id=? AND production_id=? AND id=?",
                             (ws, prod["id"], direction_id))
    if not direction:
        raise NotFound("方向不存在", "从该生产单的 3 个方向里选", code="E_DIRECTION_NOT_FOUND")
    db.execute("UPDATE production_directions SET selected=0 WHERE production_id=?", (prod["id"],))
    db.execute("UPDATE production_directions SET selected=1 WHERE id=?", (direction_id,))
    db.execute("UPDATE productions SET selected_direction_id=?, updated_at=? WHERE id=?",
               (direction_id, _now(), prod["id"]))
    _event(ws, prod["id"], "production.direction_selected", "direction", "direction",
           {"direction_id": direction_id, "title": direction["title"]}, actor)
    if prod["stage"] == "brief":
        db.execute("UPDATE productions SET stage='direction' WHERE id=?", (prod["id"],))
        prod["stage"] = "direction"
    return {"production": _advance(ws, prod, "prompt", "production.direction_selected", {"direction_id": direction_id}, actor),
            "direction": direction}


def _latest_check(ws: str, production_id: int, prompt_id: int | None = None) -> dict | None:
    if prompt_id:
        return db.query_one(
            "SELECT * FROM prompt_checks WHERE workspace_id=? AND production_id=? AND prompt_id=? ORDER BY id DESC LIMIT 1",
            (ws, production_id, prompt_id))
    return db.query_one(
        "SELECT * FROM prompt_checks WHERE workspace_id=? AND production_id=? ORDER BY id DESC LIMIT 1",
        (ws, production_id))


def create_prompt(ws: str, payload: dict, actor: str = "api") -> dict:
    schema.ensure()
    prod = _get(ws, int(payload.get("production_id") or 0))
    if prod["stage"] not in ("prompt", "qc"):
        raise AppError("当前阶段不能写 prompt", "先选方向进入 prompt；QC 打回后可在本段改 v2",
                       code="E_STATE", http_status=409)
    product = _product(ws, int(prod["product_id"]))
    selected = db.query_one(
        "SELECT * FROM production_directions WHERE workspace_id=? AND production_id=? AND selected=1",
        (ws, prod["id"]))
    if not selected:
        raise BadRequest("还没有选定方向", "先 POST direction_select", code="E_DIRECTION_NOT_SELECTED")
    assets = _assets(ws, int(prod["product_id"]))
    image_pack = payload.get("image_pack")
    if image_pack is None:
        image_pack = [{"path": a["path"], "origin": a.get("origin"), "sha256": a.get("sha256")} for a in assets[:4]]
    if not isinstance(image_pack, list):
        raise BadRequest("image_pack 必须是数组", "传 [{path,origin}] 或留空让服务从商品图片取", code="E_PROMPT_IMAGE_PACK")
    spec = _json(prod.get("spec_json"), {})
    duration = float(payload.get("duration_s") or spec.get("duration_s") or 33)
    ratio = str(payload.get("ratio") or spec.get("ratio") or "9:16")
    sound = str(payload.get("sound_mode") or "voiceover")
    sections = {
        "hook": str(payload.get("hook") or selected.get("hook") or "POV: one corner, one product"),
        "body": str(payload.get("body") or f"Show {product['title']} being used in one continuous action."),
        "cta": str(payload.get("cta") or "Tap the product card to check the size chart."),
        "voiceover": str(payload.get("voiceover") or "One bin. One corner. A cleaner floor."),
        "subtitles": str(payload.get("subtitles") or "One bin. One corner. Cleaner floor."),
        "image_pack": image_pack,
        "ai_disclosure": payload.get("ai_disclosure") or {"mode": "caption", "text": "AI-generated demo content"},
        "ratio": ratio,
        "duration_s": duration,
    }
    if payload.get("cta") == "":
        sections["cta"] = ""
    prompt_text = str(payload.get("prompt_text") or (
        f"[{selected['title']}] {sections['hook']} | {sections['body']} | CTA: {sections['cta'] or '(missing)'}"
    ))
    if not prompt_text.strip():
        raise BadRequest("prompt 不能为空", "写清钩子/演示/CTA，再跑质检", code="E_PROMPT_EMPTY")
    gate = guard.check("video_script", {
        "script": prompt_text + "\n" + sections["voiceover"] + "\n" + sections["subtitles"],
        "ai_disclosure": sections["ai_disclosure"],
    })
    if not gate["pass"]:
        raise AppError("提示词没过合规闸门", "按 violations 修正；不要用绝对化/医疗/假销量",
                       code="E_PROMPT_GUARD", http_status=422, extra={"violations": gate["violations"]})
    versions = db.query(
        "SELECT * FROM prompt_versions WHERE workspace_id=? AND production_id=? ORDER BY version_no",
        (ws, prod["id"]))
    version_no = len(versions) + 1
    previous = versions[-1]["id"] if versions else None
    now = _now()
    db.execute(
        "INSERT INTO prompt_versions (workspace_id, production_id, version_no, previous_version_id, duration_s, ratio, "
        "sound_mode, prompt_text, sections_json, checks_json, risk_json, image_pack_json, change_note, status, created_by, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?, 'draft', ?, ?)",
        (ws, prod["id"], version_no, previous, duration, ratio, sound, prompt_text, _dump(sections),
         _dump({"guard": gate}), _dump(["不编参数", "AI disclosure", "口播/字幕不同文"]),
         _dump(image_pack), str(payload.get("change_note") or f"v{version_no}"), actor, now),
    )
    prompt_id = int(db.query_one("SELECT last_insert_rowid() AS id")["id"])
    _event(ws, prod["id"], "production.prompt_created", prod["stage"], prod["stage"],
           {"prompt_id": prompt_id, "version_no": version_no, "previous_version_id": previous}, actor)
    return get_production(ws, prod["id"]) | {"created_prompt_id": prompt_id}


def check_prompt(ws: str, payload: dict, actor: str = "api") -> dict:
    schema.ensure()
    prod = _get(ws, int(payload.get("production_id") or 0))
    if prod["stage"] not in ("prompt", "qc"):
        raise AppError("当前阶段不能跑质检", "先写 prompt；QC 未过可回到 prompt 改 v2", code="E_STATE", http_status=409)
    prompt_id = int(payload.get("prompt_id") or prod.get("prompt_id") or 0)
    if not prompt_id:
        rows = db.query("SELECT id FROM prompt_versions WHERE production_id=? ORDER BY version_no DESC LIMIT 1",
                        (prod["id"],))
        prompt_id = rows[0]["id"] if rows else 0
    prompt = db.query_one("SELECT * FROM prompt_versions WHERE workspace_id=? AND production_id=? AND id=?",
                          (ws, prod["id"], prompt_id))
    if not prompt:
        raise NotFound("prompt 版本不存在", "先 POST prompt_create", code="E_PROMPT_NOT_FOUND")
    sections = _json(prompt.get("sections_json"), {})
    issues: list[dict] = []
    if not sections.get("image_pack"):
        issues.append({"severity": "must_fix", "section": "image_pack", "excerpt": "[]",
                       "evidence": "商品图片包为空", "recommendation": "从商品图片里选 2–5 张，按顺序放"})
    if not str(sections.get("cta") or "").strip():
        issues.append({"severity": "must_fix", "section": "cta", "excerpt": "(empty)",
                       "evidence": "脚本没有 CTA", "recommendation": "补一个商品卡/尺寸表 CTA，不写虚假促销"})
    if sections.get("voiceover") == sections.get("subtitles"):
        issues.append({"severity": "must_fix", "section": "subtitle", "excerpt": str(sections.get("subtitles")),
                       "evidence": "口播与字幕同文", "recommendation": "字幕改成更短的书面表达，禁止同文"})
    if not sections.get("ai_disclosure"):
        issues.append({"severity": "must_fix", "section": "compliance", "excerpt": "{}",
                       "evidence": "缺 AI 披露", "recommendation": "补 ai_disclosure={mode,text}"})
    if not str(sections.get("hook") or "").strip():
        issues.append({"severity": "must_fix", "section": "hook", "excerpt": "(empty)",
                       "evidence": "缺钩子", "recommendation": "用可拍摄的开场，不写抽象情绪"})
    must_fix = sum(1 for i in issues if i["severity"] == "must_fix")
    passed = must_fix == 0
    now = _now()
    db.execute(
        "INSERT INTO prompt_checks (workspace_id, production_id, prompt_id, must_fix, warn, passed, issues_json, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (ws, prod["id"], prompt_id, must_fix, len(issues) - must_fix, 1 if passed else 0,
         _dump(issues), now),
    )
    check_id = int(db.query_one("SELECT last_insert_rowid() AS id")["id"])
    for issue in issues:
        db.execute(
            "INSERT INTO prompt_check_issues (workspace_id, prompt_id, check_id, severity, section, excerpt, evidence, "
            "recommendation, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (ws, prompt_id, check_id, issue["severity"], issue["section"], issue["excerpt"],
             issue["evidence"], issue["recommendation"], now),
        )
    db.execute("UPDATE prompt_versions SET checks_json=?, status=? WHERE id=?",
               (_dump({"must_fix": must_fix, "passed": passed, "issues": issues}),
                "passed" if passed else "rework", prompt_id))
    _event(ws, prod["id"], "production.prompt_checked", prod["stage"], "qc",
           {"prompt_id": prompt_id, "must_fix": must_fix, "passed": passed, "issues": issues}, actor)
    if prod["stage"] != "qc":
        db.execute("UPDATE productions SET stage='qc', owner=?, next_action=?, updated_at=? WHERE id=?",
                   (OWNER["qc"], _next_action("qc"), now, prod["id"]))
    return {"production_id": prod["id"], "prompt_id": prompt_id, "check_id": check_id,
            "must_fix": must_fix, "passed": passed, "issues": issues}


def qc_confirm(ws: str, payload: dict, actor: str = "api") -> dict:
    schema.ensure()
    prod = _get(ws, int(payload.get("production_id") or 0))
    if prod["stage"] != "qc":
        raise AppError("当前不是 QC 阶段", "先跑 prompt_check，再确认", code="E_STATE", http_status=409)
    check = _latest_check(ws, prod["id"], int(payload.get("prompt_id") or 0) or None)
    if not check:
        raise BadRequest("还没有质检记录", "先 POST prompt_check", code="E_QC_NOT_CHECKED")
    if not check.get("passed") or int(check.get("must_fix") or 0) > 0:
        raise AppError("must-fix 未清零，不能进生成", "改 prompt v2 再跑质检；不要人工跳过闸门",
                       code="E_QC_MUST_FIX", http_status=409,
                       extra={"must_fix": check.get("must_fix"), "issues": _json(check.get("issues_json"), [])})
    confirmed_by = str(payload.get("confirmed_by") or "").strip()
    if not confirmed_by:
        raise BadRequest("缺少 confirmed_by", "写明谁确认了 QC", code="E_QC_CONFIRM_BY")
    db.execute("UPDATE prompt_checks SET confirmed_at=?, passed=1 WHERE id=?", (_now(), check["id"]))
    db.execute("UPDATE prompt_versions SET status='passed' WHERE id=?", (check["prompt_id"],))
    return {"production": _advance(ws, _get(ws, prod["id"]), "generate", "production.qc_confirmed",
                                   {"check_id": check["id"], "confirmed_by": confirmed_by}, actor,
                                   prompt_id=check["prompt_id"])}


def generation_submit(ws: str, payload: dict, actor: str = "api") -> dict:
    schema.ensure()
    prod = _get(ws, int(payload.get("production_id") or 0))
    if prod["stage"] != "generate":
        raise AppError("当前不是生成阶段", "先完成 QC 确认", code="E_STATE", http_status=409)
    spec = _json(prod.get("spec_json"), {})
    budget = int(payload.get("budget_points") or 0)
    if budget <= 0:
        raise BadRequest("缺少预算点数", "生成卡要记点数；预算来自 brief", code="E_BUDGET")
    if budget > int(spec.get("budget_points") or 60):
        raise AppError("超出 brief 预算", "把点数降到预算内，或回到 brief 改预算", code="E_BUDGET", http_status=402)
    project_url = str(payload.get("project_url") or "").strip()
    if not project_url:
        raise BadRequest("缺少 project_url", "外部生成工具的项目链接必须粘贴回来；没有链接不算提交", code="E_GENERATION_PROJECT")
    prompt_id = int(payload.get("prompt_id") or prod.get("prompt_id") or 0)
    prompt = db.query_one("SELECT * FROM prompt_versions WHERE workspace_id=? AND production_id=? AND id=?",
                          (ws, prod["id"], prompt_id))
    if not prompt:
        raise BadRequest("缺少 prompt 版本", "先选一个已过 QC 的 prompt", code="E_PROMPT_NOT_FOUND")
    now = _now()
    db.execute(
        "INSERT INTO omni_generations (workspace_id, production_id, prompt_version_id, channel, duration_s, ratio, "
        "budget_points, image_order_json, project_url, status, submitted_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (ws, prod["id"], prompt_id, str(payload.get("channel") or "external_video_tool"),
         prompt.get("duration_s"), prompt.get("ratio"), budget,
         _dump(payload.get("image_order") or _json(prompt.get("image_pack_json"), [])),
         project_url, "submitted", now, now),
    )
    gen_id = int(db.query_one("SELECT last_insert_rowid() AS id")["id"])
    return {"generation_id": gen_id, "production": _advance(ws, prod, "return", "production.generation_submitted",
                                                            {"generation_id": gen_id, "budget_points": budget}, actor,
                                                            prompt_id=prompt_id)}


def _probe(path: Path) -> dict:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height,duration,codec_name,r_frame_rate", "-of", "json", str(path)],
            check=True, capture_output=True, text=True, timeout=30,
        )
        data = json.loads(out.stdout or "{}")
        stream = (data.get("streams") or [{}])[0]
        return {
            "width": int(stream.get("width") or 0),
            "height": int(stream.get("height") or 0),
            "duration_s": float(stream.get("duration") or 0),
            "codec": stream.get("codec_name"),
            "r_frame_rate": stream.get("r_frame_rate"),
            "raw": data,
        }
    except (subprocess.SubprocessError, FileNotFoundError, ValueError, TypeError) as exc:
        raise AppError("无法读取视频元数据", "确认机器有 ffprobe，文件是完整 MP4/MOV；损坏文件不要静默换",
                       code="E_VIDEO_PROBE", http_status=422, extra={"error": str(exc)})


def _first_frame(path: Path) -> Path:
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    frame = VIDEO_DIR / f"{path.stem}_first.png"
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(path), "-vf", "select=eq(n\\,0)", "-frames:v", "1", str(frame)],
            check=True, capture_output=True, text=True, timeout=30,
        )
    except (subprocess.SubprocessError, FileNotFoundError) as exc:
        raise AppError("首帧抽取失败", "检查 MP4 是否可解码；不能跳过首帧校验", code="E_VIDEO_FIRST_FRAME",
                       http_status=422, extra={"error": str(exc)})
    if not frame.exists() or frame.stat().st_size == 0:
        raise AppError("首帧为空", "文件缺首帧或编码不支持；重导 MP4", code="E_VIDEO_FIRST_FRAME", http_status=422)
    return frame


def _block_return(ws: str, prod: dict, payload: dict, reason: str, detail: dict, actor: str) -> dict:
    now = _now()
    db.execute(
        "INSERT INTO generated_videos (workspace_id, production_id, filename, path, sha256, duration_s, width, height, "
        "ratio, size_bytes, watermark_status, first_frame_path, ffprobe_json, status, blocked_reason, created_at, is_test) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?, 'blocked', ?, ?, 1)",
        (ws, prod["id"], payload.get("filename"), payload.get("path"), payload.get("sha256"),
         detail.get("duration_s"), detail.get("width"), detail.get("height"), detail.get("ratio"),
         detail.get("size_bytes"), detail.get("watermark_status"), detail.get("first_frame_path"),
         _dump(detail.get("ffprobe") or {}), reason, now),
    )
    video_id = int(db.query_one("SELECT last_insert_rowid() AS id")["id"])
    db.execute("UPDATE productions SET blocked_reason=?, status='active', owner=?, next_action=?, updated_at=? WHERE id=?",
               (reason, OWNER["return"], "回传合格 MP4：时长/比例/水印/首帧", now, prod["id"]))
    _event(ws, prod["id"], "production.return_blocked", "return", "return",
           {"video_id": video_id, "reason": reason, **detail}, actor)
    return {"blocked": True, "blocked_reason": reason, "video_id": video_id, "detail": detail,
            "production": get_production(ws, prod["id"])}


def return_video(ws: str, payload: dict, actor: str = "api") -> dict:
    schema.ensure()
    prod = _get(ws, int(payload.get("production_id") or 0))
    if prod["stage"] != "return":
        raise AppError("当前不是回传阶段", "先提交生成任务卡；回传只接 return 阶段", code="E_STATE", http_status=409)
    file_path = str(payload.get("path") or "").strip()
    if not file_path:
        raise BadRequest("缺少视频文件路径", "上传 MP4 或传 path；不要用占位文件冒充成片", code="E_VIDEO_FILE")
    src = Path(file_path)
    if not src.exists() or not src.is_file():
        raise NotFound("视频文件不存在", "重新上传 MP4；不要静默换文件", code="E_VIDEO_FILE")
    if src.suffix.lower() not in (".mp4", ".mov", ".m4v"):
        raise BadRequest("只接收 MP4/MOV/M4V", "转成 MP4 再回传，避免浏览器/平台不认", code="E_VIDEO_FILE")
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    target = VIDEO_DIR / f"prod_{prod['id']}_{src.name}"
    if src.resolve() != target.resolve():
        shutil.copy2(src, target)
    size = target.stat().st_size
    if size <= 0:
        raise BadRequest("视频文件为空", "重新导出 MP4", code="E_VIDEO_FILE")
    sha = _sha(target)
    probe = _probe(target)
    width, height = int(probe.get("width") or 0), int(probe.get("height") or 0)
    duration = float(probe.get("duration_s") or 0)
    ratio = _ratio(width, height) if width and height else "unknown"
    frame = _first_frame(target)
    prompt = db.query_one("SELECT * FROM prompt_versions WHERE workspace_id=? AND production_id=? AND id=?",
                          (ws, prod["id"], prod.get("prompt_id")))
    expected_duration = float((prompt or {}).get("duration_s") or _json(prod.get("spec_json"), {}).get("duration_s") or 33)
    expected_ratio = str((prompt or {}).get("ratio") or _json(prod.get("spec_json"), {}).get("ratio") or "9:16")
    detail = {
        "filename": target.name, "path": str(target), "sha256": sha,
        "duration_s": duration, "width": width, "height": height, "ratio": ratio,
        "size_bytes": size, "ffprobe": probe, "first_frame_path": str(frame),
    }
    watermark_checked = bool(payload.get("watermark_checked"))
    watermark_result = str(payload.get("watermark_result") or "unknown").lower()
    detail["watermark_status"] = watermark_result if watermark_checked else "unverified"
    if abs(duration - expected_duration) > 2.0:
        return _block_return(ws, prod, payload, "E_VIDEO_DURATION_MISMATCH", {**detail, "expected_duration_s": expected_duration}, actor)
    # 分辨率校验：短边至少 540px，长边至少 960px；不拿低清冒充成片。
    if width < 540 or height < 540 or max(width, height) < 960:
        return _block_return(ws, prod, payload, "E_VIDEO_RESOLUTION_TOO_LOW",
                             {**detail, "expected_min": "短边>=540, 长边>=960"}, actor)
    # 比例校验：9:16 / 1:1 / 16:9，容差 2%。
    if ratio not in ("9:16", "1:1", "16:9"):
        return _block_return(ws, prod, payload, "E_VIDEO_RATIO_MISMATCH", {**detail, "expected_ratio": expected_ratio}, actor)
    if expected_ratio != ratio:
        return _block_return(ws, prod, payload, "E_VIDEO_RATIO_MISMATCH", {**detail, "expected_ratio": expected_ratio}, actor)
    if not watermark_checked:
        return _block_return(ws, prod, payload, "E_VIDEO_WATERMARK_UNVERIFIED", detail, actor)
    if watermark_result not in ("absent", "none", "clean"):
        return _block_return(ws, prod, payload, "E_VIDEO_WATERMARK_PRESENT", detail, actor)
    now = _now()
    db.execute(
        "INSERT INTO generated_videos (workspace_id, production_id, filename, path, sha256, duration_s, width, height, "
        "ratio, size_bytes, watermark_status, first_frame_path, ffprobe_json, status, blocked_reason, created_at, is_test) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?, 'valid', NULL, ?, 1)",
        (ws, prod["id"], target.name, str(target), sha, duration, width, height, ratio, size,
         watermark_result, str(frame), _dump(probe), now),
    )
    video_id = int(db.query_one("SELECT last_insert_rowid() AS id")["id"])
    db.execute("UPDATE productions SET blocked_reason=NULL, updated_at=? WHERE id=?", (now, prod["id"]))
    return {"blocked": False, "video_id": video_id, "detail": detail,
            "production": _advance(ws, prod, "review", "production.video_returned",
                                    {"video_id": video_id, "sha256": sha, "duration_s": duration, "ratio": ratio}, actor,
                                    video_id=video_id)}


def review_video(ws: str, payload: dict, actor: str = "api") -> dict:
    schema.ensure()
    prod = _get(ws, int(payload.get("production_id") or 0))
    if prod["stage"] != "review":
        raise AppError("当前不是诊断阶段", "回传合格 MP4 后才进 review", code="E_STATE", http_status=409)
    video = db.query_one("SELECT * FROM generated_videos WHERE workspace_id=? AND production_id=? ORDER BY id DESC LIMIT 1",
                         (ws, prod["id"]))
    if not video or video.get("status") != "valid":
        raise BadRequest("没有合格成片", "先回传通过校验的 MP4", code="E_VIDEO_NOT_VALID")
    verdict = str(payload.get("verdict") or "rework").lower()
    if verdict not in ("pass", "rework"):
        raise BadRequest("verdict 只能是 pass/rework", "逐条诊断后判定", code="E_REVIEW_VERDICT")
    issues = payload.get("issues") if isinstance(payload.get("issues"), list) else []
    if verdict == "rework" and not issues:
        raise BadRequest("返工必须写问题", "至少一条分类/问题/建议", code="E_REVIEW_ISSUES")
    now = _now()
    db.execute(
        "INSERT INTO video_diagnoses (workspace_id, production_id, video_id, summary, issues_json, verdict, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (ws, prod["id"], video["id"], str(payload.get("summary") or ("通过" if verdict == "pass" else "返工")),
         _dump(issues), verdict, now),
    )
    diagnosis_id = int(db.query_one("SELECT last_insert_rowid() AS id")["id"])
    for issue in issues:
        db.execute(
            "INSERT INTO video_user_issues (workspace_id, diagnosis_id, category, issue, decision, note) VALUES (?,?,?,?,?,?)",
            (ws, diagnosis_id, issue.get("category"), issue.get("issue"), issue.get("decision"), issue.get("note")),
        )
    if verdict == "pass":
        return {"diagnosis_id": diagnosis_id, "verdict": "pass",
                "production": _advance(ws, prod, "publish", "production.review_passed",
                                        {"diagnosis_id": diagnosis_id}, actor,
                                        video_id=int(video["id"]))}
    rework_count = int((db.query_one(
        "SELECT COUNT(*) AS n FROM production_events WHERE workspace_id=? AND production_id=? AND event_type='production.review_rework'",
        (ws, prod["id"])) or {}).get("n") or 0) + 1
    target = str(payload.get("target_stage") or "prompt").lower()
    if target not in ("prompt", "generate"):
        raise BadRequest("返工只能指回 prompt 或 generate", "不要直接跳回 direction", code="E_REWORK_TARGET")
    if rework_count >= 2:
        db.execute("UPDATE productions SET status='blocked', blocked_reason=?, owner=?, next_action=?, updated_at=? WHERE id=?",
                   ("E_REVIEW_REWORK_TWICE", "人工", "两次返工仍不通过；决定重做或收尾", now, prod["id"]))
        _event(ws, prod["id"], "production.review_blocked", "review", "review",
               {"diagnosis_id": diagnosis_id, "rework_count": rework_count}, actor)
        return {"diagnosis_id": diagnosis_id, "verdict": "rework", "blocked": True,
                "blocked_reason": "E_REVIEW_REWORK_TWICE", "production": get_production(ws, prod["id"])}
    return {"diagnosis_id": diagnosis_id, "verdict": "rework", "target_stage": target,
            "production": _advance(ws, prod, target, "production.review_rework",
                                    {"diagnosis_id": diagnosis_id, "rework_count": rework_count, "issues": issues}, actor)}


def storyboard(ws: str, production_id: int) -> dict:
    prod = get_production(ws, production_id)
    prompt = next((p for p in prod.get("prompts") or [] if p.get("id") == prod.get("prompt_id")), None)
    if not prompt and prod.get("prompts"):
        prompt = prod["prompts"][0]
    sections = (prompt or {}).get("sections") or {}
    shots = []
    durations = [2, 3, 2, 3, 2, 3, 2, 3, 2, 3, 2, 2, 1, 1, 2]
    for i, sec in enumerate(durations, start=1):
        if i == 1:
            visual, vo = "开场 0–3s：商品进入画面", sections.get("hook", "")
        elif i <= 12:
            visual, vo = f"演示镜头 {i}：单个动作/细节", sections.get("body", "")
        else:
            visual, vo = "收束 + 商品卡", sections.get("cta", "")
        shots.append({
            "shot": i, "segment": "hook" if i <= 3 else ("demo" if i <= 12 else "cta"),
            "duration_s": sec, "visual": visual, "movement": "固定/手持" if i <= 12 else "定格",
            "voiceover": "（口播见脚本；字幕不同文）" if i > 1 else vo,
            "subtitle": sections.get("subtitles", ""), "source": "gen",
            "source_note": "外部生成/回传后核对；本页不伪造素材",
            "screen_text": "AI-generated demo" if i == len(durations) - 1 else "",
        })
    return {"production_id": prod["id"], "shots": shots, "total_duration_s": sum(durations),
            "ai_disclosure": sections.get("ai_disclosure"), "note": "15 镜模板；缺参数只写看详情页"}


def export_storyboard(ws: str, production_id: int) -> tuple[list[dict], list[str]]:
    board = storyboard(ws, production_id)
    headers = ["shot", "segment", "duration_s", "visual", "movement", "voiceover", "subtitle", "source", "source_note", "screen_text"]
    return board["shots"], headers


def status(ws: str) -> dict:
    schema.ensure()
    rows = db.query("SELECT stage, COUNT(*) AS n FROM productions WHERE workspace_id=? GROUP BY stage", (ws,))
    by_stage = {r["stage"]: r["n"] for r in rows}
    return {
        "workspace_id": ws,
        "productions": int((db.query_one("SELECT COUNT(*) AS n FROM productions WHERE workspace_id=?", (ws,)) or {}).get("n") or 0),
        "by_stage": by_stage,
        "stage_labels": STAGE_LABELS,
        "blocked": int((db.query_one("SELECT COUNT(*) AS n FROM productions WHERE workspace_id=? AND status='blocked'", (ws,)) or {}).get("n") or 0),
        "prompts": int((db.query_one("SELECT COUNT(*) AS n FROM prompt_versions WHERE workspace_id=?", (ws,)) or {}).get("n") or 0),
        "videos": int((db.query_one("SELECT COUNT(*) AS n FROM generated_videos WHERE workspace_id=? AND status='valid'", (ws,)) or {}).get("n") or 0),
        "is_test": 1,
    }


def seed_demo(ws: str | None = None, actor: str = "api") -> dict:
    schema.ensure()
    ws = ws or current_workspace()
    existing = int((db.query_one("SELECT COUNT(*) AS n FROM productions WHERE workspace_id=?", (ws,)) or {}).get("n") or 0)
    if existing:
        return {"workspace_id": ws, "created": 0, "existing": existing,
                "status": status(ws), "note": "已有生产单，不重复种；页面直接读现有"}
    products = db.query(
        "SELECT * FROM products WHERE workspace_id=? AND status IN ('ready','locked') "
        "AND source_ref LIKE 'G4-DEMO-PRODUCT-%' GROUP BY source_ref ORDER BY id LIMIT 3", (ws,))
    # SQLite GROUP BY source_ref 取到的是每组一行，但 id 可能不是最小；重查一次保证稳定。
    products = [db.query_one("SELECT * FROM products WHERE workspace_id=? AND source_ref=? ORDER BY id LIMIT 1",
                             (ws, p["source_ref"])) for p in products]
    if not products:
        raise NotFound("没有可用的演示商品", "先让商品档案有 3 个 ready 的 G4-DEMO 商品", code="E_SEED_PRODUCT")
    created: list[dict] = []
    # 1) 方向待选：3 个方向并存
    a = create_production(ws, {"product_id": products[0]["id"], "brief": {
        "audience": "US renter", "scene": "closet corner", "selling_point": "one-bin reset",
        "duration_s": 33, "ratio": "9:16", "budget_points": 60}}, actor)
    created.append({"id": a["id"], "stage": a["stage"], "code": a["production_code"]})
    # 2) prompt v1 被 QC 打回 2 项
    b = create_production(ws, {"product_id": products[1]["id"], "brief": {
        "audience": "US desk worker", "scene": "desk drawer", "selling_point": "cable reset",
        "duration_s": 33, "ratio": "9:16", "budget_points": 60}}, actor)
    b = select_direction(ws, {"production_id": b["id"], "direction_id": b["directions"][0]["id"]}, actor)["production"]
    create_prompt(ws, {"production_id": b["id"], "image_pack": [], "cta": "", "change_note": "v1 故意缺图片包和 CTA，供 QC 演示"},
                  actor)
    check_prompt(ws, {"production_id": b["id"]}, actor)
    created.append({"id": b["id"], "stage": _get(ws, b["id"])["stage"], "code": b["production_code"],
                    "qc": "v1 应被 must-fix 拦住"})
    # 3) prompt v2 通过 -> 生成卡 -> 等回传
    c = create_production(ws, {"product_id": products[2]["id"], "brief": {
        "audience": "US traveler", "scene": "carry-on", "selling_point": "pack flat",
        "duration_s": 33, "ratio": "9:16", "budget_points": 60}}, actor)
    c = select_direction(ws, {"production_id": c["id"], "direction_id": c["directions"][0]["id"]}, actor)["production"]
    create_prompt(ws, {"production_id": c["id"], "change_note": "v1 基础版"}, actor)
    create_prompt(ws, {"production_id": c["id"], "change_note": "v2 收紧 CTA，保留图片包"}, actor)
    check_prompt(ws, {"production_id": c["id"]}, actor)
    qc_confirm(ws, {"production_id": c["id"], "confirmed_by": "seed_demo"}, actor)
    generation_submit(ws, {"production_id": c["id"], "budget_points": 40,
                            "project_url": f"sandbox://external-generation/{c['production_code']}",
                            "channel": "sandbox_video_tool"}, actor)
    created.append({"id": c["id"], "stage": _get(ws, c["id"])["stage"], "code": c["production_code"],
                    "note": "等待人工回传 MP4；没有真实成片不往下走"})
    events.emit("production.demo_seeded", "workspace", ws,
                {"created": created, "count": len(created), "is_test": 1}, actor=actor, workspace_id=ws)
    return {"workspace_id": ws, "created": len(created), "items": created, "status": status(ws),
            "note": "3 个方向并存；QC 打回 2 项；生成卡已提交，停在回传"}
