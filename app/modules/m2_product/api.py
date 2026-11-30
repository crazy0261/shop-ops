"""W4 商品档案接口：/api/v1/m2/<action>。"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from flask import Blueprint, jsonify, request, send_file

from core import db, events, workspace
from core.errors import BadRequest, NotFound
from modules.m0_core.exporter import ExportError, write_csv
from modules.m2_product import service, templates

bp = Blueprint("m2_product", __name__)


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _page() -> tuple[int, int]:
    try:
        page = max(1, int(request.args.get("page", 1)))
        size = max(1, min(500, int(request.args.get("size", 50))))
    except (TypeError, ValueError) as exc:
        raise BadRequest("分页参数必须是整数", "?page=1&size=50", code="E_PAGE") from exc
    return page, size


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", 'Content-Type: application/json，body 形如 {"id":1}', code="E_BODY")
    return data


def _int_arg(name: str, required: bool = False, default: int | None = None) -> int | None:
    raw = request.args.get(name)
    if raw in (None, ""):
        if required:
            raise BadRequest(f"缺参数 {name}", f"?{name}=<整数>", code="E_PARAM")
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise BadRequest(f"{name} 必须是整数", f"?{name}=<整数>", code="E_PARAM") from exc


def _flag(name: str) -> bool:
    return str(request.args.get(name) or "").strip().lower() in {"1", "true", "yes", "on"}


def _ids_arg(name: str = "ids") -> list[int] | None:
    raw = str(request.args.get(name) or "").strip()
    if not raw:
        return None
    ids = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if not part.isdigit():
            raise BadRequest(f"{name} 只能是逗号分隔的商品 ID", f"?{name}=1,2,3", code="E_PARAM")
        ids.append(int(part))
    return ids or None


def _query_filters() -> dict:
    """列表和 CSV 共用同一套筛选参数，保证“看到的行”=“导出的行”。"""
    has_image_raw = str(request.args.get("has_image") or "").strip().lower()
    has_image = True if has_image_raw in {"1", "true", "yes"} else (False if has_image_raw in {"0", "no", "false"} else None)
    return {
        "source_type": request.args.get("source_type") or None,
        "status": request.args.get("status") or None,
        "q": (request.args.get("q") or "").strip() or None,
        "has_image": has_image,
        "min_completeness": _int_arg("min_completeness"),
        "max_completeness": _int_arg("max_completeness"),
        "category_id": request.args.get("category") or None,
        "exclude_archived": _flag("exclude_archived"),
        "attention": _flag("attention"),
        "ready_ok": _flag("ready_ok"),
        "unlisted": _flag("unlisted"),
        "stock_state": request.args.get("stock_state") or None,
        "ids": _ids_arg(),
        "sort": request.args.get("sort") or "updated_desc",
    }


# ---------------------------------------------------------------- 商品列表与汇总

@bp.get("/api/v1/m2/products")
def list_products():
    page, size = _page()
    ws = workspace.resolve_workspace()
    rows, total = service.list_products(workspace_id=ws, page=page, size=size, **_query_filters())
    return ok(rows, {"total": total, "page": page, "size": size})


@bp.get("/api/v1/m2/summary")
def summary():
    ws = workspace.resolve_workspace()
    return ok(service.summary(ws))


@bp.get("/api/v1/m2/templates")
def template_list():
    return ok(templates.describe())


# ---------------------------------------------------------------- 商品详情 / CRUD

@bp.get("/api/v1/m2/product")
def product_detail():
    product_id = _int_arg("id", required=True)
    ws = workspace.resolve_workspace()
    return ok(service.get_product(int(product_id), ws))


@bp.post("/api/v1/m2/product_create")
def product_create():
    body = _body()
    ws = workspace.resolve_workspace()
    product = service.create_product(body, workspace_id=ws, actor="api")
    return ok(product, {"next": f"/api/v1/m2/product?id={product['id']}"})


@bp.post("/api/v1/m2/product_update")
def product_update():
    body = _body()
    product_id = body.get("id")
    if product_id in (None, ""):
        raise BadRequest("缺 id", 'body 形如 {"id":1,"patch":{"title":"新标题"}}', code="E_PARAM")
    ws = workspace.resolve_workspace()
    product = service.update_product(
        int(product_id),
        patch=body.get("patch") if isinstance(body.get("patch"), dict) else {},
        fields=body.get("fields") if isinstance(body.get("fields"), dict) else {},
        note=str(body.get("note") or ""),
        workspace_id=ws,
        actor="api",
    )
    return ok(product)


@bp.post("/api/v1/m2/product_status")
def product_status():
    body = _body()
    ids = body.get("ids")
    status = str(body.get("status") or "")
    ws = workspace.resolve_workspace()
    result = service.batch_status(ids, status, workspace_id=ws, actor="api")
    return ok(result)


@bp.get("/api/v1/m2/events")
def product_events():
    product_id = _int_arg("id", required=True)
    ws = workspace.resolve_workspace()
    service.get_product(int(product_id), ws)  # 确认存在/归属
    return ok(service.timeline(int(product_id), ws, limit=_int_arg("limit", default=50) or 50))


@bp.get("/api/v1/m2/field_evidence")
def field_evidence():
    product_id = _int_arg("id", required=True)
    key = (request.args.get("key") or "").strip()
    if not key:
        raise BadRequest("缺 key", "?id=1&key=cost_cny", code="E_PARAM")
    ws = workspace.resolve_workspace()
    return ok(service.field_evidence(int(product_id), key, ws))


@bp.get("/api/v1/m2/guard_check")
def guard_check():
    product_id = _int_arg("id", required=True)
    ws = workspace.resolve_workspace()
    return ok(service.guard_check(int(product_id), ws))


# ---------------------------------------------------------------- 素材

@bp.post("/api/v1/m2/media_attach")
def media_attach():
    body = _body()
    product_id = body.get("product_id")
    if product_id in (None, ""):
        raise BadRequest("缺 product_id", 'body 形如 {"product_id":1,"path":"/tmp/a.jpg","origin":"own","license_note":"..."}', code="E_PARAM")
    ws = workspace.resolve_workspace()
    result = service.attach_media(
        int(product_id),
        workspace_id=ws,
        path=str(body.get("path") or ""),
        origin=str(body.get("origin") or "own"),
        license_note=str(body.get("license_note") or ""),
        kind=str(body.get("kind") or "image"),
        actor="api",
    )
    return ok(result, {"deduped": result["deduped"]})


@bp.get("/api/v1/m2/asset")
def asset_file():
    asset_id = _int_arg("id", required=True)
    ws = workspace.resolve_workspace()
    row = db.query_one(
        "SELECT id, path, kind FROM media_assets WHERE id = ? AND workspace_id = ?",
        (int(asset_id), ws),
    )
    if row is None:
        raise NotFound(f"素材不存在：#{asset_id}", "刷新商品详情页再点；素材可能被外部改动", code="E_ASSET_NOT_FOUND")
    path = Path(row["path"])
    if not path.exists():
        raise NotFound(
            f"素材文件不在磁盘上：{path}",
            "外接硬盘可能没挂载，或文件被移动；重新挂接这张图",
            code="E_ASSET_FILE_MISSING",
        )
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return send_file(path, mimetype=mime, download_name=path.name)


# ---------------------------------------------------------------- 导出 CSV

EXPORT_COLUMNS = [
    ("商品ID", "id"),
    ("来源", "source_type"),
    ("来源编号", "source_ref"),
    ("标题", "title"),
    ("类目", "category_path"),
    ("类目ID", "category_id"),
    ("成本CNY", "cost_cny"),
    ("重量g", "weight_g"),
    ("尺寸", "dims"),
    ("状态", "status"),
    ("完整度", "completeness"),
    ("缺失字段", "missing"),
    ("就绪度", "readiness"),
    ("图片数", "image_count"),
    ("库存单位数", "variant_count"),
    ("库存合计", "stock_total"),
    ("最新Listing", "listing_id"),
    ("测试数据", "is_test"),
    ("更新时间", "updated_at"),
]


@bp.get("/api/v1/m2/export_csv")
def export_csv():
    ws = workspace.resolve_workspace()
    rows = service.export_rows(ws, **_query_filters())
    try:
        info = write_csv(f"商品档案_{ws}", EXPORT_COLUMNS, rows)
    except ExportError as exc:
        raise BadRequest(str(exc), "确认 exports/ 目录可写", code="E_EXPORT") from exc
    events.emit("export.csv", "export", info["name"], {"kind": "products", "rows": info["rows"]}, actor="api", workspace_id=ws)
    return ok(info, {"rows": info["rows"]})
