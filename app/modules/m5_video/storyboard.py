"""W8 分镜：`video.storyboard` 先出，再用本地 15 镜编排兜住“演示模式只有 1 镜占位”的窟窿。

口径：
- 15 镜字段固定：镜号 / 时长 / 画面 / 运镜 / 口播 / 字幕 / 素材来源；
- 口播与字幕必须不同文（字幕是给眼睛扫的短词，不是口播复读）；
- 只写 product_fields 里有的参数，缺字段就在 gaps 里说明“改用尺寸表/不写具体值”；
- 出厂前过 core.guard.check("video_script")，AI 披露方案缺了直接阻断，不落库；
- 写 content_items.storyboard_json；发布端（G4）从这里取镜头清单。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from config import settings
from core import db, events, guard, llm, workspace
from core.errors import BadRequest, NotFound

from modules.m4_image import templates as image_templates

from . import analyze, schema

LANG_ALLOWED = ("en",)
CATEGORY_NOUN = {
    "home-storage": "storage box",
    "car-care": "car vacuum",
    "home-decor": "home decor piece",
    "kitchen": "kitchen organizer",
    "pet": "pet accessory",
}


def _noun(product: dict, attrs: dict[str, dict]) -> str:
    return CATEGORY_NOUN.get(str(product.get("category_id") or ""), "product")


def _facts(attrs: dict[str, dict]) -> dict[str, str]:
    return {
        "capacity": (attrs.get("capacity") or {}).get("value", ""),
        "dimension": (attrs.get("dimension") or {}).get("value", ""),
        "material": (attrs.get("material") or {}).get("value", ""),
        "weight": (attrs.get("weight") or {}).get("value", ""),
        "load": (attrs.get("load") or {}).get("value", ""),
    }


def _shot(no: int, beat: str, duration: float, visual: str, camera: str, voiceover: str,
          subtitle: str, source: str, source_note: str, on_screen_text: str = "",
          transition: str = "硬切") -> dict:
    if subtitle.strip() == voiceover.strip():
        raise ValueError(f"第 {no} 镜口播与字幕同文：{subtitle}")
    return {
        "no": no, "beat": beat, "duration_s": duration, "visual": visual, "camera": camera,
        "voiceover": voiceover, "subtitle": subtitle, "on_screen_text": on_screen_text,
        "source": source, "source_note": source_note, "transition": transition,
    }


def build_shots(product: dict, attrs: dict[str, dict]) -> tuple[list[dict], list[str]]:
    noun = _noun(product, attrs)
    f = _facts(attrs)
    gaps: list[str] = []
    for key, label in (("dimension", "尺寸"), ("weight", "重量"), ("material", "材质"),
                       ("capacity", "容量"), ("load", "承重")):
        if not f[key]:
            gaps.append(f"缺{label}：分镜不写具体{label}，改为“看尺寸表/详情页”")

    cap = f["capacity"]
    dim = f["dimension"]
    material = f["material"]
    weight = f["weight"]
    load = f["load"]

    shots: list[dict] = []
    shots.append(_shot(
        1, "钩子", 1.5,
        "实拍：门口堆着纸箱和散落杂物，镜头从地面扫到墙角", "手持低角度横移",
        f"Still tripping over clutter every day? This {noun} is the fix.", "Clutter. Daily.",
        "live", "需实拍：自有场地的凌乱角落，不用买家家庭照片",
    ))
    shots.append(_shot(
        2, "钩子", 2.0,
        "产品从画面右侧推入，停在杂物旁，单手压平箱体", "固定机位，产品推入",
        f"One {noun}, one move, and that pile is gone.", "One box · one move",
        "live", "需实拍：产品推入与压平动作，不露脸",
    ))
    shots.append(_shot(
        3, "钩子", 2.5,
        "手部特写：两侧板对折，箱体在三秒内压扁", "俯拍微距，跟随手部",
        "It folds flat in seconds — no tools, no fuss.", "Folds flat · seconds",
        "live", "需实拍：双手折叠动作，只露手",
    ))

    if cap and dim:
        vo4 = f"Here it is: {cap} inside, {dim} outside."
        sub4 = f"{cap} · {dim}"
        on4 = f"{cap}  |  {dim}"
    elif dim:
        vo4, sub4, on4 = f"Here it is, {dim} outside — no cropping tricks.", f"{dim}", dim
    else:
        vo4, sub4, on4 = f"Here it is, full frame, nothing cropped.", "Full view", ""
    shots.append(_shot(
        4, "展示", 2.5,
        "产品全貌，右侧叠一层尺寸与容量标注层", "固定全景",
        vo4, sub4, "gen", "合成标注层：数值直接读自 product_fields；发布时开平台 AIGC 标识", on4,
    ))
    shots.append(_shot(
        5, "展示", 2.0,
        "侧开口拉开，手取出一个收纳袋", "侧向推近",
        "The side flap means no digging to reach the bottom.", "Side opening",
        "live", "需实拍：侧开口取物动作",
    ))

    if load:
        shots.append(_shot(
            6, "展示", 2.5,
            f"把标定砝码放上盖子，计时十秒，箱体不塌", "固定中景",
            f"We loaded {load} on the lid and let it sit.", "Load test",
            "live", "需实拍：承重演示，砝码重量必须与档案里的承重值一致",
        ))
    else:
        shots.append(_shot(
            6, "展示", 2.0,
            "单手开合盖子，展示锁扣闭合", "固定中景",
            "Watch the lid close and latch with one hand.", "One-hand latch",
            "live", "需实拍：开合动作；缺承重字段，不做承重承诺",
        ))

    if material:
        vo7, sub7 = f"Outside it is {material}; inside there are structured panels.", "Material macro"
        note7 = "需实拍：微距侧光，纹路与板厚必须与档案一致"
    else:
        vo7, sub7, note7 = "Close-up on the surface — texture only, no exaggeration.", "Surface macro", "需实拍：微距镜头；缺材质字段，不写材质名"
    shots.append(_shot(
        7, "细节", 2.0,
        "布料与板材交界处微距，能看清织纹与板厚", "微距推轨", vo7, sub7, "live", note7,
    ))
    shots.append(_shot(
        8, "细节", 2.5,
        "缝线与包边特写，手指沿边走一遍", "微距横移",
        "Look at the seams along the edge before you decide.", "Edge seams",
        "live", "需实拍：包边特写",
    ))
    shots.append(_shot(
        9, "细节", 2.5,
        "俯拍：箱内装满毛毯、鞋盒、工具", "俯拍固定",
        "Blankets, shoes, tools — one box takes them all.", "3 kinds of clutter",
        "live", "需实拍：装入自有物件，不出现品牌包装",
    ))

    if dim:
        vo10, sub10, on10, note10 = f"Tape measure says it straight: {dim}.", "Tape measure", dim, \
            "尺寸标注为合成图层，读数与档案一致；不许目测改数"
    else:
        vo10, sub10, on10, note10 = "Measure your shelf before you buy — the size chart is in the listing.", \
            "Check size chart", "", "缺尺寸字段：只引导看尺寸表，不在画面写数字"
    shots.append(_shot(
        10, "证据", 2.5,
        "卷尺贴住箱体三边，逐边读数", "俯拍特写", vo10, sub10, "gen", note10, on10,
    ))
    if weight:
        vo11, sub11 = f"{weight} in hand — I can move it without dragging.", f"{weight} lift"
        note11 = "需实拍：单手提箱走两步；重量值来自档案"
    else:
        vo11, sub11, note11 = "Move it with both hands and check the weight in the listing.", "Check weight", \
            "缺重量字段：不做单手提箱的暗示"
    shots.append(_shot(
        11, "证据", 2.0,
        "单手提箱走两步，再放回地面", "低角度跟拍", vo11, sub11, "live", note11,
    ))
    shots.append(_shot(
        12, "证据", 2.5,
        "把箱子推进沙发底或床底的窄缝，再拉出来", "低角度跟拍",
        "It slides into narrow gaps and comes back out just as easy.", "Narrow gaps",
        "live", "需实拍：自有客厅/卧室布景，拒绝伪造成买家家庭",
    ))
    shots.append(_shot(
        13, "CTA", 2.0,
        "三格分屏：立起 / 压扁 / 提走，全部用自有画面", "固定分屏",
        "Fold it, carry it, put it away — that is the whole routine.", "Fold · carry · go",
        "gen", "合成分屏板：只用自有产品画面，不拼接他人视频", "3-step routine",
    ))
    shots.append(_shot(
        14, "CTA", 2.0,
        "产品放回玄关，门打开有一束自然光", "固定中景",
        "Check the size chart first, then pick the spot it fits.", "Check size first",
        "live", "需实拍：自有玄关布景",
    ))
    shots.append(_shot(
        15, "CTA", 2.0,
        "尾卡：产品小图 + 尺寸提示 + AI 披露字", "固定尾卡",
        "AI-assisted demo — confirm dimensions before you buy.", "AI-assisted · check size",
        "gen", "尾卡含 AI 披露：发布时不许删改；平台 AIGC 开关同步打开",
        "AI-assisted content",
    ))
    return shots, gaps


def _disclosure() -> dict:
    return {
        "mode": "label+caption",
        "text": "AI-assisted content: storyboard, voiceover and some scene plates were generated with AI.",
        "platform_flag": "AIGC",
        "placement": ["0–2s 角标", "尾卡", "简介首行", "平台 AIGC 开关"],
        "must_keep": True,
    }


def _model_merge(product: dict, attrs: dict[str, dict], shots: list[dict]) -> dict:
    """先问 video.storyboard；只有它真给出 ≥15 镜完整字段时才覆盖画面/口播。"""
    facts = _facts(attrs)
    prompt = (
        f"Write a 15-shot TikTok storyboard in English for a {product.get('title')}. "
        f"Use only these verified specs: {json.dumps({k: v for k, v in facts.items() if v}, ensure_ascii=False)}. "
        "Every shot needs no, duration_s, visual, camera, voiceover, and a subtitle that is NOT the same sentence "
        "as the voiceover. Do not invent sales numbers, reviews, or medical claims."
    )
    result = llm.run("video.storyboard", {
        "prompt": prompt,
        "product": {k: product.get(k) for k in ("id", "title", "category_id")},
        "verified_specs": {k: v for k, v in facts.items() if v},
        "duration_s": sum(s["duration_s"] for s in shots),
    }, workspace_id=_ws(), actor="m5")
    data = result.get("data") or {}
    model_shots = data.get("shots") or []
    model_mock = bool(result.get("mock") or data.get("_mock"))
    merged = False
    if not model_mock and isinstance(model_shots, list) and len(model_shots) >= 15:
        candidates = []
        ok = True
        for idx, row in enumerate(model_shots[:15], start=1):
            if not isinstance(row, dict) or not row.get("visual") or not row.get("voiceover"):
                ok = False
                break
            base = shots[idx - 1]
            candidates.append({
                **base,
                "visual": str(row.get("visual")),
                "camera": str(row.get("camera") or base["camera"]),
                "voiceover": str(row.get("voiceover")),
                "subtitle": str(row.get("subtitle") or base["subtitle"]),
                "duration_s": float(row.get("duration_s") or base["duration_s"]),
            })
        if ok:
            for row in candidates:
                if row["subtitle"].strip() == row["voiceover"].strip():
                    fallback = shots[row["no"] - 1]
                    row["subtitle"] = fallback["subtitle"]
            shots = candidates
            merged = True
    return {"shots": shots, "model": result.get("model"), "mock": model_mock,
            "model_shot_count": len(model_shots), "merged": merged,
            "fallback_reason": "" if merged else (
                "演示模式只有 1 镜占位" if model_mock else f"模型返回 {len(model_shots)} 镜，不足 15 或字段不全")}


def _ws() -> str:
    return workspace.resolve_workspace()


def generate(product_id: int, ref_video_item_id: int | None = None, lang: str = "en",
             ws: str | None = None, actor: str = "m5") -> dict:
    ws = ws or _ws()
    schema.ensure()
    if lang not in LANG_ALLOWED:
        raise BadRequest(f"当前只支持 {'/'.join(LANG_ALLOWED)} 分镜", "其他语言先由 G2 做文案翻译，再回填分镜字幕",
                         code="E_M5_LANG")
    product = db.query_one("SELECT * FROM products WHERE id = ? AND workspace_id = ?",
                           (int(product_id), ws))
    if not product:
        raise NotFound(f"商品不存在：{product_id}", "先种演示商品或等 G1 商品档案", code="E_M5_PRODUCT_NOT_FOUND")
    fields = db.query(
        "SELECT key, value, source, confidence FROM product_fields WHERE workspace_id = ? AND product_id = ?",
        (ws, int(product_id)),
    )
    attrs = image_templates.canonical_attrs({row["key"]: row for row in fields}, product)

    reference = None
    if ref_video_item_id:
        reference = analyze.pick_reference(int(ref_video_item_id), ws)

    shots, gaps = build_shots(product, attrs)
    merge = _model_merge(product, attrs, shots)
    shots = merge["shots"]
    disclosure = _disclosure()

    video_payload = {
        "script": {"shots": shots, "voiceover": [s["voiceover"] for s in shots]},
        "hook": shots[0]["voiceover"], "subtitles": [s["subtitle"] for s in shots],
        "ai_disclosure": disclosure,
    }
    gate = guard.check("video_script", video_payload)
    if not gate["pass"]:
        events.emit(
            "guard.blocked", "video_script", str(product_id),
            {"codes": [v["code"] for v in gate["violations"]], "product_id": product_id},
            actor=actor, workspace_id=ws,
        )
        return {"pass": False, "created": False, "violations": gate["violations"],
                "hint": "分镜没过闸门：按 fix 改脚本，改完重新生成；不许跳过闸门入库"}

    sources_summary = {
        "stock": sum(1 for s in shots if s["source"] == "stock"),
        "live": sum(1 for s in shots if s["source"] == "live"),
        "gen": sum(1 for s in shots if s["source"] == "gen"),
        "total_duration_s": round(sum(float(s["duration_s"]) for s in shots), 1),
        "shots": len(shots),
    }
    reference_meta = None
    if reference:
        item = reference["item"]
        reference_meta = {
            "video_item_id": item["id"], "video_id": item["video_id"], "url": item["url"],
            "author": item["author_handle"] or item["author_name"], "duration_s": item["duration_s"],
            "hook": (reference["analysis"] or {}).get("hook", {}),
            "used_for": "结构参考，不复用任何画面",
        }

    script_json = {
        "type": "storyboard",
        "product": {"id": product["id"], "title": product["title"], "category_id": product["category_id"]},
        "reference": reference_meta,
        "producer": "model+rule" if merge["merged"] else "rule",
        "model": merge["model"], "model_mock": merge["mock"],
        "model_shot_count": merge["model_shot_count"],
        "fallback_reason": merge["fallback_reason"],
        "verified_specs": {k: v for k, v in _facts(attrs).items() if v},
        "data_gaps": gaps,
        "ai_disclosure": disclosure,
        "guard": {"pass": True, "violations": []},
    }
    storyboard_json = {
        "shots": shots, "summary": sources_summary, "gaps": gaps,
        "disclosure": disclosure, "lang": lang, "platform": "tiktok",
        "shootable": True,
        "note": "口播与字幕不同文；标 stock 的镜头当前为 0 条，自有素材库存为空时禁止拿他人画面充数",
    }
    title = f"15镜 · {product['title']} · {lang}"
    item_id = db.execute(
        "INSERT INTO content_items (workspace_id, product_id, type, title, script_json, storyboard_json, "
        "asset_ids_json, status, ai_disclosed) VALUES (?, ?, 'video', ?, ?, ?, NULL, 'ready', 1)",
        (ws, int(product_id), title, json.dumps(script_json, ensure_ascii=False),
         json.dumps(storyboard_json, ensure_ascii=False)),
    )
    events.emit(
        "m5.storyboard.created", "content_item", item_id,
        {"product_id": int(product_id), "shots": len(shots), "total_duration_s": sources_summary["total_duration_s"],
         "producer": script_json["producer"], "ai_disclosed": 1,
         "reference_video_item_id": ref_video_item_id},
        actor=actor, workspace_id=ws,
    )
    return {
        "pass": True, "created": True, "content_item_id": item_id, "shots": shots,
        "summary": sources_summary, "disclosure": disclosure, "gaps": gaps,
        "producer": script_json["producer"], "model": merge["model"], "mock": merge["mock"],
        "fallback_reason": merge["fallback_reason"], "reference": reference_meta,
        "guard": gate,
    }


def list_storyboards(ws: str | None = None, limit: int = 50) -> list[dict]:
    ws = ws or _ws()
    schema.ensure()
    rows = db.query(
        "SELECT id, product_id, title, storyboard_json, script_json, status, ai_disclosed FROM content_items "
        "WHERE workspace_id = ? AND type = 'video' AND status != 'reference' ORDER BY id DESC LIMIT ?",
        (ws, max(1, min(int(limit), 100))),
    )
    out = []
    for row in rows:
        try:
            script = json.loads(row["script_json"] or "{}")
            board = json.loads(row["storyboard_json"] or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(script, dict) or script.get("type") != "storyboard" or not isinstance(board, dict):
            continue
        shots = board.get("shots")
        shot_count = len(shots) if isinstance(shots, list) else (int(shots) if isinstance(shots, int) else 0)
        out.append({
            "content_item_id": row["id"], "product_id": row["product_id"], "title": row["title"],
            "status": row["status"], "ai_disclosed": bool(row["ai_disclosed"]),
            "shots": shot_count, "summary": board.get("summary") or {},
            "disclosure": board.get("disclosure") or {},
        })
    return out


def detail(content_item_id: int, ws: str | None = None) -> dict:
    ws = ws or _ws()
    row = db.query_one(
        "SELECT * FROM content_items WHERE id = ? AND workspace_id = ? AND type = 'video' AND status != 'reference'",
        (int(content_item_id), ws),
    )
    if not row:
        raise NotFound(f"分镜不存在：{content_item_id}", "刷新分镜列表", code="E_M5_STORYBOARD_NOT_FOUND")
    try:
        board = json.loads(row["storyboard_json"] or "{}")
    except (TypeError, ValueError):
        board = {}
    try:
        script = json.loads(row["script_json"] or "{}")
    except (TypeError, ValueError):
        script = {}
    return {
        "content_item": {"id": row["id"], "product_id": row["product_id"], "title": row["title"],
                          "status": row["status"], "ai_disclosed": bool(row["ai_disclosed"])},
        "storyboard": board if isinstance(board, dict) else {},
        "script": script if isinstance(script, dict) else {},
    }


def _csv_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def export(content_item_id: int, ws: str | None = None, actor: str = "m5") -> dict:
    ws = ws or _ws()
    payload = detail(content_item_id, ws)
    board = payload["storyboard"]
    script = payload["script"]
    product_id = payload["content_item"]["product_id"]
    out_dir = settings.EXPORT_DIR / str(product_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    shots = board.get("shots") or []
    disclosure = board.get("disclosure") or {}

    board_name = "storyboard_15.csv"
    with (out_dir / board_name).open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["镜号", "时长(s)", "画面", "运镜", "口播", "字幕", "素材来源", "来源说明", "屏幕字", "AI披露"])
        for shot in shots:
            writer.writerow([
                shot["no"], shot["duration_s"], _csv_cell(shot["visual"]), _csv_cell(shot["camera"]),
                _csv_cell(shot["voiceover"]), _csv_cell(shot["subtitle"]),
                {"stock": "现成素材", "live": "实拍", "gen": "生成"}.get(shot["source"], shot["source"]),
                _csv_cell(shot.get("source_note")), _csv_cell(shot.get("on_screen_text")),
                _csv_cell(disclosure.get("text")),
            ])

    shoot_name = "shoot_list.csv"
    with (out_dir / shoot_name).open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["镜号", "素材来源", "要拍/要生成什么", "时长(s)", "累计(s)"])
        total = 0.0
        for shot in shots:
            total += float(shot["duration_s"])
            writer.writerow([
                shot["no"],
                {"stock": "现成素材", "live": "实拍", "gen": "生成"}.get(shot["source"], shot["source"]),
                _csv_cell(shot.get("source_note") or shot["visual"]),
                shot["duration_s"], round(total, 1),
            ])
        writer.writerow(["合计", "", "", round(total, 1), round(total, 1)])
        writer.writerow(["AI披露", disclosure.get("mode"), disclosure.get("text"), "", ""])

    events.emit(
        "m5.export.storyboard", "content_item", content_item_id,
        {"product_id": product_id, "dir": str(out_dir), "shots": len(shots), "total_duration_s": total},
        actor=actor, workspace_id=ws,
    )
    return {"dir": str(out_dir), "storyboard_csv": str(out_dir / board_name),
            "shoot_list_csv": str(out_dir / shoot_name), "shots": len(shots),
            "total_duration_s": round(total, 1),
            "summary": board.get("summary"), "disclosure": disclosure}
