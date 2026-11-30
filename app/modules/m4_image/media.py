"""素材落盘与读取：所有图片先落本地，再写 media_assets（origin + license_note）。

契约第八节数据红线：不许把外链直接存进库。这里没有“存 URL”的入口，
mock 生成结果例外——它本来就没有真实文件，用 mock:// 标注，UI 必须显示“未落盘”。
"""

from __future__ import annotations

import base64
import hashlib
import mimetypes
import re
from pathlib import Path
from typing import Any

import requests

from config import settings
from core import db

SAFE_RE = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff._-]+")
MIME_BY_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def media_root() -> Path:
    return settings.DATA_DIR / "media"


def bucket_dir(workspace_id: str, bucket: str | int) -> Path:
    path = media_root() / workspace_id / str(bucket)
    path.mkdir(parents=True, exist_ok=True)
    return path


def safe_name(name: str, fallback: str = "asset") -> str:
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    stem = SAFE_RE.sub("_", stem).strip("_")[:80] or fallback
    ext = "".join(ch for ch in ext.lower() if ch.isalnum())[:5]
    return f"{stem}.{ext}" if ext else stem


def ext_from_url(url: str, content_type: str = "") -> str:
    suffix = Path(url.split("?")[0]).suffix.lower()
    if suffix in MIME_BY_EXT:
        return suffix
    ctype = (content_type or "").split(";")[0].strip().lower()
    for ext, mime in MIME_BY_EXT.items():
        if mime == ctype:
            return ext
    return ".png"


def fetch_bytes(url: str, timeout: float = 12.0) -> tuple[bytes, str] | None:
    """下载公开图；失败返回 None（调用方必须记“封面缺失”，不许造图）。"""
    if not url or url.startswith("mock://"):
        return None
    try:
        resp = requests.get(url, timeout=timeout, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
            "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*",
        })
    except requests.RequestException:
        return None
    if resp.status_code >= 400 or not resp.content or len(resp.content) < 1024:
        return None
    return resp.content, resp.headers.get("Content-Type", "")


def save_bytes(
    *,
    workspace_id: str,
    product_id: int | None,
    kind: str,
    filename: str,
    data: bytes,
    origin: str,
    license_note: str,
    phash_value: str | None = None,
    is_test: bool = True,
) -> dict[str, Any]:
    bucket = product_id if product_id is not None else "shared"
    path = bucket_dir(workspace_id, bucket) / safe_name(filename)
    path.write_bytes(data)
    asset_id = db.execute(
        "INSERT INTO media_assets (workspace_id, product_id, kind, path, phash, origin, license_note, is_test, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (workspace_id, product_id, kind, str(path), phash_value, origin, license_note,
         1 if is_test else 0, db.now_iso()),
    )
    return {
        "asset_id": asset_id, "path": str(path), "filename": path.name,
        "bytes": len(data), "origin": origin, "phash": phash_value,
    }


def save_local_file(
    *,
    workspace_id: str,
    product_id: int | None,
    kind: str,
    source_path: str | Path,
    origin: str,
    license_note: str,
    phash_value: str | None = None,
    is_test: bool = True,
) -> dict[str, Any] | None:
    src = Path(source_path)
    if not src.exists() or not src.is_file():
        return None
    return save_bytes(
        workspace_id=workspace_id,
        product_id=product_id,
        kind=kind,
        filename=src.name,
        data=src.read_bytes(),
        origin=origin,
        license_note=license_note,
        phash_value=phash_value,
        is_test=is_test,
    )


def record_mock_asset(
    *, workspace_id: str, product_id: int | None, kind: str, ref: str, license_note: str,
    origin: str = "generated",
) -> int:
    """演示模式：没有真实文件，只登记一条带 mock:// 的资产，绝不伪造图片。"""
    return db.execute(
        "INSERT INTO media_assets (workspace_id, product_id, kind, path, phash, origin, license_note, is_test, created_at) "
        "VALUES (?, ?, ?, ?, NULL, ?, ?, 1, ?)",
        (workspace_id, product_id, kind, f"mock://{ref}", origin, license_note, db.now_iso()),
    )


def asset_row(asset_id: int, workspace_id: str) -> dict | None:
    return db.query_one(
        "SELECT * FROM media_assets WHERE id = ? AND workspace_id = ?", (int(asset_id), workspace_id)
    )


def path_is_under_media(path: str | Path) -> bool:
    try:
        resolved = Path(path).resolve()
    except OSError:
        return False
    root = media_root().resolve()
    return resolved == root or root in resolved.parents


def media_mime(path: str | Path) -> str:
    return MIME_BY_EXT.get(Path(path).suffix.lower(), mimetypes.guess_type(str(path))[0] or "application/octet-stream")


def data_url(path: str | Path) -> str | None:
    p = Path(path)
    if not p.exists() or not p.is_file():
        return None
    return f"data:{media_mime(p)};base64,{base64.b64encode(p.read_bytes()).decode()}"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
