"""P3 API：/api/v1/m5/reference_* + /api/v1/m5/studio/*。

统一信封 {ok,data,meta} / {ok:false,error{code,message,hint}}；所有读写用
`X-Workspace-Id` / `?workspace_id=`（core.workspace.resolve_workspace）。
"""

from __future__ import annotations

import json
from pathlib import Path

from flask import Blueprint, jsonify, request, send_file

from config import settings
from core import db
from core.errors import AppError, BadRequest, NotFound
from core.workspace import resolve_workspace
from modules.m0_core import queue
from modules.m5_studio import ig_collector, ig_login_flow, reference, schema, studio

ig_collector.register()

bp = Blueprint("m5_studio", __name__, url_prefix="/api/v1/m5")


@bp.before_request
def _ensure():
    schema.ensure()


def _payload() -> dict:
    body = request.get_json(silent=True)
    if body is None:
        body = {}
    if not isinstance(body, dict):
        raise BadRequest("请求体必须是 JSON 对象", "按接口字段传对象；不要发数组/纯文本")
    return body


def _ok(data, **meta):
    return jsonify({"ok": True, "data": data, "meta": meta})


def _ws() -> str:
    return resolve_workspace()


def _arg_int(name: str, required: bool = False) -> int | None:
    raw = request.args.get(name)
    if raw in (None, ""):
        if required:
            raise BadRequest(f"缺参数 {name}", "URL 里补 ?id=<数字>")
        return None
    try:
        return int(raw)
    except ValueError as exc:
        raise BadRequest(f"{name} 必须是整数", "检查 URL 参数") from exc


@bp.errorhandler(AppError)
def _app_error(exc: AppError):
    return jsonify(exc.payload()), exc.http_status


# ---------------------------------------------------------------- reference

@bp.get("/reference_collections")
def reference_collections():
    return _ok(reference.list_collections(ws=_ws()))


@bp.post("/reference_collection_create")
def reference_collection_create():
    return _ok(reference.create_collection(_payload(), ws=_ws()))


@bp.get("/reference_collection")
def reference_collection():
    cid = _arg_int("id", required=True)
    return _ok(reference.get_collection(cid, ws=_ws()))


@bp.post("/reference_import")
def reference_import():
    return _ok(reference.import_batch(_payload(), ws=_ws()))


@bp.post("/reference_open")
def reference_open():
    return _ok(reference.open_url(_payload(), ws=_ws()))


@bp.get("/reference_items")
def reference_items():
    return _ok(reference.list_items(request.args.to_dict(), ws=_ws()))


@bp.get("/reference_item")
def reference_item():
    iid = _arg_int("id", required=True)
    return _ok(reference.item_detail(iid, ws=_ws()))


@bp.post("/reference_tag")
def reference_tag():
    return _ok(reference.tag_item(_payload(), ws=_ws()))


@bp.post("/reference_decision")
def reference_decision():
    return _ok(reference.decide(_payload(), ws=_ws()))


@bp.get("/reference_duplicates")
def reference_duplicates():
    return _ok(reference.list_duplicates(ws=_ws()))


@bp.get("/reference_stats")
def reference_stats():
    return _ok(reference.reference_meta(ws=_ws()))


@bp.get("/reference_file")
def reference_file():
    iid = _arg_int("id", required=True)
    path, mime = reference.file_path(iid, ws=_ws())
    return send_file(path, mimetype=mime, conditional=True, max_age=3600)


@bp.get("/reference_export")
def reference_export():
    data = reference.export_items(request.args.to_dict(), ws=_ws())
    if request.args.get("download") in ("1", "true"):
        return send_file(data["path"], mimetype="text/csv", as_attachment=True,
                         download_name=Path(data["path"]).name)
    return _ok(data)


# ---------------------------------------------------------------- ins 采集器

@bp.get("/ig_status")
def ig_status():
    return _ok(ig_collector.status())


@bp.post("/ig_login")
def ig_login():
    """页面内登录小号：第一次传 username/password；要 2FA 时再传 pending_id/code。

    密码只在内存里用一次，不落盘、不打日志。
    """
    body = _payload()
    if body.get("pending_id"):
        return _ok(ig_login_flow.submit_code(body.get("pending_id"), body.get("code")))
    return _ok(ig_login_flow.login(body.get("username"), body.get("password")))


