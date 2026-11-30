"""DesignKit CLI 连接层。

只封装本机 `designkit` 命令：状态、历史、任务详情、产物下载、建任务/回复。
不上传 Access Key，不把 token、lawrence 等字段回给页面。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from config import settings
from core.errors import AppError, BadRequest

ROOM_RE = re.compile(r"^[A-Za-z0-9_-]{8,180}$")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
SECRET_RE = re.compile(
    r'("?(?:access_token|lawrence|token|authorization)"?\s*[:=]\s*)"[^"]*"',
    re.IGNORECASE,
)
TIME_RE = re.compile(r"(?:room[_-]?id|roomId)\s*[:=]\s*['\"]?([A-Za-z0-9_-]{16,})", re.IGNORECASE)

_LOCK = threading.Lock()
_STATUS_CACHE: dict[str, Any] = {"at": 0.0, "data": None}
_ROOMS_CACHE: dict[str, Any] = {"at": 0.0, "data": None}
_ROOM_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
VIDEO_EXTS = {".mp4", ".mov"}
FILE_EXTS = {".xls", ".xlsx", ".doc", ".docx", ".txt", ".pdf", ".ppt", ".pptx", ".mp3", ".wav", ".csv", ".md"}
KIND_LABEL = {"image": "图片", "video": "视频", "file": "文档"}


class CliError(AppError):
    code = "E_DESIGNKIT_CLI"
    http_status = 502


def _clean_error(text: str) -> str:
    text = ANSI_RE.sub("", text or "")
    text = SECRET_RE.sub(r'\1"[redacted]"', text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return "DesignKit CLI 没有返回错误详情"
    return lines[-1][:400]


def binary() -> str:
    configured = (settings.DESIGNKIT_BIN or "").strip()
    if configured:
        path = Path(configured).expanduser()
        if path.is_file():
            return str(path)
        raise CliError(
            "DESIGNKIT_BIN 指向的文件不存在",
            "检查 .env 的 DESIGNKIT_BIN，或留空让系统从 PATH 找 designkit",
            code="E_DESIGNKIT_BIN",
        )
    found = shutil.which("designkit")
    if found:
        return found
    raise CliError(
        "找不到 designkit CLI",
        "先执行 npm install -g meitu-designkit-cli，并确认 designkit 在 PATH 里",
        code="E_DESIGNKIT_BIN",
    )


def _run(args: list[str], timeout: int = 45) -> str:
    cmd = [binary(), *args]
    try:
        with _LOCK:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=str(settings.DATA_DIR),
                env=None,
            )
    except subprocess.TimeoutExpired as exc:
        raise CliError(
            f"DesignKit CLI 超过 {timeout}s 没返回",
            "稍后重试；如果一直超时，先在终端跑 designkit auth status --check",
            code="E_DESIGNKIT_TIMEOUT",
        ) from exc
    except OSError as exc:
        raise CliError(
            f"DesignKit CLI 启动失败：{exc}",
            "确认 CLI 可执行，且当前账号已登录",
            code="E_DESIGNKIT_EXEC",
        ) from exc
    if proc.returncode != 0:
        raw_error = (proc.stderr or proc.stdout or "").strip()
        try:
            payload = json.loads(raw_error)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict) and (
            str(payload.get("type") or "").lower() == "error"
            or payload.get("error_code") not in (None, 0, "0")
        ):
            msg = payload.get("error_msg") or payload.get("message") or "DesignKit CLI 返回错误"
            raise CliError(
                _clean_error(str(msg)),
                payload.get("hint") or "先在终端执行同一条 designkit 命令看完整提示",
                code="E_DESIGNKIT_FAILED",
            )
        raise CliError(
            _clean_error(raw_error),
            "先在本机终端执行同一条 designkit 命令看完整提示；不要把 Access Key 贴到页面",
            code="E_DESIGNKIT_FAILED",
        )
    output = (proc.stdout or "").strip()
    # CLI 有些错误会以 JSON + exit 0 返回，不能当成成功。
    if output.startswith("{"):
        try:
            payload = json.loads(output)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            error_code = payload.get("error_code")
            if str(payload.get("type") or "").lower() == "error" or error_code not in (None, 0, "0"):
                msg = payload.get("error_msg") or payload.get("message") or "DesignKit CLI 返回错误"
                raise CliError(
                    _clean_error(str(msg)),
                    payload.get("hint") or "先在终端执行同一条 designkit 命令看完整提示",
                    code="E_DESIGNKIT_FAILED",
                )
    return output


def _parse_json(text: str) -> dict[str, Any]:
    text = ANSI_RE.sub("", text or "").strip()
    if not text:
        raise CliError("DesignKit CLI 返回为空", "重试一次；仍为空就看终端输出", code="E_DESIGNKIT_JSON")
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise CliError(
                "DesignKit CLI 返回的不是 JSON",
                "确认 CLI 版本为 1.0.80 或更新版本",
                code="E_DESIGNKIT_JSON",
            )
        try:
            value = json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            raise CliError(
                f"DesignKit 返回 JSON 解析失败：{exc}",
                "重试；仍失败就在终端执行 designkit history",
                code="E_DESIGNKIT_JSON",
            ) from exc
    if not isinstance(value, dict):
        raise CliError("DesignKit 返回结构不是对象", "升级 CLI 后重试", code="E_DESIGNKIT_JSON")
    return value


def _find_key(value: Any, keys: set[str]) -> Any:
    if isinstance(value, dict):
        for key, item in value.items():
            if key in keys and item:
                return item
        for item in value.values():
            found = _find_key(item, keys)
            if found:
                return found
    elif isinstance(value, list):
        for item in value:
            found = _find_key(item, keys)
            if found:
                return found
    return None


def _room_id_from_output(text: str) -> str:
    try:
        payload = _parse_json(text)
        found = _find_key(payload, {"room_id", "roomId"})
        if found:
            room = str(found)
            if ROOM_RE.match(room):
                return room
    except CliError:
        pass
    match = TIME_RE.search(text or "")
    if match:
        return match.group(1)
    raise CliError(
        "CLI 没有返回可识别的 room_id",
        "先在终端执行 designkit create-room，确认输出格式",
        code="E_DESIGNKIT_ROOM",
    )


def _task_id_from_output(text: str) -> str:
    try:
        payload = _parse_json(text)
    except CliError:
        payload = {}
    found = _find_key(payload, {"task_id", "taskId"})
    if found:
        return str(found)
    match = re.search(r"(?:task[_-]?id|taskId)\s*[:=]\s*['\"]?([A-Za-z0-9_-]{16,})", text or "", re.I)
    return match.group(1) if match else ""


def _iso(ms: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ms) / 1000).astimezone().isoformat(timespec="seconds")
    except (TypeError, ValueError, OSError):
        return ""


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _media(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": item.get("media_type") or "image",
        "url": item.get("media_url") or item.get("url") or "",
        "cover": item.get("media_cover_url") or item.get("media_url") or "",
        "width": _int(item.get("width")),
        "height": _int(item.get("height")),
        "size": _int(item.get("size")),
        "seq": item.get("source_seq"),
    }


def _media_list(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    return [_media(item) for item in items if isinstance(item, dict) and (item.get("media_url") or item.get("url"))]


def _design_media(item: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for card in item.get("child_cards") or []:
        if isinstance(card, dict):
            result.extend(_media_list(card.get("media_items") or []))
    return result


def status(refresh: bool = False) -> dict[str, Any]:
    now = time.monotonic()
    cached = _STATUS_CACHE["data"]
    if cached and not refresh and now - _STATUS_CACHE["at"] < 90:
        return cached

    version = ""
    try:
        version = _run(["--version"], timeout=15).splitlines()[-1].strip()
    except CliError:
        version = ""

    connected = False
    auth_text = ""
    try:
        auth_text = _run(["auth", "status", "--check"], timeout=30)
        connected = auth_text.strip().lower().endswith("connected")
    except CliError:
        connected = False

    user: dict[str, Any] = {}
    if connected:
        try:
            payload = _parse_json(_run(["user-info"], timeout=30))
            data = payload.get("data") or {}
            info = data.get("userInfo") or {}
            vip = data.get("vipInfo") or {}
            coin = data.get("coinInfo") or {}
            cutout = data.get("cutoutInfo") or {}
            user = {
                "screen_name": info.get("screen_name") or "",
                "avatar": info.get("avatar") or "",
                "vip": bool(vip.get("is_vip")),
                "vip_level": _int(vip.get("vip_level")),
                "vip_end": _iso(_int(vip.get("vip_end_time")) * 1000) if vip.get("vip_end_time") else "",
                "coins": _int(coin.get("available_amount")),
                "team_coins": _int(coin.get("team_available_amount")),
                "cutout_left": _int(cutout.get("left")),
            }
        except CliError:
            user = {}

    data = {
        "connected": connected,
        "auth": "connected" if connected else (auth_text.strip()[:40] or "未连接"),
        "version": version,
        "user": user,
        "rooms_count": len((_ROOMS_CACHE["data"] or {}).get("rooms", [])) if _ROOMS_CACHE["data"] else None,
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    _STATUS_CACHE["at"] = now
    _STATUS_CACHE["data"] = data
    return data


def rooms(refresh: bool = False) -> dict[str, Any]:
    now = time.monotonic()
    cached = _ROOMS_CACHE["data"]
    if cached and not refresh and now - _ROOMS_CACHE["at"] < 60:
        return cached

    payload = _parse_json(_run(["history"], timeout=60))
    raw_rooms = payload.get("list") or []
    items: list[dict[str, Any]] = []
    for raw in raw_rooms:
        if not isinstance(raw, dict):
            continue
        room_id = str(raw.get("room_id") or "")
        if not ROOM_RE.match(room_id):
            continue
        last = raw.get("last_task_media_info") or {}
        result_media = (last.get("result_media_info") or {}).get("media_items") or []
        input_media = (last.get("input_media_info") or {}).get("media_items") or []
        wait_count = _int((raw.get("last_task_info") or {}).get("wait_reply_option_request_num"))
        title = raw.get("title") or "DesignKit 任务"
        cover = raw.get("title_image") or ""
        if not cover:
            for media in result_media:
                if isinstance(media, dict) and media.get("media_cover_url"):
                    cover = media["media_cover_url"]
                    break
        items.append({
            "room_id": room_id,
            "title": title,
            "cover": cover,
            "created_at": _iso(raw.get("create_timestamp")),
            "created_ms": _int(raw.get("create_timestamp")),
            "room_type": _int(raw.get("room_type")),
            "status": "waiting" if wait_count else ("has_artifacts" if result_media else "empty"),
            "wait_count": wait_count,
            "input_count": len(input_media),
            "output_count": len(result_media),
        })
    items.sort(key=lambda item: item.get("created_ms", 0), reverse=True)
    data = {
        "rooms": items,
        "total": _int(payload.get("total_count"), len(items)),
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    _ROOMS_CACHE["at"] = now
    _ROOMS_CACHE["data"] = data
    return data


def room_detail(room_id: str, refresh: bool = False) -> dict[str, Any]:
    _check_room(room_id)
    now = time.monotonic()
    cached = _ROOM_CACHE.get(room_id)
    if cached and not refresh and now - cached[0] < 20:
        return cached[1]

    raw = _parse_json(_run(["history-detail", "-r", room_id], timeout=90))
    artifacts = [_media(item) for item in raw.get("artifacts") or [] if isinstance(item, dict) and (item.get("media_url") or item.get("url"))]
    items = raw.get("items") or []
    messages: list[dict[str, Any]] = []
    pending: dict[str, Any] | None = None
    task_id = ""

    for item in items:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "")
        if item.get("task_id"):
            task_id = str(item["task_id"])
        if kind == "user_input":
            pending = None
            messages.append({
                "seq": item.get("seq"),
                "role": "user",
                "type": "user_input",
                "content": str(item.get("content") or "")[:2000],
                "media": _media_list(item.get("media_items") or []),
            })
        elif kind == "text":
            messages.append({
                "seq": item.get("seq"),
                "role": "assistant",
                "type": "text",
                "content": str(item.get("content") or "")[:1200],
                "media": [],
            })
        elif kind in ("request", "option_request"):
            question = str(item.get("question") or "").strip()
            options: list[dict[str, str]] = []
            if kind == "option_request":
                for q in item.get("question_list") or []:
                    if not isinstance(q, dict):
                        continue
                    question = question or str(q.get("question") or "").strip()
                    for opt in q.get("option_list") or []:
                        if isinstance(opt, dict):
                            options.append({"id": str(opt.get("option_id") or ""), "label": str(opt.get("content") or "")})
            answered = bool(item.get("select_option_ids") or item.get("answer_message") or item.get("answer_message_list"))
            message = {
                "seq": item.get("seq"),
                "role": "assistant",
                "type": kind,
                "content": question or "DesignKit 需要你补充信息",
                "allow_user_input": bool(item.get("allow_user_input")),
                "options": options,
                "block_id": item.get("id") or "",
                "media": [],
            }
            messages.append(message)
            if not answered:
                pending = {
                    "kind": kind,
                    "block_id": item.get("id") or "",
                    "task_id": item.get("task_id") or task_id,
                    "question": question or "DesignKit 需要你补充信息",
                    "allow_user_input": bool(item.get("allow_user_input")),
                    "options": options,
                }
        elif kind == "design":
            design_media = _design_media(item)
            messages.append({
                "seq": item.get("seq"),
                "role": "assistant",
                "type": "design",
                "content": f"生成 {len(design_media)} 张设计稿",
                "media": design_media[:8],
            })

    # 首条用户输入 + 最近 14 条，避免把整段历史塞进页面。
    trimmed = messages
    if len(messages) > 15:
        first_user = next((m for m in messages if m["role"] == "user"), None)
        tail = messages[-14:]
        trimmed = ([first_user] if first_user and first_user not in tail else []) + tail

    has_ppt = any(
        "ppt" in str(item.get("type") or "").lower() or str(item.get("url") or "").lower().endswith(".pptx")
        for item in artifacts
    )
    data = {
        "room_id": room_id,
        "title": raw.get("room_title") or "DesignKit 任务",
        "is_complete": bool(raw.get("is_complete")),
        "status": "done" if raw.get("is_complete") else ("waiting" if pending else "running"),
        "next_action": raw.get("next_action") or {},
        "task_id": task_id,
        "max_seq": _int(raw.get("max_seq")),
        "artifacts": artifacts,
        "has_ppt": has_ppt,
        "messages": trimmed,
        "pending": pending,
        "truncated": len(messages) > len(trimmed),
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    _ROOM_CACHE[room_id] = (now, data)
    return data


def _check_room(room_id: str) -> str:
    room = (room_id or "").strip()
    if not ROOM_RE.match(room):
        raise BadRequest("room_id 不合法", "从 DesignKit 任务列表里选一个房间", code="E_DESIGNKIT_ROOM")
    return room


def download(room_id: str) -> dict[str, Any]:
    room = _check_room(room_id)
    out = settings.DATA_DIR / "media" / "designkit" / room
    out.mkdir(parents=True, exist_ok=True)
    _run(["download", "-r", room, "-o", str(out)], timeout=180)
    files = []
    for path in sorted(out.rglob("*")):
        if not path.is_file() or path.name.startswith("."):
            continue
        if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4", ".mov", ".pdf", ".pptx"}:
            continue
        files.append({
            "name": path.name,
            "size": path.stat().st_size,
            "ext": path.suffix.lower().lstrip("."),
            "url": f"/api/v1/designkit/file?room_id={room}&name={path.name}",
        })
    return {"room_id": room, "dir": str(out), "files": files}


def file_path(room_id: str, name: str) -> Path:
    room = _check_room(room_id)
    clean = Path(name).name
    if not clean or clean != name or clean.startswith("."):
        raise BadRequest("文件名不合法", "从任务产物列表里点下载", code="E_DESIGNKIT_FILE")
    root = (settings.DATA_DIR / "media" / "designkit" / room).resolve()
    target = (root / clean).resolve()
    if root not in target.parents or not target.is_file():
        raise BadRequest("产物文件不存在", "先点「下载产物」，再从列表打开", code="E_DESIGNKIT_FILE")
    return target


def input_dir() -> Path:
    path = settings.DATA_DIR / "media" / "designkit" / "inputs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def kind_for_path(path: Path | str) -> str:
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in FILE_EXTS:
        return "file"
    raise BadRequest(f"CLI 不接受的附件格式：{ext or '无扩展名'}", "图片 jpg/jpeg/png；视频 mp4/mov；文档 pdf/xls/xlsx/doc/docx/txt/ppt/pptx/mp3/wav/csv/md", code="E_DESIGNKIT_INPUT")


def kind_for_url(url: str) -> str:
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise BadRequest("素材直链必须是 http/https", "粘贴以 http(s):// 开头、带扩展名的文件直链", code="E_DESIGNKIT_URL")
    ext = Path(parsed.path).suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in FILE_EXTS:
        return "file"
    raise BadRequest(f"直链没有可识别的扩展名：{ext or '无'}", "用带 .jpg/.png/.mp4/.pdf 等结尾的直链；签名参数不影响", code="E_DESIGNKIT_URL")


def attachment_args(
    input_paths: list[Path],
    urls: list[str] | None = None,
    max_images: int = 20,
    max_docs: int = 3,
    max_total: int = 22,
    allow_url_pptx: bool = True,
) -> list[str]:
    urls = [str(item).strip() for item in (urls or []) if str(item).strip()]
    if len(urls) > max_total:
        raise BadRequest(f"素材直链最多 {max_total} 条", "先精简直链，再发送", code="E_DESIGNKIT_URL")

    # 本地文件与 URL 必须分开计数、分开传参；否则 URL 会被当成 --image-file 路径。
    local_groups: dict[str, list[str]] = {"image": [], "video": [], "file": []}
    url_groups: dict[str, list[str]] = {"image": [], "video": [], "file": []}
    for path in input_paths:
        local_groups[kind_for_path(path)].append(str(path))
    for url in urls:
        url_groups[kind_for_url(url)].append(url)

    all_video = len(local_groups["video"]) + len(url_groups["video"])
    all_docs = len(local_groups["file"]) + len(url_groups["file"])
    all_images = len(local_groups["image"]) + len(url_groups["image"])
    # reply：无视频最多 10 图，有视频最多 9 图（合计上限 11）。
    if all_video and max_total <= 11 and max_images > 9:
        max_images = 9

    if all_video > 1:
        raise BadRequest("视频素材最多 1 个（本地+直链合计）", "一条任务只带 1 个视频；其余先拆任务", code="E_DESIGNKIT_INPUT")
    if all_docs > max_docs:
        raise BadRequest(f"文档素材最多 {max_docs} 个（本地+直链合计）", "先挑和当前任务最相关的文件", code="E_DESIGNKIT_INPUT")
    if all_images > max_images:
        raise BadRequest(f"图片素材最多 {max_images} 张（本地+直链合计）", "先精简到上限以内", code="E_DESIGNKIT_INPUT")
    total = all_video + all_docs + all_images
    if total > max_total:
        raise BadRequest(f"附件合计最多 {max_total} 个（图片+视频+文档）", "先精简附件，再发送", code="E_DESIGNKIT_INPUT")
    if not allow_url_pptx:
        for url in url_groups["file"]:
            if Path(urlparse(url).path).suffix.lower() in {".ppt", ".pptx"}:
                raise BadRequest("回复不支持 PPTX 直链", "把 PPTX 下载到本地后用「添加本地素材」上传", code="E_DESIGNKIT_INPUT")

    args: list[str] = []
    if local_groups["image"]:
        args += ["--image-file", *local_groups["image"]]
    if local_groups["video"]:
        args += ["--video-file", *local_groups["video"]]
    if local_groups["file"]:
        args += ["--file", *local_groups["file"]]
    if url_groups["image"]:
        args += ["--image-url", *url_groups["image"]]
    if url_groups["video"]:
        args += ["--video-url", *url_groups["video"]]
    if url_groups["file"]:
        args += ["--file-url", *url_groups["file"]]
    return args

def resolve_inputs(tokens: list[str]) -> list[Path]:
    paths: list[Path] = []
    for token in tokens[:22]:
        clean = Path(str(token)).name
        if not clean or clean != str(token) or clean.startswith("."):
            raise BadRequest("附件 token 不合法", "重新上传素材", code="E_DESIGNKIT_INPUT")
        path = (input_dir() / clean).resolve()
        if input_dir().resolve() not in path.parents or not path.is_file():
            raise BadRequest("附件不存在", "重新上传素材", code="E_DESIGNKIT_INPUT")
        paths.append(path)
    return paths


def create_room() -> str:
    return _room_id_from_output(_run(["create-room"], timeout=60))


def create_task(prompt: str, input_paths: list[Path], send: bool, urls: list[str] | None = None) -> dict[str, Any]:
    prompt = (prompt or "").strip()
    if len(prompt) < 6:
        raise BadRequest("任务描述太短", "至少写清商品、目标平台和要产出什么", code="E_DESIGNKIT_PROMPT")
    if len(prompt) > 5000:
        raise BadRequest("任务描述太长", "控制在 5000 字内", code="E_DESIGNKIT_PROMPT")
    attach = attachment_args(input_paths, urls, max_images=20, max_docs=3, max_total=22) if send else []
    room = create_room()
    if not send:
        _ROOMS_CACHE["at"] = 0
        return {"room_id": room, "sent": False, "message": "房间已建；未发送任务，不消耗美豆。"}
    args = ["chat", "--room-id", room, "-p", prompt, "--lang", "zh-Hans", *attach]
    try:
        output = _run(args, timeout=180)
    except CliError as exc:
        exc.extra = {**(exc.extra or {}), "room_id": room}
        raise
    _ROOMS_CACHE["at"] = 0
    return {
        "room_id": room,
        "task_id": _task_id_from_output(output),
        "sent": True,
        "message": "任务已发送。产物完成后在这里刷新查看，下载后再回填商品档案。",
    }


def reply(
    room_id: str,
    prompt: str,
    last_request_id: str,
    task_id: str,
    select_option_ids: list[Any] | None,
    input_paths: list[Path] | None = None,
    urls: list[str] | None = None,
) -> dict[str, Any]:
    room = _check_room(room_id)
    prompt = (prompt or "").strip()
    if not prompt and not select_option_ids:
        raise BadRequest("回复内容为空", "写一段回答，或选择一个选项", code="E_DESIGNKIT_REPLY")
    args = ["reply", "-r", room]
    if last_request_id:
        if not re.match(r"^BLOCK_[A-Za-z0-9]{8,80}$", last_request_id):
            raise BadRequest("last_request_id 不合法", "刷新任务详情后重试", code="E_DESIGNKIT_REPLY")
        args += ["--last-request-id", last_request_id]
    if task_id:
        args += ["--task-id", task_id]
    if prompt:
        args += ["-p", prompt]
    if select_option_ids:
        args += ["--select-option-ids", json.dumps(select_option_ids, ensure_ascii=False)]
    args += attachment_args(input_paths or [], urls, max_images=10, max_docs=1, max_total=11, allow_url_pptx=False)
    _run(args, timeout=180)
    _ROOM_CACHE.pop(room, None)
    return {"room_id": room, "sent": True}


def export_pptx(room_id: str, mode: str = "display") -> dict[str, Any]:
    room = _check_room(room_id)
    if mode not in {"display", "editable"}:
        raise BadRequest("导出模式不合法", "选「显示版」或「可编辑版」", code="E_DESIGNKIT_PPTX")
    out = settings.DATA_DIR / "media" / "designkit" / room
    out.mkdir(parents=True, exist_ok=True)
    try:
        _run(["export-pptx", "-r", room, "-o", str(out), "-m", mode], timeout=180)
    except CliError as exc:
        message = str(exc)
        if "no completed ppt" in message.lower() or "no ppt pages" in message.lower():
            raise BadRequest(
                "这个房间没有可导出的 PPT 产物",
                "只有含已完成 PPT 批次的房间才能导出；先确认房间里有 PPT 产物",
                code="E_DESIGNKIT_PPTX_EMPTY",
            ) from exc
        raise
    files = []
    for path in sorted(out.glob("*.pptx")):
        files.append({
            "name": path.name,
            "size": path.stat().st_size,
            "ext": "pptx",
            "mode": mode,
            "url": f"/api/v1/designkit/file?room_id={room}&name={path.name}",
        })
    if not files:
        raise CliError("CLI 没返回 PPTX 文件", hint="确认房间已完成且产物里有 PPT；或先在网页里导出一次看提示")
    return {"room_id": room, "mode": mode, "files": files}


def resume(room_id: str, task_id: str, after_seq: Any, reason: str = "recharge") -> dict[str, Any]:
    room = _check_room(room_id)
    task = (task_id or "").strip()
    if not re.match(r"^[A-Za-z0-9_-]{8,120}$", task):
        raise BadRequest("task_id 不合法", "从充值提示里的 task_id 复制", code="E_DESIGNKIT_RESUME")
    try:
        seq = int(after_seq)
    except (TypeError, ValueError):
        raise BadRequest("after_seq 不合法", "从充值提示里的 after_seq 复制", code="E_DESIGNKIT_RESUME")
    if seq < 0:
        raise BadRequest("after_seq 不合法", "从充值提示里的 after_seq 复制", code="E_DESIGNKIT_RESUME")
    if reason not in {"recharge"}:
        raise BadRequest("resume 原因只支持 recharge", "充值后继续", code="E_DESIGNKIT_RESUME")
    out = settings.DATA_DIR / "media" / "designkit" / room
    out.mkdir(parents=True, exist_ok=True)
    _run([
        "resume", "--room-id", room, "--task-id", task, "--after-seq", str(seq),
        "--reason", reason, "--download-dir", str(out),
    ], timeout=180)
    _ROOM_CACHE.pop(room, None)
    return {"room_id": room, "task_id": task, "after_seq": seq, "sent": True}
