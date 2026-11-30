"""DesignKit CLI 连接层测试：不启动真实 CLI、不发真实任务。"""

from __future__ import annotations

import io

import pytest

from core.errors import BadRequest
from modules.m12_designkit import cli


ROOM = "sample-room-0001"


@pytest.fixture(autouse=True)
def clear_dk_cache():
    cli._STATUS_CACHE.update({"at": 0.0, "data": None})
    cli._ROOMS_CACHE.update({"at": 0.0, "data": None})
    cli._ROOM_CACHE.clear()
    yield
    cli._ROOM_CACHE.clear()


def test_status_does_not_expose_tokens(monkeypatch):
    def fake_run(args, timeout=45):
        if args == ["--version"]:
            return "1.0.80"
        if args[:2] == ["auth", "status"]:
            return "connected"
        if args == ["user-info"]:
            return """{"code":0,"data":{"userInfo":{"screen_name":"Sara","avatar":"https://x/a.png"},
            "vipInfo":{"is_vip":true,"vip_level":2,"vip_end_time":1790000000},
            "coinInfo":{"available_amount":6326},"cutoutInfo":{"left":10},
            "access_token":"SECRET","lawrence":"PRIVATE"}}"""
        raise AssertionError(args)

    monkeypatch.setattr(cli, "_run", fake_run)
    result = cli.status(refresh=True)
    assert result["connected"] is True
    assert result["version"] == "1.0.80"
    assert result["user"]["screen_name"] == "Sara"
    assert result["user"]["coins"] == 6326
    dumped = repr(result)
    assert "SECRET" not in dumped and "PRIVATE" not in dumped and "access_token" not in dumped


def test_history_and_detail_are_sanitized(monkeypatch):
    history = {
        "total_count": 1,
        "list": [{
            "room_id": ROOM,
            "title": "TikTok 产品图生成",
            "title_image": "https://cdn/cover.jpg",
            "create_timestamp": 1769000000000,
            "room_type": 0,
            "last_task_info": {"wait_reply_option_request_num": 0},
            "last_task_media_info": {
                "input_media_info": {"media_items": [{"media_url": "https://cdn/in.jpg"}]},
                "result_media_info": {"media_items": [{"media_url": "https://cdn/out.jpg", "media_cover_url": "https://cdn/cover.jpg"}]},
            },
        }],
    }
    detail = {
        "room_title": "TikTok 产品图生成",
        "is_complete": False,
        "max_seq": 5,
        "next_action": {"action": "reply", "last_request_id": "BLOCK_12345678"},
        "artifacts": [{"media_type": "image", "media_url": "https://cdn/out.jpg", "width": 2048, "height": 2048, "size": 500000}],
        "items": [
            {"type": "user_input", "seq": 1, "content": "给这个蜡烛出套图", "media_items": [], "task_id": "TASK_1"},
            {"type": "text", "seq": 2, "content": "收到，先确认平台。", "task_id": "TASK_1"},
            {"type": "option_request", "seq": 3, "id": "BLOCK_12345678", "task_id": "TASK_1",
             "question_list": [{"question": "选一个平台", "option_list": [{"option_id": "1", "content": "TikTok"}]}]},
        ],
        "access_token": "SECRET", "lawrence": "PRIVATE",
    }

    def fake_run(args, timeout=45):
        if args[:1] == ["history"]:
            import json
            return json.dumps(history, ensure_ascii=False)
        if args[:1] == ["history-detail"]:
            import json
            return json.dumps(detail, ensure_ascii=False)
        raise AssertionError(args)

    monkeypatch.setattr(cli, "_run", fake_run)
    rooms = cli.rooms(refresh=True)
    assert rooms["total"] == 1
    assert rooms["rooms"][0]["status"] == "has_artifacts"
    data = cli.room_detail(ROOM, refresh=True)
    assert data["title"] == "TikTok 产品图生成"
    assert data["pending"]["question"] == "选一个平台"
    assert data["pending"]["options"][0]["label"] == "TikTok"
    assert len(data["artifacts"]) == 1
    assert data["task_id"] == "TASK_1"
    dumped = repr(data)
    assert "SECRET" not in dumped and "PRIVATE" not in dumped