@bp.post("/ig_collect")
def ig_collect():
    """建采集集 + 入队。页面拿到 task_id 轮询进度。"""
    body = _payload()
    mode = str(body.get("mode") or "hashtag").strip().lower()
    if mode not in {"hashtag", "profile"}:
        raise BadRequest(f"不支持的采集模式：{mode}", "mode 只能是 hashtag 或 profile")
    targets = ig_collector._normalize_targets(body.get("targets") or body.get("target"))
    limit = max(1, min(int(body.get("limit") or 50), ig_collector.MAX_LIMIT))
    min_likes = max(0, int(body.get("min_likes") or 0))

    cid = body.get("collection_id")
    if cid:
        reference.get_collection(int(cid), ws=_ws())
        cid = int(cid)
    else:
        label = "#" if mode == "hashtag" else "@"
        name = body.get("collection_name") or f"{label}{' / '.join(targets[:2])} · 采集 {limit} 条"
        cid = reference.create_collection({
            "name": name,
            "keyword": targets[0],
            "source": f"ig_instaloader_{mode}",
        }, ws=_ws())["id"]

    payload = {"mode": mode, "targets": targets, "limit": limit, "min_likes": min_likes,
               "collection_id": cid}

    if not settings.WORKER_ENABLED:
        result = ig_collector.collect(payload, ws=_ws())
        return _ok({"collection_id": cid, "task_id": None, "sync": True, "result": result})

    task = queue.enqueue(ig_collector.TASK_TYPE, payload, workspace_id=_ws())
    return _ok({"collection_id": cid, "task_id": task.get("id"),
                "collection": reference.get_collection(cid, ws=_ws())})


@bp.get("/ig_task")
def ig_task():
    tid = _arg_int("id", required=True)
    task = queue.get_task(tid, workspace_id=_ws())
    if not task:
        raise NotFound(f"采集任务不存在：{tid}", "刷新页面，重新发起采集")
    return _ok(task)


@bp.post("/reference_to_studio")
def reference_to_studio():
    body = _payload()
    iid = body.get("item_id") or body.get("id")
    if not iid:
        raise BadRequest("缺 item_id", "从参考库选一条样本")
    item = reference.get_item(int(iid), ws=_ws())
    product_id = body.get("product_id")
    url = reference._studio_url(item, product_id)
    reference.mark_converted(int(iid), ws=_ws())
    return _ok({"item": item, "studio_url": url, "rule": "参考原图不进图组；先生成/改图，过六项 QA 才可进组"})


# ---------------------------------------------------------------- ins素材库

@bp.get("/items")
def image_library_items():
    ws = _ws()
    args = request.args.to_dict()
    refs = reference.list_items({**args, "limit": args.get("limit") or 40}, ws=ws)
    sets = studio.list_sets({}, ws=ws)["sets"]
    return _ok({"items": refs["items"], "total": refs["total"], "sets": sets,
                "notes": ["源图来自 Instagram 参考库；版权四档见每张卡。",
                          "热度只用于选图顺序，不进发布决策。",
                          "参考原图不能直接发布；进图组前必须重新生成/改图。"]})


@bp.get("/item_groups")
def image_library_groups():
    return _ok(studio.list_sets(request.args.to_dict(), ws=_ws()))


# ---------------------------------------------------------------- studio

@bp.get("/studio/accounts")
def studio_accounts():
    return _ok(studio.list_accounts(ws=_ws()))


@bp.get("/studio/products")
def studio_products():
    return _ok(studio.list_products(ws=_ws(), query_args=request.args.to_dict()))


@bp.get("/studio/product")
def studio_product():
    pid = _arg_int("id", required=True)
    return _ok(studio.get_product(pid, ws=_ws()))


@bp.get("/studio/product_brief")
def studio_product_brief():
    pid = _arg_int("product_id", required=True)
    return _ok(studio.product_brief(pid, ws=_ws()))


@bp.post("/studio/product_sync")
def studio_product_sync():
    return _ok(studio.sync_product(_payload(), ws=_ws()))


@bp.get("/studio/context")
def studio_context():
    return _ok(studio.context(request.args.to_dict(), ws=_ws()))


@bp.post("/studio/conversation_bind")
def studio_conversation_bind():
    return _ok(studio.bind_conversation(_payload(), ws=_ws()))


@bp.post("/studio/demo_bases")
def studio_demo_bases():
    return _ok(studio.seed_demo_bases(_payload(), ws=_ws()))


@bp.post("/studio/batch_create")
def studio_batch_create():
    return _ok(studio.create_batch(_payload(), ws=_ws()))


@bp.get("/studio/batch")
def studio_batch():
    bid = _arg_int("id", required=True)
    return _ok(studio.get_batch(bid, ws=_ws()))


