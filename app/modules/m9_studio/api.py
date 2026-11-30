"""P4 视频侧接口：/api/v1/m6/*（采集、视频库、生产单）。

与旧 W9 的 /api/v1/m6/status 等路径不冲突；旧接口保留为回归兼容。
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from flask import Blueprint, Response, jsonify, request, send_file

from core import db, workspace
from core.errors import BadRequest, NotFound
from modules.m0_core.exporter import write_csv
from modules.m9_studio import collect, production, schema
from modules.m9_studio import snapshot_files as snapshot_fs

bp = Blueprint("m9_studio", __name__)


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _ws() -> str:
    return workspace.resolve_workspace()


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", 'Content-Type: application/json', code="E_M6_BODY")
    return data


def _page() -> tuple[int, int]:
    try:
        page = max(1, int(request.args.get("page", 1)))
        size = max(1, min(200, int(request.args.get("size", 50))))
    except (TypeError, ValueError) as exc:
        raise BadRequest("分页参数必须是整数", "?page=1&size=50", code="E_M6_PAGE") from exc
    return page, size


def _filters() -> dict:
    """只收白名单参数；非法值不拼 SQL，交给 collect 侧忽略。"""
    filters = {
        "q": (request.args.get("q") or request.args.get("keyword") or "").strip(),
        "category": (request.args.get("category") or "").strip(),
        "cover": (request.args.get("cover") or "all").strip(),
        "product": (request.args.get("product") or "all").strip(),
        "dedupe": (request.args.get("dedupe") or "all").strip(),
        "sort": (request.args.get("sort") or "plays").strip(),
        "order": (request.args.get("order") or "desc").strip(),
    }
    snapshot_id = request.args.get("snapshot_id", type=int)
    if snapshot_id:
        filters["snapshot_id"] = snapshot_id
    for key in ("min_plays", "min_likes"):
        value = request.args.get(key)
        if value not in (None, ""):
            filters[key] = value
    return filters


def _csv_cell(value) -> str:
    if value is None:
        return ""
    text = str(value)
    if text[:1] in ("=", "+", "-", "@"):
        return "'" + text
    return text


@bp.before_request
def _before():
    schema.ensure()


# ---------------------------------------------------------------- 采集与视频库

@bp.get("/api/v1/m6/video_status")
def video_status():
    ws = _ws()
    return ok(collect.status(ws), {"workspace_id": ws, "mode": "public_snapshot"})


@bp.post("/api/v1/m6/video_sync")
def video_sync():
    ws = _ws()
    return ok(collect.sync_legacy(ws), {"workspace_id": ws, "mode": "public_snapshot"})


@bp.get("/api/v1/m6/video_snapshots")
def video_snapshots():
    ws = _ws()
    rows = collect.list_snapshots(ws)
    return ok(rows, {"workspace_id": ws, "total": len(rows)})


@bp.get("/api/v1/m6/snapshot_files")
def snapshot_files():
    """data/collect 下的文件收件箱；已导入的文件带 snapshot_id。"""
    ws = _ws()
    files = snapshot_fs.list_files()
    existing = {
        (row.get("keyword") or "", row.get("snapshot_ref") or ""): row
        for row in db.query(
            "SELECT id, keyword, snapshot_ref, status, imported_count, kept_count FROM video_snapshots WHERE workspace_id=?",
            (ws,),
        )
    }
    for item in files:
        match = existing.get((item["keyword_guess"], item["name"]))
        if not match:
            match = next((v for k, v in existing.items() if k[1] == item["name"]), None)
        item["snapshot_id"] = match.get("id") if match else None
        item["imported_count"] = match.get("imported_count") if match else 0
        item["kept_count"] = match.get("kept_count") if match else 0
        if item.get("error"):
            item["status"] = "bad"
        elif match:
            item["status"] = "imported"
        else:
            item["status"] = "new"
    return ok(files, {"workspace_id": ws, "total": len(files),
                      "dir": str(snapshot_fs.collect_dir())})


@bp.post("/api/v1/m6/snapshot_upload")
def snapshot_upload():
    """上传 JSON 到 data/collect；只接收 .json，同名不覆盖。"""
    ws = _ws()
    upload = request.files.get("file")
    if not upload:
        raise BadRequest("缺少 file", "multipart/form-data 里带一个 .json", code="E_COLLECT_UPLOAD")
    result = snapshot_fs.save_upload(upload)
    return ok(result, {"workspace_id": ws, "dir": str(snapshot_fs.collect_dir())})


@bp.post("/api/v1/m6/collect_snapshot")
def collect_snapshot():
    ws = _ws()
    body = _body()
    ref = str(body.get("snapshot") or "").strip()
    if not ref:
        raise BadRequest("缺少 snapshot", "从快照列表选一个文件名，如 storage_box_us_p1_raw.json", code="E_COLLECT_SNAPSHOT")
    return ok(collect.import_snapshot(
        ws, ref, keyword=body.get("keyword"), limit=int(body.get("limit") or 0) or None,
        download_covers=bool(body.get("download_covers", True)),
    ), {"workspace_id": ws, "mode": "public_snapshot"})


@bp.post("/api/v1/m6/collect_url")
def collect_url():
    """没有真实 TikTok 采集适配器时，只落失败，不写任何指标。"""
    ws = _ws()
    body = _body()
    url = str(body.get("url") or "").strip()
    if not url:
        raise BadRequest("缺少 url", "粘贴单条 TikTok 链接", code="E_COLLECT_URL")
    row = collect.record_failure(ws, keyword=str(body.get("keyword") or "single_link"),
                                 error_code="E_COLLECT_NO_ADAPTER",
                                 error_message="单链接采集适配器未接入真实凭证；本条没有指标，未编造",
                                 snapshot_ref=url[:160])
    return ok(row, {"workspace_id": ws, "mode": "failed", "note": "失败已落 error_code/error_message"})


@bp.get("/api/v1/m6/video_items")
def video_items():
    ws = _ws()
    page, size = _page()
    filters = _filters()
    rows, total = collect.list_items(ws, page=page, size=size, filters=filters)
    return ok(rows, {"workspace_id": ws, "total": total, "page": page, "size": size, "filters": filters})


@bp.get("/api/v1/m6/video_facets")
def video_facets():
    ws = _ws()
    return ok(collect.facets(ws), {"workspace_id": ws})


@bp.get("/api/v1/m6/video_export")
def video_export():
    ws = _ws()
    filters = _filters()
    rows = collect.export_rows(ws, filters)
    columns = [
        ("item_id", "id"), ("video_id", "video_id"), ("链接", "url"), ("作者", "author_name"),
        ("粉丝", "fans_cnt"), ("标题", "title"), ("播放", "plays"), ("点赞", "likes"),
        ("评论", "comments"), ("分享", "shares"), ("收藏", "collects"),
        ("互动率", "interaction_rate"), ("时长s", "duration_s"), ("发布时间", "pub_time"),
        ("商品ID", "product_id"), ("商品标题", "product_title"), ("价格", "product_price"),
        ("币种", "product_currency"), ("类目", "category_name"), ("封面状态", "cover_state"),
        ("封面来源", "cover_source"), ("封面备注", "cover_note"),
        ("去重状态", "dedupe_state"), ("去重原因", "dedupe_reason"), ("采集时间", "collected_at"),
        ("来源", "source"), ("许可说明", "license_note"),
    ]

    def cell(row: dict, key: str) -> str:
        if key == "cover_state":
            return "有" if row.get("cover_exists") else "缺封面"
        if key == "cover_source":
            if not row.get("cover_exists"):
                return "缺封面"
            return "临时首帧" if row.get("cover_source") == "first_frame" else "TikTok封面"
        if key == "cover_note":
            if not row.get("cover_exists"):
                return "；".join(x for x in (row.get("error_code"), row.get("error_message")) if x)
            if row.get("cover_source") == "first_frame":
                return "临时封面：视频首帧截图，非官方封面"
            return ""
        if key == "dedupe_state":
            if row.get("kept") == 1:
                return "保留"
            return "重复" if row.get("dup_of") else "配额剔除"
        return _csv_cell(row.get(key))

    buffer = io.StringIO()
    writer = csv.writer(buffer, quoting=csv.QUOTE_MINIMAL)
    writer.writerow([header for header, _ in columns])
    for row in rows:
        writer.writerow([cell(row, key) for _, key in columns])
    from datetime import datetime
    filename = f"tiktok_collect_{datetime.now():%Y%m%d_%H%M}.csv"
    return Response(
        "\ufeff" + buffer.getvalue(),
        content_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@bp.post("/api/v1/m6/cover_backfill")
def cover_backfill():
    ws = _ws()
    body = request.get_json(silent=True) or {}
    limit = int(body.get("limit") or 40)
    return ok(collect.cover_backfill(ws, limit=limit), {"workspace_id": ws, "mode": "best_effort"})


@bp.post("/api/v1/m6/dedupe_run")
def dedupe_run():
    ws = _ws()
    return ok(collect.run_dedupe(ws, actor="api", emit_event=True, refresh=True), {"workspace_id": ws})


@bp.get("/api/v1/m6/video_item")
def video_item():
    ws = _ws()
    item_id = request.args.get("id", type=int)
    if not item_id:
        raise BadRequest("缺少 id", "?id=video_items.id", code="E_VIDEO_ITEM_ID")
    return ok(collect.get_item(ws, item_id), {"workspace_id": ws})


@bp.get("/api/v1/m6/video_cover")
def video_cover():
    ws = _ws()
    item_id = request.args.get("id", type=int)
    if not item_id:
        raise BadRequest("缺少 id", "?id=video_items.id", code="E_VIDEO_ITEM_ID")
    path = collect.cover_path(ws, item_id)
    return send_file(path, max_age=0, conditional=True)


@bp.get("/api/v1/m6/video_file")
def video_file():
    """回传成片的本地播放：只允许 data/media/videos 下的文件。"""
    ws = _ws()
    video_id = request.args.get("id", type=int)
    if not video_id:
        raise BadRequest("缺少 id", "?id=generated_videos.id", code="E_VIDEO_FILE_ID")
    row = db.query_one(
        "SELECT id, path, filename FROM generated_videos WHERE workspace_id=? AND id=?",
        (ws, video_id),
    )
    if not row or not row.get("path"):
        raise NotFound("这条成片没有本地文件", "视频还在外部工具里；先回传 MP4 再播放")
    from config import settings

    root = (Path(settings.DATA_DIR) / "media" / "videos").resolve()
    path = Path(str(row["path"])).resolve()
    if root not in path.parents or not path.is_file():
        raise BadRequest("成片路径不在允许目录", "只播放 data/media/videos 下的回传文件", code="E_VIDEO_PATH")
    return send_file(path, conditional=True, max_age=3600)


@bp.get("/api/v1/m6/video_cases")
def video_cases():
    ws = _ws()
    rows = collect.list_cases(ws)
    return ok(rows, {"workspace_id": ws, "total": len(rows),
                     "credibility_note": "规则从公开元数据推断，未逐帧审看；不能声称看过画面"})


@bp.get("/api/v1/m6/patterns")
def patterns():
    ws = _ws()
    rows = collect.list_patterns(ws)
    return ok(rows, {"workspace_id": ws, "total": len(rows),
                     "credibility_note": "支持数与中位指标来自 top 12 案例；规则推断，未逐帧"})


@bp.post("/api/v1/m6/patterns_rebuild")
def patterns_rebuild():
    ws = _ws()
    return ok({"cases": collect.refresh_cases(ws), "patterns": collect.rebuild_patterns(ws)},
              {"workspace_id": ws})


# ---------------------------------------------------------------- 生产单

@bp.get("/api/v1/m6/studio_status")
def studio_status():
    ws = _ws()
    return ok(production.status(ws), {"workspace_id": ws, "mode": "sandbox", "is_test": 1})


@bp.post("/api/v1/m6/studio_seed_demo")
def studio_seed_demo():
    ws = _ws()
    return ok(production.seed_demo(ws, actor="api"), {"workspace_id": ws, "mode": "sandbox"})


@bp.get("/api/v1/m6/productions")
def productions():
    ws = _ws()
    page, size = _page()
    rows, total = production.list_productions(ws, request.args.get("stage"), page, size)
    return ok(rows, {"workspace_id": ws, "total": total, "page": page, "size": size})


@bp.get("/api/v1/m6/production")
def production_one():
    ws = _ws()
    pid = request.args.get("id", type=int)
    if not pid:
        raise BadRequest("缺少 id", "?id=productions.id", code="E_PRODUCTION_ID")
    return ok(production.get_production(ws, pid), {"workspace_id": ws})


@bp.post("/api/v1/m6/production_create")
def production_create():
    ws = _ws()
    return ok(production.create_production(ws, _body(), actor="api"), {"workspace_id": ws})


@bp.get("/api/v1/m6/directions")
def directions():
    ws = _ws()
    pid = request.args.get("production_id", type=int)
    if not pid:
        raise BadRequest("缺少 production_id", "?production_id=1", code="E_PRODUCTION_ID")
    prod = production.get_production(ws, pid)
    return ok(prod.get("directions") or [], {"workspace_id": ws, "production_id": pid})


@bp.post("/api/v1/m6/direction_select")
def direction_select():
    ws = _ws()
    return ok(production.select_direction(ws, _body(), actor="api"), {"workspace_id": ws})


@bp.post("/api/v1/m6/prompt_create")
def prompt_create():
    ws = _ws()
    return ok(production.create_prompt(ws, _body(), actor="api"), {"workspace_id": ws})


@bp.get("/api/v1/m6/prompts")
def prompts():
    ws = _ws()
    pid = request.args.get("production_id", type=int)
    if not pid:
        raise BadRequest("缺少 production_id", "?production_id=1", code="E_PRODUCTION_ID")
    return ok(production.get_production(ws, pid).get("prompts") or [], {"workspace_id": ws})


@bp.post("/api/v1/m6/prompt_check")
def prompt_check():
    ws = _ws()
    return ok(production.check_prompt(ws, _body(), actor="api"), {"workspace_id": ws})


@bp.post("/api/v1/m6/qc_confirm")
def qc_confirm():
    ws = _ws()
    return ok(production.qc_confirm(ws, _body(), actor="api"), {"workspace_id": ws})


@bp.post("/api/v1/m6/generation_submit")
def generation_submit():
    ws = _ws()
    return ok(production.generation_submit(ws, _body(), actor="api"), {"workspace_id": ws})


@bp.post("/api/v1/m6/video_return")
def video_return():
    ws = _ws()
    if "file" in request.files:
        upload = request.files["file"]
        if not upload.filename:
            raise BadRequest("上传文件没有文件名", "选一个 MP4/MOV", code="E_VIDEO_FILE")
        from config import settings
        target = Path(settings.DATA_DIR) / "media" / "videos" / "_upload"
        target.mkdir(parents=True, exist_ok=True)
        safe = Path(upload.filename).name
        path = target / f"{int(__import__('time').time())}_{safe}"
        upload.save(path)
        body = request.form.to_dict()
        body["path"] = str(path)
        body["filename"] = safe
        body["watermark_checked"] = str(body.get("watermark_checked") or "").lower() in ("1", "true", "yes", "on")
    else:
        body = _body()
        body["watermark_checked"] = bool(body.get("watermark_checked"))
    body["production_id"] = body.get("production_id") or request.form.get("production_id")
    if not body.get("production_id"):
        raise BadRequest("缺少 production_id", "表单/JSON 都要带", code="E_PRODUCTION_ID")
    return ok(production.return_video(ws, body, actor="api"), {"workspace_id": ws})


@bp.post("/api/v1/m6/video_review")
def video_review():
    ws = _ws()
    return ok(production.review_video(ws, _body(), actor="api"), {"workspace_id": ws})


@bp.get("/api/v1/m6/storyboards")
def storyboards():
    ws = _ws()
    pid = request.args.get("production_id", type=int)
    if not pid:
        raise BadRequest("缺少 production_id", "?production_id=1", code="E_PRODUCTION_ID")
    return ok(production.storyboard(ws, pid), {"workspace_id": ws, "template": "15 shots"})


@bp.get("/api/v1/m6/export_storyboard")
def export_storyboard():
    ws = _ws()
    pid = request.args.get("production_id", type=int)
    if not pid:
        raise BadRequest("缺少 production_id", "?production_id=1", code="E_PRODUCTION_ID")
    rows, headers = production.export_storyboard(ws, pid)
    path = write_csv(f"storyboard_{pid}", rows, headers)
    return send_file(path, as_attachment=True, download_name=Path(path).name)


@bp.post("/api/v1/m6/production_publish_handoff")
def production_publish_handoff():
    ws = _ws()
    body = _body()
    pid = int(body.get("production_id") or 0)
    if not pid:
        raise BadRequest("缺少 production_id", "从生产单详情取", code="E_PRODUCTION_ID")
    prod = production.get_production(ws, pid)
    if prod["stage"] not in ("publish", "done"):
        raise BadRequest("生产单还没到 publish", "先完成诊断判定 pass", code="E_STATE")
    video = next((v for v in prod.get("videos") or [] if v.get("status") == "valid"), None)
    if not video:
        raise BadRequest("没有合格成片", "先回传并通过校验", code="E_VIDEO_NOT_VALID")
    prompt = next((p for p in prod.get("prompts") or [] if p.get("id") == prod.get("prompt_id")), None)
    sections = (prompt or {}).get("sections") or {}
    try:
        from modules.m10_publish import plans
        plan = plans.create_plan(ws, {
            "content_type": "video",
            "platform": "tiktok",
            "account_handle": body.get("account_handle") or "demo_us_01",
            "product_id": prod["product_id"],
            "product_name": prod.get("product_title") or "Demo product",
            "media": [{"path": video["path"], "sha256": video["sha256"], "kind": "video",
                       "width": video.get("width"), "height": video.get("height"),
                       "duration_s": video.get("duration_s")}],
            "caption": body.get("caption") or (sections.get("hook") or "Demo video"),
            "translation_zh": body.get("translation_zh") or "",
            "hashtags": body.get("hashtags") or ["#TikTokShop", "#Demo"],
            "music_mode": "original",
            "commercial_disclosure": "paid partnership" if body.get("commercial_disclosure") else "none",
            "ai_label": "AI-generated",
            "scheduled_at": body.get("scheduled_at"),
            "scheduled_timezone": body.get("scheduled_timezone") or "America/Los_Angeles",
            "source_production_id": pid,
        }, actor="api")
    except ImportError as exc:
        raise BadRequest("发布模块尚未加载", "重启 8790 后再试", code="E_PUBLISH_MODULE") from exc
    return ok({"production_id": pid, "plan": plan}, {"workspace_id": ws})