def test_file_path_rejects_traversal(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.settings, "DATA_DIR", tmp_path)
    root = tmp_path / "media" / "designkit" / ROOM
    root.mkdir(parents=True)
    (root / "a.jpg").write_bytes(b"img")
    assert cli.file_path(ROOM, "a.jpg") == root / "a.jpg"
    with pytest.raises(BadRequest):
        cli.file_path(ROOM, "../a.jpg")
    with pytest.raises(BadRequest):
        cli.file_path(ROOM, "missing.jpg")


def test_attachment_classification():
    assert cli.kind_for_path("a.PNG") == "image"
    assert cli.kind_for_path("b.mov") == "video"
    assert cli.kind_for_path("c.pdf") == "file"
    with pytest.raises(BadRequest):
        cli.kind_for_path("evil.exe")
    with pytest.raises(BadRequest):
        cli.kind_for_path("legacy.webp")
    with pytest.raises(BadRequest):
        cli.attachment_args([], ["https://cdn.example.com/deck.pptx"], allow_url_pptx=False)
    args = cli.attachment_args(
        [cli.Path("a.png"), cli.Path("b.mp4"), cli.Path("c.pdf")],
        ["https://cdn.example.com/d.jpg?sign=1", "https://cdn.example.com/e.pdf"],
    )
    # URL 不能混进 --image-file / --file，否则会被 CLI 当成本地路径。
    assert args == [
        "--image-file", "a.png", "--video-file", "b.mp4", "--file", "c.pdf",
        "--image-url", "https://cdn.example.com/d.jpg?sign=1",
        "--file-url", "https://cdn.example.com/e.pdf",
    ]

    images = [f"https://cdn.example.com/{i}.jpg" for i in range(10)]
    no_video = cli.attachment_args([], images, max_images=10, max_docs=1, max_total=11)
    assert no_video.count("https://cdn.example.com/0.jpg") == 1
    with pytest.raises(BadRequest):
        cli.attachment_args([], images + ["https://cdn.example.com/a.mp4"], max_images=10, max_docs=1, max_total=11)


def test_upload_and_task_confirmation(client, monkeypatch):
    uploaded = client.post(
        "/api/v1/designkit/upload",
        data={"files": (io.BytesIO(b"\x89PNG\r\n\x1a\nfake"), "product.png")},
        content_type="multipart/form-data",
    )
    assert uploaded.status_code == 200
    token = uploaded.get_json()["data"]["files"][0]["token"]
    assert uploaded.get_json()["data"]["files"][0]["kind"] == "image"
    doc = client.post(
        "/api/v1/designkit/upload",
        data={"files": (io.BytesIO(b"%PDF-1.4 fake"), "brief.pdf")},
        content_type="multipart/form-data",
    )
    assert doc.status_code == 200
    assert doc.get_json()["data"]["files"][0]["kind"] == "file"
    bad = client.post(
        "/api/v1/designkit/upload",
        data={"files": (io.BytesIO(b"MZ"), "evil.exe")},
        content_type="multipart/form-data",
    )
    assert bad.status_code == 400
    assert client.post("/api/v1/designkit/task", json={
        "prompt": "给商品出 4:5 套图", "send": True, "confirm_points": False, "input_tokens": [token],
    }).status_code == 400

    calls = []

    def fake_create(prompt, paths, send, urls=None):
        calls.append((prompt, len(paths), send, urls))
        return {"room_id": ROOM, "sent": True, "message": "ok"}

    monkeypatch.setattr(cli, "create_task", fake_create)
    resp = client.post("/api/v1/designkit/task", json={
        "prompt": "给商品出 4:5 套图", "send": True, "confirm_points": True, "input_tokens": [token],
        "urls": ["https://cdn.example.com/ref.jpg"],
    })
    assert resp.status_code == 200
    assert calls == [("给商品出 4:5 套图", 1, True, ["https://cdn.example.com/ref.jpg"])]


