"""Instagram 采集器（instaloader 后端）。

约束（和 P3 的口径一致）：
- 只采公开可见帖子；不绕登录、不碰私密账号。
- 没有会话文件时直接报 E_IG_NO_SESSION，一条假数据都不返回。
- 互动指标只写平台真实给的：赞、评。收藏/分享 Instagram 不公开，保持 NULL，不补 0 冒充。
- 采到的每一条必须有 shortcode/post_id；重复样本交给 reference._ingest_item 追加快照，不重复落图。

会话准备（一次性）：
    .venv/bin/python scripts/ig_login.py --username <小号>
之后采集器自动读 data/ig_session/session-<小号>。
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from config import settings
from core import db, events
from core.errors import AppError, BadRequest
from modules.m5_studio import reference

TASK_TYPE = "m5.ig_collect"
MAX_TARGETS = 5
MAX_LIMIT = 200
MAX_SCAN_FACTOR = 8

# instaloader 异常 → 统一错误码。不在这里的异常统一落到 E_IG_UNKNOWN。
ERROR_MAP: dict[str, tuple[str, str, str]] = {
    "LoginRequiredException": ("E_IG_LOGIN_REQUIRED", "需要登录态", "点「连小号」登录一次；标签页匿名不给看"),
    "BadCredentialsException": ("E_IG_BAD_CREDENTIALS", "账号或密码不对", "点「连小号」重新登录一次"),
    "TwoFactorAuthRequiredException": ("E_IG_2FA", "需要两步验证码", "点「连小号」登录，按提示输 6 位码"),
    "PrivateProfileNotFollowedException": ("E_IG_PRIVATE", "该账号是私密账号", "私密账号不采；换公开账号"),
    "ProfileNotExistsException": ("E_IG_NOT_FOUND", "账号不存在", "检查用户名拼写"),
    "TooManyRequestsException": ("E_IG_RATE", "被 Instagram 限流", "等 15–30 分钟再试；不要频繁重建会话"),
    "ConnectionException": ("E_IG_NETWORK", "连不上 Instagram 或被临时拒绝", "检查网络；稍后重试"),
    "QueryReturnedNotFoundException": ("E_IG_404", "对象不存在或已删除", "换关键词/账号"),
    "QueryReturnedForbiddenException": ("E_IG_FORBIDDEN", "访问被拒绝", "降低频率；换小号会话"),
    "ProfileHasNoPicsException": ("E_IG_EMPTY_PROFILE", "该账号没有公开帖子", "换账号"),
}


class IgError(AppError):
    code = "E_IG"
    http_status = 502

    def __init__(self, *args, **kwargs):
        # 采集失败默认不自动重试：登录失效、限流、私密账号这几种，重试只会更糟。
        extra = dict(kwargs.get("extra") or {})
        extra.setdefault("permanent", True)
        kwargs["extra"] = extra
        super().__init__(*args, **kwargs)


def session_dir() -> Path:
    return Path(settings.DATA_DIR) / "ig_session"


def session_username() -> str:
    return os.environ.get("IG_USERNAME", "").strip().lstrip("@")


def session_file() -> Path:
    override = os.environ.get("IG_SESSION_FILE", "").strip()
    if override:
        return Path(override)
    user = session_username() or "default"
    return session_dir() / f"session-{user}"


def status() -> dict[str, Any]:
    """给页面看：装没装、有没有会话、能不能采。"""
    installed = True
    version = ""
    try:
        import instaloader  # noqa: F401
        version = getattr(instaloader, "__version__", "")
    except Exception:  # noqa: BLE001
        installed = False

    path = session_file()
    exists = path.exists()
    mtime = None
    if exists:
        mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()

    ready = bool(installed and exists and session_username())
    reason = ""
    if not installed:
        reason = "采集器缺组件：没装 instaloader"
    elif not session_username():
        reason = "还没连小号：点「连小号」填一次账号密码"
    elif not exists:
        reason = "还没登录：点「连小号」登录一次"
    return {
        "installed": installed,
        "version": version,
        "username": session_username() or None,
        "session_file": str(path),
        "session_exists": exists,
        "session_mtime": mtime,
        "ready": ready,
        "reason": reason,
    }


def _build_loader():
    import instaloader

    return instaloader.Instaloader(
        quiet=True,
        download_pictures=False,
        download_videos=False,
        download_video_thumbnails=False,
        save_metadata=False,
        compress_json=False,
        sleep=True,
        max_connection_attempts=2,
        request_timeout=30.0,
    )


def _load_session(loader) -> None:
    user = session_username()
    path = session_file()
    if not user:
        raise IgError("没配 IG_USERNAME", "点「连小号」填账号密码登录一次",
                      code="E_IG_NO_SESSION", http_status=400)
    if not path.exists():
        raise IgError(f"会话文件不存在：{path.name}", "点「连小号」登录一次",
                      code="E_IG_NO_SESSION", http_status=400)
    try:
        loader.load_session_from_file(user, str(path))
    except Exception as exc:  # noqa: BLE001
        raise IgError("会话文件读不出来或已失效", "点「连小号」重新登录；别手改 session 文件",
                      code="E_IG_SESSION_INVALID", extra={"detail_raw": str(exc)[:200]}) from exc


def _translate(exc: Exception, target: str) -> IgError:
    name = type(exc).__name__
    code, msg, hint = ERROR_MAP.get(name, ("E_IG_UNKNOWN", f"采集失败：{name}", "看 logs/ 里的原始报错"))
    return IgError(f"{msg}（{target}）", hint, code=code,
                   extra={"target": target, "exception": name, "raw": str(exc)[:300],
                          "permanent": code != "E_IG_NETWORK"})


def _typename_to_media(tn: str) -> str:
    return {"GraphSidecar": "carousel", "GraphVideo": "reel"}.get(tn or "", "image")


def _post_to_item(post: Any, *, mode: str, target: str, followers: int | None = None) -> dict:
    """instaloader Post → reference_import 的 items[]。缺的字段留 None。"""
    shortcode = getattr(post, "shortcode", None)
    if not shortcode:
        raise BadRequest("帖子缺 shortcode", "跳过这一条")
    width = height = None
    try:
        dims = post.dimensions
        if dims:
            width, height = int(dims[0]), int(dims[1])
    except Exception:  # noqa: BLE001
        pass
    caption = post.caption or ""
    hashtags: list[str] = []
    try:
        hashtags = list(post.caption_hashtags or [])
    except Exception:  # noqa: BLE001
        hashtags = []
    posted = getattr(post, "date_utc", None)
    return {
        "post_id": shortcode,
        "shortcode": shortcode,
        "post_url": f"https://www.instagram.com/p/{shortcode}/",
        "account_handle": getattr(post, "owner_username", None),
        "account_followers": followers,
        "caption": caption or None,
        "hashtags": hashtags,
        "posted_at": posted.isoformat() if posted else None,
        "like_count": getattr(post, "likes", None),
        "comment_count": getattr(post, "comments", None),
        "media_type": _typename_to_media(getattr(post, "typename", "")),
        "media_count": getattr(post, "sidecar_media_count", None) or 1,
        "thumbnail_url": getattr(post, "url", None),
        "width": width,
        "height": height,
        "rights_status": "reference_only",
        "source_meta": {
            "backend": "instaloader",
            "mode": mode,
            "target": target,
            "typename": getattr(post, "typename", None),
            "is_video": bool(getattr(post, "is_video", False)),
        },
    }


def _iter_posts(loader, mode: str, target: str) -> tuple[Iterator[Any], int | None]:
    import instaloader

    if mode == "hashtag":
        tag = target.lstrip("#").strip()
        return loader.get_hashtag_posts(tag), None
    username = target.lstrip("@").strip()
    profile = instaloader.Profile.from_username(loader.context, username)
    followers = getattr(profile, "followers", None)
    return profile.get_posts(), followers


def _normalize_targets(raw: Any) -> list[str]:
    if isinstance(raw, str):
        parts = raw.replace(",", "\n").splitlines()
    elif isinstance(raw, list):
        parts = [str(x) for x in raw]
    else:
        parts = []
    seen: list[str] = []
    for part in parts:
        value = part.strip().lstrip("#@").strip()
        if value and value not in seen:
            seen.append(value)
    if not seen:
        raise BadRequest("没填要采的目标", "标签模式填 #homedecor；账号模式填 @brand")
    if len(seen) > MAX_TARGETS:
        raise BadRequest(f"一次最多 {MAX_TARGETS} 个目标", "拆成多批，避免一次被限流")
    return seen


def _progress(collection_id: int, ws: str | None, status: str, done: int, total: int) -> None:
    """把采集进度写进 reference_collections，页面轮询就能看到条在动。"""
    try:
        db.execute(
            "UPDATE reference_collections SET import_status = ?, import_done = ?, import_total = ?, "
            "updated_at = ? WHERE id = ? AND workspace_id = ?",
            (status, int(done), int(total), db.now_iso(), int(collection_id), ws or reference.resolve_workspace()),
        )
    except Exception:  # noqa: BLE001 - 进度是展示信息，写失败不拖垮采集
        pass


def collect(payload: dict, ws: str | None = None) -> dict:
    """同步执行一次采集（由任务队列调用）。"""
    mode = str(payload.get("mode") or "hashtag").strip().lower()
    if mode not in {"hashtag", "profile"}:
        raise BadRequest(f"不支持的采集模式：{mode}", "mode 只能是 hashtag 或 profile")
    targets = _normalize_targets(payload.get("targets") or payload.get("target") or payload.get("keyword"))
    limit = int(payload.get("limit") or 50)
    limit = max(1, min(limit, MAX_LIMIT))
    min_likes = max(0, int(payload.get("min_likes") or 0))
    collection_id = reference._int_or_none(payload.get("collection_id"))

    if not collection_id:
        name = payload.get("collection_name") or f"{'#标签' if mode == 'hashtag' else '@账号'} {' / '.join(targets[:2])}"
        collection_id = reference.create_collection({
            "name": name,
            "keyword": targets[0],
            "source": f"ig_instaloader_{mode}",
        }, ws=ws)["id"]

    loader = _build_loader()
    _load_session(loader)

    _progress(collection_id, ws, "running", 0, limit * len(targets))

    started = time.time()
    items: list[dict] = []
    scanned = 0
    per_target: list[dict] = []
    errors: list[dict] = []

    for target in targets:
        got = 0
        target_error = None
        try:
            posts, followers = _iter_posts(loader, mode, target)
            scan_cap = max(limit * MAX_SCAN_FACTOR, 40)
            for post in posts:
                if got >= limit or scanned >= scan_cap * len(targets):
                    break
                scanned += 1
                likes = getattr(post, "likes", None)
                if min_likes and (likes is None or int(likes) < min_likes):
                    continue
                try:
                    items.append(_post_to_item(post, mode=mode, target=target, followers=followers))
                    got += 1
                except Exception as exc:  # noqa: BLE001 - 单条坏数据不拖垮整批
                    errors.append({"target": target, "post": getattr(post, "shortcode", None),
                                   "error": str(exc)[:200]})
        except Exception as exc:  # noqa: BLE001
            err = _translate(exc, target)
            target_error = {"target": target, "code": err.code, "message": err.message, "hint": err.hint}
            errors.append(target_error)
        per_target.append({"target": target, "fetched": got, "error": target_error})
        _progress(collection_id, ws, "running", len(items), limit * len(targets))

    if not items:
        _progress(collection_id, ws, "failed", 0, limit * len(targets))
        first = next((e for e in errors if e.get("code")), None)
        message = first["message"] if first else "没采到符合条件的帖子"
        hint = first["hint"] if first else "放宽最低赞或加大数量后重试"
        code = first["code"] if first else "E_IG_EMPTY"
        events.emit("reference.collect_failed", "reference_collection", collection_id,
                    {"mode": mode, "targets": targets, "scanned": scanned, "error": code},
                    actor="api", workspace_id=ws or "")
        raise IgError(message, hint, code=code, extra={"targets": targets, "scanned": scanned,
                                                        "permanent": True})

    try:
        imported = reference.import_batch({
            "collection_id": collection_id,
            "keyword": targets[0],
            "source": f"ig_instaloader_{mode}",
            "default_rights_status": "reference_only",
            "download_images": True,
            "items": items,
        }, ws=ws)
    except Exception:
        _progress(collection_id, ws, "failed", len(items), len(items))
        raise

    elapsed = round(time.time() - started, 1)
    result = {
        "collection_id": collection_id,
        "mode": mode,
        "targets": targets,
        "requested": limit * len(targets),
        "scanned": scanned,
        "fetched": len(items),
        "imported": imported.get("ok", 0),
        "failed": imported.get("failed", 0),
        "created": imported.get("created", 0),
        "snapshots": imported.get("snapshots", 0),
        "elapsed_sec": elapsed,
        "per_target": per_target,
        "errors": errors[:20],
    }
    events.emit("reference.collected", "reference_collection", collection_id, {
        "mode": mode, "targets": targets, "fetched": len(items),
        "imported": imported.get("ok", 0), "elapsed_sec": elapsed,
    }, actor="api", workspace_id=ws or "")
    return result


def _mark_status(collection_id: int, status: str, ws: str | None = None) -> None:
    """采集集状态：collecting → done / failed。"""
    try:
        db.execute(
            "UPDATE reference_collections SET status = ?, updated_at = ? WHERE id = ? AND workspace_id = ?",
            (status, db.now_iso(), int(collection_id), ws or reference.resolve_workspace()),
        )
    except Exception:  # noqa: BLE001
        pass


def collect_task(payload: dict) -> dict:
    """任务队列处理器：m5.ig_collect。失败时把采集集收尾成 failed，不留在 collecting。"""
    try:
        return collect(payload)
    except Exception:
        cid = reference._int_or_none(payload.get("collection_id"))
        if cid:
            _progress(cid, None, "failed", 0, 0)
            _mark_status(cid, "failed")
        raise


def register() -> None:
    from modules.m0_core import queue
    queue.register_handler(TASK_TYPE, collect_task)


__all__ = ["TASK_TYPE", "collect", "collect_task", "register", "status", "session_file"]
