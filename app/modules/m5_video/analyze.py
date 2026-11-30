"""W8 拉片：把公开视频拆成 钩子(0-3s) / 结构段 / 卖点 / 证据 / CTA，落 content_items.script_json。

诚实边界：
- 没有真实的逐帧/字幕输入时，只做“标题 + 时长 + 平台指标”的规则拆解，producer=rule、verified=false；
- 每条都写清“要人工看片核对哪几秒”，不假装看过画面；
- 真接了 vision/video.analyze 之后，才允许把 verified 改成 true（本包不做自动验片）。
"""

from __future__ import annotations

import json
import re
from typing import Any

from core import db, events, workspace
from core.errors import NotFound

from . import collect, schema

SELLING_LEXICON = (
    (r"water\s?proof|water[- ]resistant|rainproof|防泼水|防水", "防水", "看片中是否有泼水/雨天镜头"),
    (r"\buv\b|sun[- ]resistant|防晒|抗晒", "抗UV", "看片中是否在户外暴晒下展示"),
    (r"fold|collaps|可折叠|折叠", "可折叠", "看 0–3s 或 3–8s 是否有折叠动作"),
    (r"gallon|litre|liter|\b\d+\s?l\b|capacity|容量", "容量", "看片中是否出现装满物件的镜头"),
    (r"lock|snap|锁扣|卡扣", "锁扣", "看片中是否演示开合锁扣"),
    (r"light\s?weight|便携|轻便", "轻量", "看片中是否单手提起"),
    (r"stack|堆叠", "可堆叠", "看片中是否叠放两只"),
    (r"no[- ]drill|免打孔", "免安装", "看片中是否直接挂上墙/门"),
    (r"dust\s?proof|防尘", "防尘", "看片中是否有落灰对比"),
    (r"space[- ]saving|省空间", "省空间", "看片中是否塞进窄缝"),
)

CTA_RE = re.compile(r"(tap to shop|shop now|link in bio|grab yours|get yours|buy now|order now|"
                    r"点击|下单|小黄车|橱窗)", re.I)


def _hashtags(title: str) -> str:
    return " ".join(sorted(set(re.findall(r"#\w+", title or ""))))


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+|\n+", text or "") if s.strip()]


def _windows(duration: float) -> list[tuple[float, float, str]]:
    if duration <= 15:
        return [(0, 3, "钩子"), (3, 6, "展示"), (6, 10, "证据"), (10, max(10, duration), "CTA")]
    if duration <= 30:
        return [(0, 3, "钩子"), (3, 8, "问题/痛点"), (8, 15, "展示"), (15, 24, "证据"), (24, duration, "CTA")]
    return [(0, 3, "钩子"), (3, 10, "问题/痛点"), (10, 20, "展示"), (20, 30, "证据"), (30, duration, "CTA")]


def _hook_type(text: str) -> str:
    low = text.lower()
    if text.endswith("?") or low.startswith(("why", "how", "what", "tired", "struggling", "need")):
        return "提问式"
    if re.search(r"didn'?t expect|finally|actually|can'?t believe|i was wrong", low):
        return "反常识/惊喜"
    if re.search(r"\b\d+\b", text):
        return "数字/清单"
    if re.search(r"stop scrolling|watch this|look at", low):
        return "命令式"
    return "陈述式"


def analyze_item(item: dict) -> dict:
    title = item.get("title") or ""
    duration = float(item.get("duration_s") or 0)
    sentences = _sentences(title)
    hook_text = " ".join(sentences[:2])[:180] if sentences else title[:180]
    points = []
    low = title.lower()
    for pattern, label, verify in SELLING_LEXICON:
        if re.search(pattern, low):
            points.append({"point": label, "claim": "标题里出现相关主张", "how_to_verify": verify})
    cta_match = CTA_RE.search(title)
    windows = _windows(duration)
    structure = []
    for start, end, beat in windows:
        structure.append({
            "window": f"{start:g}–{end:g}s",
            "beat": beat,
            "expect": {
                "钩子": "前 3 秒必须给冲突或结果，否则划走",
                "问题/痛点": "展示真实困扰，不喊口号",
                "展示": "产品全貌 + 关键动作",
                "证据": "尺寸/重量/容量等可核实细节",
                "CTA": "明确下一步，不堆卖点",
            }.get(beat, ""),
        })
    return {
        "producer": "rule",
        "verified": False,
        "verified_note": "规则拆解只依据标题/时长/平台指标；画面结论必须人工抽检后才可信",
        "video": {
            "video_id": item.get("video_id"), "url": item.get("url"),
            "author": item.get("author_handle") or item.get("author_name"),
            "duration_s": duration, "plays": item.get("plays"), "likes": item.get("likes"),
            "pub_time": item.get("pub_time"), "template_key": item.get("template_key"),
        },
        "hook": {"window": "0–3s", "text": hook_text, "type": _hook_type(hook_text),
                 "hashtags": item.get("hashtags") or _hashtags(title)},
        "structure": structure,
        "selling_points": points,
        "proof": {
            "claims_in_caption": [p["claim"] for p in points] or ["标题未给可核实主张"],
            "visual_evidence": "待人工看片：0–3s 是否实物出镜、6–15s 是否有细节/尺寸证据",
            "metric_evidence": {"plays": item.get("plays"), "likes": item.get("likes"),
                                "interaction_rate": item.get("interaction_rate")},
        },
        "cta": {
            "text": cta_match.group(0) if cta_match else "标题里没有明确 CTA",
            "type": "显式" if cta_match else "弱/无",
            "note": "CTA 是否有小黄车/橱窗，需要人工点开原视频确认",
        },
        "todo": "人工抽检：任取 5 条，对照原片核对 0–3s 钩子与 8–15s 证据是否与本表一致",
    }


