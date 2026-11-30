"""DesignKit CLI 的只读查询与受控任务接口。"""

from __future__ import annotations

import uuid
from pathlib import Path

from flask import Blueprint, jsonify, request, send_file

from core.errors import BadRequest
from modules.m12_designkit import cli

bp = Blueprint("m12_designkit", __name__)


def ok(data=None, meta: dict | None = None):
    return jsonify({"ok": True, "data": data, "meta": meta or {}})


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象", "Content-Type: application/json", code="E_DESIGNKIT_BODY")
    return data


@bp.get("/api/v1/designkit/status")
def status():
    refresh = request.args.get("refresh", "").lower() in ("1", "true", "yes")
    return ok(cli.status(refresh=refresh), {"workspace_id": "demo", "provider": "designkit-cli"})


@bp.get("/api/v1/designkit/rooms")
def rooms():
    refresh = request.args.get("refresh", "").lower() in ("1", "true", "yes")
    return ok(cli.rooms(refresh=refresh), {"workspace_id": "demo"})


@bp.get("/api/v1/designkit/room")
def room():
    room_id = (request.args.get("room_id") or "").strip()
    if not room_id:
        raise BadRequest("缺少 room_id", "?room_id=<DesignKit room id>", code="E_DESIGNKIT_ROOM")
    refresh = request.args.get("refresh", "").lower() in ("1", "true", "yes")
    return ok(cli.room_detail(room_id, refresh=refresh), {"workspace_id": "demo"})


@bp.post("/api/v1/designkit/download")
def download():
    body = _body()
    room_id = str(body.get("room_id") or "").strip()
    if not room_id:
        raise BadRequest("缺少 room_id", "从任务详情里取 room_id", code="E_DESIGNKIT_ROOM")
    return ok(cli.download(room_id), {"workspace_id": "demo"})


@bp.get("/api/v1/designkit/file")
def file():
    room_id = (request.args.get("room_id") or "").strip()
    name = (request.args.get("name") or "").strip()
    if not room_id or not name:
        raise BadRequest("缺少 room_id 或 name", "从下载产物列表里点开", code="E_DESIGNKIT_FILE")
    path = cli.file_path(room_id, name)
    return send_file(path, conditional=True, download_name=path.name)


@bp.post("/api/v1/designkit/upload")
def upload():
    files = request.files.getlist("files") or []
    if not files:
        one = request.files.get("file")
        files = [one] if one else []
    if not files:
        raise BadRequest("没有收到素材", "用 multipart/form-data 上传图片、视频或文档", code="E_DESIGNKIT_UPLOAD")
    if len(files) > 22:
        raise BadRequest("一次最多 22 个素材（图片 20 / 视频 1 / 文档 3，合计 22）", "先选最关键的文件，再分批", code="E_DESIGNKIT_UPLOAD")
    saved = []
    video_count = 0
    for upload in files:
        name = Path(upload.filename or "").name
        ext = Path(name).suffix.lower()
        try:
            kind = cli.kind_for_path(name)
        except cli.BadRequest as exc:
            raise BadRequest(f"CLI 不接受的格式：{ext or '无扩展名'}", exc.hint, code="E_DESIGNKIT_UPLOAD") from exc
        if kind == "video":
            video_count += 1
            if video_count > 1:
                raise BadRequest("视频附件最多 1 个", "一条任务只带 1 个视频；其余先拆任务", code="E_DESIGNKIT_UPLOAD")
        token = f"{uuid.uuid4().hex}{ext}"
        path = cli.input_dir() / token
        upload.save(path)
        size = path.stat().st_size
        limits = {"image": 20, "video": 500, "file": 500 if ext in {".mp3", ".wav"} else 50}
        if size <= 0:
            path.unlink(missing_ok=True)
            raise BadRequest(f"上传的{cli.KIND_LABEL[kind]}是空文件", "换一个文件重试", code="E_DESIGNKIT_UPLOAD")
        if size > limits[kind] * 1024 * 1024:
            path.unlink(missing_ok=True)
            raise BadRequest(f"{cli.KIND_LABEL[kind]}超过 {limits[kind]}MB", "压缩或换更小的文件", code="E_DESIGNKIT_UPLOAD")
        saved.append({"token": token, "name": name, "size": size, "kind": kind})
    return ok({"files": saved}, {"workspace_id": "demo"})


@bp.post("/api/v1/designkit/task")
def task():
    body = _body()
    prompt = str(body.get("prompt") or "").strip()
    send = bool(body.get("send"))
    if send and not bool(body.get("confirm_points")):
        raise BadRequest(
            "发送任务会消耗美豆，需要先确认",
            "勾选「我确认发送会按 DesignKit 实际扣费」后再提交",
            code="E_DESIGNKIT_CONFIRM",
        )
    tokens = body.get("input_tokens") or []
    if not isinstance(tokens, list):
        raise BadRequest("input_tokens 必须是数组", "重新上传素材后再提交", code="E_DESIGNKIT_INPUT")
    urls = body.get("urls") or []
    if not isinstance(urls, list):
        raise BadRequest("urls 必须是数组", "每行一个素材直链", code="E_DESIGNKIT_URL")
    paths = cli.resolve_inputs([str(item) for item in tokens])
    result = cli.create_task(prompt, paths, send=send, urls=[str(item) for item in urls])
    return ok(result, {"workspace_id": "demo"})


@bp.post("/api/v1/designkit/reply")
def reply():
    body = _body()
    tokens = body.get("input_tokens") or []
    if not isinstance(tokens, list):
        raise BadRequest("input_tokens 必须是数组", "重新上传素材后再回复", code="E_DESIGNKIT_INPUT")
    urls = body.get("urls") or []
    if not isinstance(urls, list):
        raise BadRequest("urls 必须是数组", "每行一个素材直链", code="E_DESIGNKIT_URL")
    result = cli.reply(
        room_id=str(body.get("room_id") or ""),
        prompt=str(body.get("prompt") or ""),
        last_request_id=str(body.get("last_request_id") or ""),
        task_id=str(body.get("task_id") or ""),
        select_option_ids=body.get("select_option_ids") or None,
        input_paths=cli.resolve_inputs([str(item) for item in tokens]),
        urls=[str(item) for item in urls],
    )
    return ok(result, {"workspace_id": "demo"})


@bp.post("/api/v1/designkit/export_pptx")
def export_pptx():
    body = _body()
    result = cli.export_pptx(str(body.get("room_id") or ""), str(body.get("mode") or "display"))
    return ok(result, {"workspace_id": "demo"})


@bp.post("/api/v1/designkit/resume")
def resume():
    body = _body()
    result = cli.resume(
        room_id=str(body.get("room_id") or ""),
        task_id=str(body.get("task_id") or ""),
        after_seq=body.get("after_seq"),
        reason=str(body.get("reason") or "recharge"),
    )
    return ok(result, {"workspace_id": "demo"})
