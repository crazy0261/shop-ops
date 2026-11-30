"""TikTok 商城一键导入接口：/api/v1/tts/<action>。

preview：粘贴商品链接 → 读公开页 → 返回档案草稿（不落库、不下载图片）
import ：确认后建档，字段/图片/变体一次写进商品档案
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from core import workspace
from core.errors import BadRequest
from modules.m13_tts_import import importer, pdp

bp = Blueprint("m13_tts_import", __name__)


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", 'body 形如 {"url":"https://shop.tiktok.com/us/pdp/..."}', code="E_BODY")
    return data


@bp.post("/api/v1/tts/preview")
def tts_preview():
    body = _body()
    url = str(body.get("url") or "").strip()
    draft = pdp.fetch_draft(url)
    ws = workspace.resolve_workspace()
    existing = importer.find_existing(ws, draft["product_id"])
    draft["exists"] = (
        {
            "id": existing["id"],
            "title": existing["title"],
            "status": existing["status"],
            "updated_at": existing["updated_at"],
        }
        if existing
        else None
    )
    draft.pop("html_bytes", None)
    return ok(draft, {"hint": "确认字段来源后点建档；缺的字段会标待补，不猜值"})


@bp.post("/api/v1/tts/import")
def tts_import():
    body = _body()
    url = str(body.get("url") or "").strip()
    draft = pdp.fetch_draft(url)
    ws = workspace.resolve_workspace()
    download_images = body.get("download_images")
    result = importer.commit(
        draft,
        workspace_id=ws,
        actor="api",
        download_images=True if download_images in (None, "") else bool(download_images),
        image_limit=min(max(int(body.get("image_limit") or 9), 1), 20),
        detail_image_limit=min(max(int(body.get("detail_image_limit") or 6), 0), 20),
    )
    return ok(result)