def _analysis_payload(item: dict, analysis: dict) -> str:
    return json.dumps(analysis, ensure_ascii=False, default=str)


def save_analysis(video_item_id: int, ws: str | None = None, actor: str = "m5") -> dict:
    ws = ws or workspace.resolve_workspace()
    schema.ensure()
    item = db.query_one(
        "SELECT * FROM m5_video_items WHERE id = ? AND workspace_id = ?", (int(video_item_id), ws)
    )
    if not item:
        raise NotFound(f"视频语料不存在：{video_item_id}", "刷新语料库；跨工作区的条目读不到", code="E_M5_ITEM_NOT_FOUND")
    analysis = analyze_item(item)
    payload = _analysis_payload(item, analysis)
    title = f"【拉片】@{item['author_handle'] or item['author_name'] or 'unknown'} · {(item['title'] or '')[:32]}"
    existing = item.get("content_item_id")
    if existing:
        row = db.query_one("SELECT id FROM content_items WHERE id = ? AND workspace_id = ? AND type = 'video'",
                           (int(existing), ws))
        if row:
            db.execute(
                "UPDATE content_items SET title = ?, script_json = ?, status = 'reference' WHERE id = ?",
                (title, payload, int(existing)),
            )
            content_id = int(existing)
        else:
            content_id = _insert_analysis(ws, item, title, payload)
    else:
        content_id = _insert_analysis(ws, item, title, payload)
    db.execute("UPDATE m5_video_items SET content_item_id = ? WHERE id = ? AND workspace_id = ?",
               (content_id, int(video_item_id), ws))
    events.emit(
        "m5.analyze.done", "content_item", content_id,
        {"video_item_id": int(video_item_id), "hook_type": analysis["hook"]["type"],
         "selling_points": len(analysis["selling_points"]), "verified": False},
        actor=actor, workspace_id=ws,
    )
    return {"content_item_id": content_id, "video_item_id": int(video_item_id), "analysis": analysis}


def _insert_analysis(ws: str, item: dict, title: str, payload: str) -> int:
    return db.execute(
        "INSERT INTO content_items (workspace_id, product_id, type, title, script_json, storyboard_json, "
        "asset_ids_json, status, ai_disclosed) VALUES (?, NULL, 'video', ?, ?, NULL, NULL, 'reference', 0)",
        (ws, title, payload),
    )


def analyze_batch(limit: int = 20, ws: str | None = None, actor: str = "m5") -> dict:
    ws = ws or workspace.resolve_workspace()
    schema.ensure()
    rows = db.query(
        "SELECT id FROM m5_video_items WHERE workspace_id = ? AND kept = 1 AND content_item_id IS NULL "
        "ORDER BY score DESC, id DESC LIMIT ?", (ws, max(1, min(int(limit), 50))),
    )
    ids = []
    for row in rows:
        result = save_analysis(row["id"], ws, actor=actor)
        ids.append({"video_item_id": row["id"], "content_item_id": result["content_item_id"]})
    return {"analyzed": len(ids), "items": ids,
            "note": "规则拆解，全部 verified=false；要人工抽检 5 条再用于拍摄参考"}


def list_analyses(ws: str | None = None, limit: int = 50) -> list[dict]:
    ws = ws or workspace.resolve_workspace()
    schema.ensure()
    rows = db.query(
        "SELECT id, title, script_json, status, ai_disclosed FROM content_items "
        "WHERE workspace_id = ? AND type = 'video' AND status = 'reference' ORDER BY id DESC LIMIT ?",
        (ws, max(1, min(int(limit), 200))),
    )
    out = []
    for row in rows:
        payload = json.loads(row["script_json"] or "{}")
        out.append({
            "content_item_id": row["id"], "title": row["title"], "verified": payload.get("verified", False),
            "video": payload.get("video", {}), "hook": payload.get("hook", {}),
            "selling_points": len(payload.get("selling_points", [])), "cta": payload.get("cta", {}),
            "analysis": payload,
        })
    return out


def get_analysis(content_item_id: int, ws: str | None = None) -> dict:
    ws = ws or workspace.resolve_workspace()
    row = db.query_one(
        "SELECT * FROM content_items WHERE id = ? AND workspace_id = ? AND type = 'video' AND status = 'reference'",
        (int(content_item_id), ws),
    )
    if not row:
        raise NotFound(f"拉片记录不存在：{content_item_id}", "先在语料库点“拉片”", code="E_M5_ANALYSIS_NOT_FOUND")
    return {"content_item_id": row["id"], "title": row["title"],
            "analysis": json.loads(row["script_json"] or "{}")}


def pick_reference(video_item_id: int, ws: str | None = None) -> dict:
    """给分镜用的参考：只取结构，不复用画面。"""
    ws = ws or workspace.resolve_workspace()
    item = db.query_one("SELECT * FROM m5_video_items WHERE id = ? AND workspace_id = ?", (int(video_item_id), ws))
    if not item:
        raise NotFound(f"视频语料不存在：{video_item_id}", "刷新语料库", code="E_M5_ITEM_NOT_FOUND")
    analysis = None
    if item.get("content_item_id"):
        row = db.query_one("SELECT script_json FROM content_items WHERE id = ? AND workspace_id = ?",
                           (int(item["content_item_id"]), ws))
        if row:
            analysis = json.loads(row["script_json"] or "{}")
    return {"item": item, "analysis": analysis}


def serialize_item(item: dict) -> dict[str, Any]:
    return {key: item.get(key) for key in (
        "id", "video_id", "url", "author_handle", "author_name", "duration_s", "plays", "likes",
        "pub_time", "title", "template_key", "cover_path", "phash", "license_note",
    )}