@bp.get("/studio/batches")
def studio_batches():
    return _ok(studio.list_batches(request.args.to_dict(), ws=_ws()))


@bp.get("/assets")
def studio_assets():
    return _ok(studio.list_assets(request.args.to_dict(), ws=_ws()))


@bp.get("/asset_file")
def studio_asset_file():
    aid = _arg_int("id", required=True)
    path, mime = studio.asset_file(aid, ws=_ws())
    return send_file(path, mimetype=mime, conditional=True, max_age=3600)


@bp.post("/qa")
def studio_qa():
    return _ok(studio.submit_qa(_payload(), ws=_ws()))


@bp.post("/edit")
def studio_edit():
    return _ok(studio.edit_asset(_payload(), ws=_ws()))


@bp.get("/sets")
def studio_sets():
    return _ok(studio.list_sets(request.args.to_dict(), ws=_ws()))


@bp.get("/set")
def studio_set():
    sid = _arg_int("id", required=True)
    return _ok(studio.get_set(sid, ws=_ws()))


@bp.post("/set_create")
def studio_set_create():
    return _ok(studio.create_set(_payload(), ws=_ws()))


@bp.post("/set_reorder")
def studio_set_reorder():
    return _ok(studio.reorder_set(_payload(), ws=_ws()))


@bp.get("/export_group")
def studio_export_group():
    data = studio.export_group(request.args.to_dict(), ws=_ws())
    if request.args.get("download") in ("1", "true"):
        name = request.args.get("file") or "图组清单"
        for item in data["files"]:
            if name in item["name"]:
                return send_file(item["path"], mimetype="text/csv", as_attachment=True,
                                 download_name=Path(item["path"]).name)
        raise NotFound("导出文件不存在", "先不带 file 调用，拿 files 列表")
    return _ok(data)


@bp.post("/publication_mark")
def studio_publication_mark():
    body = _payload()
    ws = _ws()
    set_id = body.get("set_id")
    asset_id = body.get("asset_id")
    if not set_id and not asset_id:
        raise BadRequest("缺 set_id / asset_id", "至少指一个已发布对象")
    if asset_id:
        row = db.query_one("SELECT * FROM media_assets WHERE id=? AND workspace_id=?", (int(asset_id), ws))
        if not row:
            raise NotFound("资产不存在", "刷新素材")
        if str(row.get("path") or "").startswith("mock://"):
            raise BadRequest("mock 资产不能标发布", "真实生成并过 QA/图组后再发布")
        if row.get("origin") in {"instagram", "reference"} or row.get("source_item_id"):
            raise BadRequest("参考原图不能标发布", "参考原图只拆结构；先重新生成或改图，过六项 QA 后进图组")
        if row.get("status") != "ready":
            raise BadRequest(f"资产状态 {row.get('status')} 不是 ready", "先过六项 QA 并进图组，ready 后才能登记发布")
        if not row.get("ai_disclosed"):
            raise BadRequest("资产缺 AI 披露标记", "所有生成图必须 ai_disclosed=1")
        if row.get("rights_status") not in {"owned", "licensed"}:
            raise BadRequest("资产版权未确认", "图组确认 owned / licensed 后才能发布")
        db.execute("UPDATE media_assets SET status='published', updated_at=? WHERE id=?", (db.now_iso(), int(asset_id)))
    if set_id:
        row = db.query_one("SELECT * FROM image_sets WHERE id=? AND workspace_id=?", (int(set_id), ws))
        if not row:
            raise NotFound("图组不存在", "刷新图组")
        if row.get("status") != "ready":
            raise BadRequest(f"图组状态 {row.get('status')} 不是 ready", "图组 ready 后才能登记发布")
        db.execute("UPDATE image_sets SET status='published', updated_at=? WHERE id=?", (db.now_iso(), int(set_id)))
    pub_id = db.execute(
        "INSERT INTO image_publications (workspace_id, asset_id, set_id, account_handle, publish_plan_id, "
        "published_at, post_url, evidence_json, is_test, status, note, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 'verification_needed', ?, ?)",
        (ws, asset_id, set_id, body.get("account_handle"), body.get("publish_plan_id"),
         body.get("published_at") or db.now_iso(), body.get("post_url"), json.dumps(body.get("evidence") or {}, ensure_ascii=False, default=str),
         "仅登记发布动作；有没有真正发出去以平台回执为准", db.now_iso()),
    )
    return _ok({"publication_id": pub_id, "status": "verification_needed",
                "note": "未接平台发布接口时只登记，不冒充已发布成功"})


__all__ = ["bp"]
