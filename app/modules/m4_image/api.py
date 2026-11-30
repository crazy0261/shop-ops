"""W7 图文工作台接口：/api/v1/m4/*。

约定（契约第四节）：
- 成功 {"ok":true,"data":...,"meta":{}}；失败 {"ok":false,"error":{code,message,hint}}
- 所有读写带 workspace_id（请求头 X-Workspace-Id 或 ?workspace_id=）
"""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, jsonify, request, send_file

from config import settings
from core import workspace
from core.errors import AppError, BadRequest, NotFound
from core.workspace import WS_ID_RE

from . import media, schema, service, templates

bp = Blueprint("m4_image", __name__)


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _body() -> dict:
    data = request.get_json(silent=True)
    if data is None:
        raise BadRequest("请求体必须是 JSON", 'Content-Type: application/json，body 形如 {"product_id":12}', code="E_M4_BODY")
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", "把参数放进一个 {} 里", code="E_M4_BODY")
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


# ---------------------------------------------------------------- 选品与档案

@bp.get("/api/v1/m4/overview")
def overview():
    return ok(service.overview(), {"mock": service.settings.is_mock})


@bp.post("/api/v1/m4/seed_demo")
def seed_demo():
    data = service.seed_demo()
    return ok(data, {"is_test": 1})


@bp.get("/api/v1/m4/products")
def products():
    rows = service.list_products()
    return ok(rows, {"total": len(rows), "note": "只读 products / product_fields；缺字段在 missing 里显式列出"})


@bp.get("/api/v1/m4/product")
def product():
    pid = request.args.get("product_id", type=int)
    if not pid:
        raise BadRequest("缺少 product_id", "?product_id=12", code="E_M4_PRODUCT_ID")
    return ok(service.product_detail(pid))


@bp.get("/api/v1/m4/templates")
def template_list():
    return ok(templates.describe())


@bp.get("/api/v1/m4/assets")
def assets():
    pid = request.args.get("product_id", type=int)
    rows = service.list_assets(pid)
    return ok(rows, {"total": len(rows)})


@bp.get("/api/v1/m4/asset_file")
def asset_file():
    asset_id = request.args.get("id", type=int)
    if not asset_id:
        raise BadRequest("缺少 id", "?id=资产ID（media_assets.id）", code="E_M4_ASSET_ID")
    ws = workspace.resolve_workspace()
    asset = media.asset_row(asset_id, ws)
    if not asset:
        raise BadRequest(f"素材不存在：{asset_id}", "刷新素材列表", code="E_M4_ASSET_NOT_FOUND")
    path = asset.get("path") or ""
    if not path or path.startswith("mock://") or not media.path_is_under_media(path):
        raise BadRequest(
            "这张素材没有本地文件",
            "演示模式只登记占位记录；配好模型通道重跑后会落 data/media 下",
            code="E_M4_NO_FILE",
        )
    return send_file(path, mimetype=media.media_mime(path), max_age=3600)


# ---------------------------------------------------------------- 计划与生成

@bp.post("/api/v1/m4/plan")
def plan():
    body = _body()
    return ok(service.plan_group(
        product_id=int(body.get("product_id") or 0),
        platform=body.get("platform") or "1:1",
        template_keys=body.get("templates"),
    ))


@bp.post("/api/v1/m4/generate")
def generate():
    body = _body()
    return ok(service.generate_group(
        product_id=int(body.get("product_id") or 0),
        platform=body.get("platform") or "1:1",
        template_keys=body.get("templates"),
    ))


@bp.post("/api/v1/m4/edit")
def edit():
    body = _body()
    return ok(service.edit_asset(
        parent_asset_id=int(body.get("parent_asset_id") or 0),
        region=str(body.get("region") or ""),
        prompt=str(body.get("prompt") or ""),
    ))


# ---------------------------------------------------------------- QA、图组、导出

@bp.post("/api/v1/m4/qa")
def qa():
    body = _body()
    return ok(service.qa_asset(
        asset_id=int(body.get("asset_id") or 0),
        checks=body.get("checks"),
        reviewer=str(body.get("reviewer") or ""),
        note=str(body.get("note") or ""),
    ))


@bp.get("/api/v1/m4/groups")
def groups():
    rows = service.list_groups()
    return ok(rows, {"total": len(rows)})


@bp.get("/api/v1/m4/group")
def group():
    cid = request.args.get("content_item_id", type=int)
    if not cid:
        raise BadRequest("缺少 content_item_id", "?content_item_id=图组ID", code="E_M4_GROUP_ID")
    return ok(service.group_detail(cid))


@bp.get("/api/v1/m4/export_group")
def export_group():
    cid = request.args.get("content_item_id", type=int)
    if not cid:
        raise BadRequest("缺少 content_item_id", "?content_item_id=图组ID", code="E_M4_GROUP_ID")
    return ok(service.export_group(cid))


@bp.get("/api/v1/m4/export_file")
def export_file():
    pid = request.args.get("product_id", type=int)
    name = str(request.args.get("name") or "")
    if not pid or not name:
        raise BadRequest("缺少 product_id / name", "由 export_group 返回的文件名带着这两个参数下载", code="E_M4_EXPORT_FILE")
    base = (Path(settings.EXPORT_DIR) / str(pid)).resolve()
    path = (base / name).resolve()
    if base not in path.parents:
        raise BadRequest("导出文件名越界", "只允许下载 exports/<product_id>/ 下的文件", code="E_M4_EXPORT_PATH")
    if not path.is_file():
        raise NotFound(f"导出文件不存在：{name}", "先点“导出到 exports/”再下载", code="E_M4_EXPORT_MISSING")
    return send_file(path, as_attachment=True, download_name=path.name)