def test_export_pptx_and_resume_routes(client, monkeypatch):
    def fake_export(room_id, mode="display"):
        return {"room_id": room_id, "mode": mode, "files": [{"name": "deck.pptx", "size": 10, "ext": "pptx", "mode": mode, "url": "/x"}]}

    def fake_resume(room_id, task_id, after_seq, reason="recharge"):
        return {"room_id": room_id, "task_id": task_id, "after_seq": after_seq, "sent": True}

    monkeypatch.setattr(cli, "export_pptx", fake_export)
    monkeypatch.setattr(cli, "resume", fake_resume)
    exported = client.post("/api/v1/designkit/export_pptx", json={"room_id": ROOM, "mode": "editable"})
    assert exported.status_code == 200
    assert exported.get_json()["data"]["files"][0]["name"] == "deck.pptx"
    resumed = client.post("/api/v1/designkit/resume", json={
        "room_id": ROOM, "task_id": "TASK_12345678", "after_seq": 12, "reason": "recharge",
    })
    assert resumed.status_code == 200
    assert resumed.get_json()["data"]["after_seq"] == 12


def test_reply_can_carry_attachments(client, monkeypatch):
    uploaded = client.post(
        "/api/v1/designkit/upload",
        data={"files": (io.BytesIO(b"%PDF-1.4 fake"), "brief.pdf")},
        content_type="multipart/form-data",
    )
    assert uploaded.status_code == 200
    token = uploaded.get_json()["data"]["files"][0]["token"]
    calls = []

    def fake_reply(room_id, prompt, last_request_id, task_id, select_option_ids, input_paths=None, urls=None):
        calls.append((room_id, prompt, len(input_paths or []), urls))
        return {"room_id": room_id, "sent": True}

    monkeypatch.setattr(cli, "reply", fake_reply)
    resp = client.post("/api/v1/designkit/reply", json={
        "room_id": ROOM, "prompt": "按这个 PDF 的版式做", "last_request_id": "BLOCK_12345678",
        "task_id": "TASK_12345678", "input_tokens": [token],
        "urls": ["https://cdn.example.com/ref.png"],
    })
    assert resp.status_code == 200
    assert calls == [(ROOM, "按这个 PDF 的版式做", 1, ["https://cdn.example.com/ref.png"])]


def test_cli_export_and_resume_build_commands(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.settings, "DATA_DIR", tmp_path)
    calls = []

    def fake_run(args, timeout=45):
        calls.append(args)
        out = tmp_path / "media" / "designkit" / ROOM
        out.mkdir(parents=True, exist_ok=True)
        (out / "deck.pptx").write_bytes(b"pptx")
        return "ok"

    monkeypatch.setattr(cli, "_run", fake_run)
    exported = cli.export_pptx(ROOM, "editable")
    assert exported["files"][0]["name"] == "deck.pptx"
    assert calls[0][:2] == ["export-pptx", "-r"]
    resumed = cli.resume(ROOM, "TASK_12345678", 12)
    assert resumed["sent"] is True
    assert calls[1][:2] == ["resume", "--room-id"]




def test_export_pptx_without_artifacts_is_client_error(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.settings, "DATA_DIR", tmp_path)

    def fake_run(args, timeout=45):
        raise cli.CliError(
            "Cannot export PPTX: no completed PPT artifact batch was found in this room; no PPT pages are available.",
            "先在终端执行同一条命令",
        )

    monkeypatch.setattr(cli, "_run", fake_run)
    with pytest.raises(BadRequest) as caught:
        cli.export_pptx(ROOM)
    assert caught.value.code == "E_DESIGNKIT_PPTX_EMPTY"
    assert caught.value.http_status == 400
