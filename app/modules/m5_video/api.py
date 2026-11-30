"""W8 视频工作台接口：/api/v1/m5/*。"""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, jsonify, request, send_file

from config import settings
from core import db, workspace
from core.errors import AppError, BadRequest, NotFound
from core.workspace import WS_ID_RE

from modules.m4_image import media

from . import analyze, collect, schema, storyboard, thresholds

bp = Blueprint("m5_video", __name__)


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _body() -> dict:
    data = request.get_json(silent=True)
    if data is None:
        raise BadRequest("请求体必须是 JSON", 'body 形如 {"snapshot":"xxx.json"}', code="E_M5_BODY")
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", "把参数放进一个 {} 里", code="E_M5_BODY")
    return data


def _ws_header() -> str | None:
    raw = request.headers.get("X-Workspace-Id") or request.args.get("workspace_id")
    if raw and not WS_ID_RE.match(raw.strip()):
        raise BadRequest(f"工作区 id 不合法：{raw}", "字母/数字/下划线/短横线，最长 40 字符", code="E_WORKSPACE_BAD_ID")
    return raw.strip() if raw else None


@bp.before_request
def _before():
    schema.ensure()
    _ws_header()


@bp.errorhandler(AppError)
def _err(exc: AppError):
    return jsonify(exc.payload()), exc.http_status


# ---------------------------------------------------------------- 总览与采集

@bp.get("/api/v1/m5/overview")
def overview():
    return ok(collect.overview(), {"mock": collect.settings.is_mock})


@bp.get("/api/v1/m5/snapshots")
def snapshots():
    rows = collect.list_snapshots()
    return ok(rows, {"total": len(rows),
                     "note": "快照是达人精灵公开搜索导出，关键词/时间/条数均可复核"})


@bp.post("/api/v1/m5/collect")
def collect_api():
    body = _body()
    snapshot = str(body.get("snapshot") or "")
    if not snapshot:
        raise BadRequest("缺少 snapshot", "先 GET /api/v1/m5/snapshots 挑一份，再传文件名", code="E_M5_SNAPSHOT")
    result = collect.import_snapshot(
        snapshot=snapshot,
        keyword=body.get("keyword") or None,
        download_covers=bool(body.get("download_covers", True)),
        limit=int(body.get("limit") or 0) or None,
    )
    return ok(result, {"thresholds": thresholds.THRESHOLD_DOC})


@bp.post("/api/v1/m5/dedupe")
def dedupe_api():
    return ok(collect.run_dedupe(), {"thresholds": thresholds.THRESHOLD_DOC})


@bp.get("/api/v1/m5/videos")
def videos():
    try:
        page = max(1, int(request.args.get("page", 1)))
        size = max(1, min(100, int(request.args.get("size", 50))))
    except (TypeError, ValueError) as exc:
        raise BadRequest("分页参数必须是整数", "?page=1&size=50", code="E_M5_PAGE") from exc
    kept = request.args.get("kept", "1") != "0"
    rows, total = collect.list_items(keyword=request.args.get("keyword") or None,
                                     kept_only=kept, page=page, size=size)
    return ok(rows, {"total": total, "page": page, "size": size, "kept_only": kept,
                     "thresholds": thresholds.THRESHOLD_DOC})


@bp.get("/api/v1/m5/cover")
def cover():
    item_id = request.args.get("id", type=int)
    if not item_id:
        raise BadRequest("缺少 id", "?id=视频语料 ID（m5_video_items.id）", code="E_M5_ITEM_ID")
    ws = workspace.resolve_workspace()
    schema.ensure()
    row = db.query_one(
        "SELECT cover_path FROM m5_video_items WHERE id = ? AND workspace_id = ?", (item_id, ws)
    )
    if not row or not row["cover_path"] or not media.path_is_under_media(row["cover_path"]):
        raise BadRequest(
            "这条语料没有本地封面",
            "封面抓取失败已标“数据缺失”；重导时可重试下载，不许拿外链或占位图冒充",
            code="E_M5_NO_COVER",
        )
    return send_file(row["cover_path"], mimetype=media.media_mime(row["cover_path"]), max_age=3600)


# ---------------------------------------------------------------- 拉片

@bp.post("/api/v1/m5/analyze")
def analyze_api():
    body = _body()
    if body.get("video_item_id"):
        return ok(analyze.save_analysis(int(body["video_item_id"])))
    limit = int(body.get("limit") or 5)
    return ok(analyze.analyze_batch(limit))


@bp.get("/api/v1/m5/analyses")
def analyses():
    rows = analyze.list_analyses()
    return ok(rows, {"total": len(rows), "verified_hint": "全部 verified=false，需人工抽检 5 条"})


@bp.get("/api/v1/m5/analysis")
def analysis():
    cid = request.args.get("content_item_id", type=int)
    if not cid:
        raise BadRequest("缺少 content_item_id", "?content_item_id=拉片记录 ID", code="E_M5_ANALYSIS_ID")
    return ok(analyze.get_analysis(cid))


# ---------------------------------------------------------------- 分镜

@bp.post("/api/v1/m5/storyboard")
def storyboard_api():
    body = _body()
    pid = body.get("product_id")
    if not pid:
        raise BadRequest("缺少 product_id", "body 形如 {product_id:1, ref_video_item_id:12}", code="E_M5_PRODUCT_ID")
    return ok(storyboard.generate(
        product_id=int(pid),
        ref_video_item_id=int(body["ref_video_item_id"]) if body.get("ref_video_item_id") else None,
        lang=str(body.get("lang") or "en"),
    ))


@bp.get("/api/v1/m5/storyboards")
def storyboards():
    rows = storyboard.list_storyboards()
    return ok(rows, {"total": len(rows)})


@bp.get("/api/v1/m5/storyboard")
def storyboard_detail():
    cid = request.args.get("content_item_id", type=int)
    if not cid:
        raise BadRequest("缺少 content_item_id", "?content_item_id=分镜 ID", code="E_M5_STORYBOARD_ID")
    return ok(storyboard.detail(cid))


@bp.get("/api/v1/m5/export_storyboard")
def export_storyboard():
    cid = request.args.get("content_item_id", type=int)
    if not cid:
        raise BadRequest("缺少 content_item_id", "?content_item_id=分镜 ID", code="E_M5_STORYBOARD_ID")
    return ok(storyboard.export(cid))


@bp.get("/api/v1/m5/export_file")
def export_file():
    pid = request.args.get("product_id", type=int)
    name = str(request.args.get("name") or "")
    if not pid or not name:
        raise BadRequest("缺少 product_id / name", "由 export_storyboard 返回的文件名带着这两个参数下载", code="E_M5_EXPORT_FILE")
    base = (Path(settings.EXPORT_DIR) / str(pid)).resolve()
    path = (base / name).resolve()
    if base not in path.parents:
        raise BadRequest("导出文件名越界", "只允许下载 exports/<product_id>/ 下的文件", code="E_M5_EXPORT_PATH")
    if not path.is_file():
        raise NotFound(f"导出文件不存在：{name}", "先点“导出分镜”再下载", code="E_M5_EXPORT_MISSING")
    return send_file(path, as_attachment=True, download_name=path.name)
