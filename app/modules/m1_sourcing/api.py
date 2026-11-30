"""W3 货源接入接口：/api/v1/m1/<action>。"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from core import events, workspace
from core.errors import BadRequest
from modules.m1_sourcing import offers as offer_service
from modules.m1_sourcing import service

bp = Blueprint("m1_sourcing", __name__)


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest(
            "请求体必须是 JSON 对象",
            'Content-Type: application/json，body 形如 {"adapter":"own_sheet","ref":{"path":"data/fixtures/own_sheet.csv"}}',
            code="E_BODY",
        )
    return data


@bp.post("/api/v1/m1/upload")
def upload_source_file():
    from datetime import datetime
    from pathlib import Path as _Path
    from config import settings
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        raise BadRequest("缺文件", "form-data 里字段名用 file", code="E_PARAM")
    suffix = _Path(upload.filename).suffix.lower()
    if suffix not in {".csv", ".xlsx", ".xlsm"}:
        raise BadRequest(f"只支持 .csv/.xlsx/.xlsm：{upload.filename}", "旧版 .xls 先在 Excel 里另存为 .xlsx", code="E_SRC_FILE_TYPE")
    target_dir = settings.DATA_DIR / "uploads" / "imports"
    target_dir.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{abs(hash(upload.filename)) % 100000:05d}{suffix}"
    target = target_dir / name
    upload.save(str(target))
    if target.stat().st_size > 30 * 1024 * 1024:
        target.unlink(missing_ok=True)
        raise BadRequest("文件超过 30MB", "拆分文件后再导入", code="E_SRC_FILE_TOO_BIG")
    try:
        stored = str(target.relative_to(settings.ROOT))
    except ValueError:
        stored = str(target)
    return ok({"path": stored, "name": upload.filename, "size": target.stat().st_size})


@bp.get("/api/v1/m1/adapters")
def adapters():
    return ok(service.list_adapters())


@bp.get("/api/v1/m1/fixtures")
def fixtures():
    return ok(service.list_fixtures())


@bp.post("/api/v1/m1/preview_import")
def preview_import():
    body = _body()
    adapter_name = body.get("adapter")
    if not adapter_name:
        raise BadRequest("缺 adapter", "own_sheet / erp / ali1688 三选一", code="E_PARAM")
    ref = body.get("ref")
    if ref in (None, ""):
        raise BadRequest("缺 ref", "自有/ERP 传 {path:'data/fixtures/xxx.csv'}；1688 传链接或 {mode:'fixture'}", code="E_PARAM")
    ws = workspace.resolve_workspace()
    result = service.preview(
        str(adapter_name),
        ref,
        workspace_id=ws,
        overwrite_manual=bool(body.get("overwrite_manual")),
        limit=_limit(body),
    )
    return ok(result, {"next": "确认 summary 里的 create/update 后再调 /api/v1/m1/commit_import"})


@bp.post("/api/v1/m1/commit_import")
def commit_import():
    body = _body()
    adapter_name = body.get("adapter")
    if not adapter_name:
        raise BadRequest("缺 adapter", "own_sheet / erp / ali1688 三选一", code="E_PARAM")
    ref = body.get("ref")
    if ref in (None, ""):
        raise BadRequest("缺 ref", "与预览时传同一个 ref，避免导错文件", code="E_PARAM")
    ws = workspace.resolve_workspace()
    source_refs = body.get("source_refs")
    if source_refs is not None and not isinstance(source_refs, list):
        raise BadRequest("source_refs 必须是数组", "只想导入部分行时传 ['SKU001','SKU002']；不传即全部", code="E_PARAM")
    result = service.commit(
        str(adapter_name),
        ref,
        workspace_id=ws,
        source_refs=source_refs,
        overwrite_manual=bool(body.get("overwrite_manual")),
        limit=_limit(body),
        actor="api",
    )
    return ok(result, {"next": "/api/v1/m2/products?source_type=" + str(body.get("adapter"))})


# ---------------------------------------------------------------- v2 候选池四入口

@bp.post("/api/v1/m1/offers/collect")
def collect_offers():
    body = _body()
    adapter_name = str(body.get("adapter") or "").strip()
    if not adapter_name:
        raise BadRequest("缺 adapter", "ali1688 / manual / pod_sheet / own_sheet / erp 任选", code="E_PARAM")
    ref = body.get("ref")
    if ref in (None, ""):
        raise BadRequest("缺 ref", "链接批量传 {mode:'fixture',urls:[...]}；关键词传 {keyword:'车载'}；文件传 {path:'data/fixtures/own_sheet.csv'}", code="E_PARAM")
    ws = workspace.resolve_workspace()
    result = offer_service.collect(
        adapter_name,
        ref,
        workspace_id=ws,
        actor="api",
        limit=_limit(body),
        persist=bool(body.get("persist", True)),
        source_refs=body.get("source_refs") if isinstance(body.get("source_refs"), list) else None,
    )
    return ok(result, {"next": "候选池 /api/v1/m1/offers；转档 /api/v1/m1/offers/<offer_id>/import"})


@bp.post("/api/v1/m1/offers/preview")
def preview_offers():
    body = _body()
    adapter_name = str(body.get("adapter") or "").strip()
    if not adapter_name:
        raise BadRequest("缺 adapter", "ali1688 / manual / pod_sheet / own_sheet / erp 任选", code="E_PARAM")
    ref = body.get("ref")
    if ref in (None, ""):
        raise BadRequest("缺 ref", "同 /offers/collect", code="E_PARAM")
    ws = workspace.resolve_workspace()
    return ok(offer_service.collect(adapter_name, ref, workspace_id=ws, actor="api", limit=_limit(body), persist=False))


@bp.get("/api/v1/m1/offers")
def list_offers():
    ws = workspace.resolve_workspace()
    return ok(offer_service.list_offers(
        workspace_id=ws,
        status=request.args.get("status") or None,
        q=(request.args.get("q") or "").strip() or None,
        limit=_int_arg("limit", 100),
        offset=_int_arg("offset", 0),
    ))


@bp.get("/api/v1/m1/offers/<offer_id>")
def get_offer(offer_id: str):
    ws = workspace.resolve_workspace()
    return ok(offer_service.get_offer(offer_id, workspace_id=ws))


@bp.post("/api/v1/m1/offers/<offer_id>/status")
def set_offer_status(offer_id: str):
    body = _body()
    status = str(body.get("status") or "").strip()
    if not status:
        raise BadRequest("缺 status", "candidate / shortlisted / picked / rejected", code="E_PARAM")
    ws = workspace.resolve_workspace()
    return ok(offer_service.set_offer_status(offer_id, status, workspace_id=ws, actor="api"))


@bp.post("/api/v1/m1/offers/<offer_id>/import")
def import_offer(offer_id: str):
    ws = workspace.resolve_workspace()
    return ok(offer_service.import_offer(offer_id, workspace_id=ws, actor="api"))


@bp.post("/api/v1/m1/offers/import")
def import_offers():
    body = _body()
    offer_ids = body.get("offer_ids")
    if not isinstance(offer_ids, list) or not offer_ids:
        raise BadRequest("缺 offer_ids", "传 ['68000000068','68000000069']", code="E_PARAM")
    ws = workspace.resolve_workspace()
    return ok(offer_service.import_offers([str(item) for item in offer_ids], workspace_id=ws, actor="api"))


@bp.get("/api/v1/m1/suppliers")
def list_suppliers():
    ws = workspace.resolve_workspace()
    return ok(offer_service.list_suppliers(workspace_id=ws, limit=_int_arg("limit", 200)))


@bp.get("/api/v1/m1/batches")
def list_batches():
    ws = workspace.resolve_workspace()
    return ok(offer_service.list_batches(workspace_id=ws, limit=_int_arg("limit", 50)))


@bp.post("/api/v1/m1/search_by_image")
def search_by_image():
    body = _body()
    adapter_name = body.get("adapter") or "ali1688"
    path = str(body.get("path") or "")
    if not path:
        raise BadRequest("缺 path", "本地图片路径，如 data/uploads/a.jpg（相对项目根）", code="E_PARAM")
    result = service.search_by_image(str(adapter_name), path)
    if not result.get("available"):
        events.emit(
            "sourcing.image_search_unavailable", "adapter", str(adapter_name),
            {"path": path, "reason": result.get("reason")},
            actor="api",
        )
    return ok(result)


def _int_arg(name: str, default: int) -> int:
    raw = request.args.get(name)
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise BadRequest(f"{name} 必须是整数", f"?{name}=<整数>", code="E_PARAM") from exc


def _limit(body: dict) -> int | None:
    raw = body.get("limit")
    if raw in (None, ""):
        return 500
    try:
        return max(1, min(int(raw), 500))
    except (TypeError, ValueError) as exc:
        raise BadRequest("limit 必须是 1~500 的整数", "不传即 500", code="E_PARAM") from exc
