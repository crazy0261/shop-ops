"""商品档案素材：落本地、算 pHash、同商品判重、写 media_assets + asset_lineage。

硬规则（契约第八节）：
- 图片必须落本地（data/uploads/<product_id>/），不许把外链存进库；
- origin + license_note 必填；
- 同一 product 内 pHash 相同即判重，不重复落盘、不重复建资产。
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

import requests

from config import settings
from core import db
from core.errors import BadRequest, NotFound
from modules.m2_product import imaging

ALLOWED_ORIGINS = {"pinterest", "tiktok", "generated", "own", "manual", "pod", "1688", "erp"}
ALLOWED_KINDS = {"image", "video", "thumb"}
MAX_BYTES = 20 * 1024 * 1024
MAGIC = (
    (b"\xff\xd8\xff", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"BM", ".bmp"),
)


def store_asset(
    *,
    workspace_id: str,
    product_id: int,
    path: str | None = None,
    url: str | None = None,
    origin: str,
    license_note: str,
    kind: str = "image",
    op: str = "import",
    model: str | None = None,
    prompt: str | None = None,
    is_test: int = 1,
) -> dict:
    """把一张图/视频收进档案，返回 {asset, deduped, phash, stored_path}。"""
    origin = (origin or "").strip()
    license_note = (license_note or "").strip()
    kind = (kind or "image").strip()
    if origin not in ALLOWED_ORIGINS:
        raise BadRequest(
            f"origin 不合法：{origin}",
            f"只能是 {'/'.join(sorted(ALLOWED_ORIGINS))}；别的来源先在回执里申请",
            code="E_MEDIA_ORIGIN",
        )
    if kind not in ALLOWED_KINDS:
        raise BadRequest(f"kind 不合法：{kind}", "只能是 image/video/thumb", code="E_MEDIA_KIND")
    if not license_note:
        raise BadRequest(
            "素材必须写 license_note",
            "写清来源与授权状态，例如「1688 供应商图，上架前需授权确认」；不许留空",
            code="E_MEDIA_LICENSE",
        )
    if not path and not url:
        raise BadRequest("素材缺 path 或 url", "给本地路径或下载地址，二选一", code="E_MEDIA_SOURCE")

    tmp_file: Path | None = None
    try:
        if url:
            tmp_file = _download(url)
            source = tmp_file
        else:
            source = Path(str(path)).expanduser()
            if not source.exists() or not source.is_file():
                raise NotFound(f"素材文件不存在：{source}", "确认外接硬盘挂载、路径没写错；也可以先复制到 data/uploads 再挂接")
            if source.stat().st_size > MAX_BYTES:
                raise BadRequest(f"素材太大（>20MB）：{source.name}", "先压缩到 20MB 以内再挂接", code="E_MEDIA_TOO_BIG")

        suffix = _sniff_suffix(source)
        if not suffix:
            raise BadRequest(
                f"不是可识别的图片/视频：{source.name}",
                "支持 jpg/png/bmp/webp；先另存为 jpg/png 再挂接",
                code="E_MEDIA_TYPE",
            )
        fingerprint = imaging.phash(source)

        existing = db.query_one(
            "SELECT id, path, phash, origin, license_note, kind, created_at FROM media_assets "
            "WHERE workspace_id = ? AND product_id = ? AND phash = ? ORDER BY id LIMIT 1",
            (workspace_id, product_id, fingerprint),
        )
        if existing:
            return {"asset": existing, "deduped": True, "phash": fingerprint, "stored_path": existing["path"]}

        dest_dir = settings.DATA_DIR / "uploads" / str(product_id)
        dest_dir.mkdir(parents=True, exist_ok=True)
        stem = fingerprint.split(":", 1)[-1][:16]
        dest = dest_dir / f"{stem}{suffix}"
        if dest.exists():
            dest = dest_dir / f"{stem}_{db.now_iso().replace(':', '').replace('-', '')}{suffix}"
        shutil.copy2(source, dest)

        try:
            asset_id = db.execute(
                "INSERT INTO media_assets (workspace_id, product_id, kind, path, phash, origin, license_note, is_test, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (workspace_id, product_id, kind, str(dest), fingerprint, origin, license_note,
                 1 if is_test else 0, db.now_iso()),
            )
            db.execute(
                "INSERT INTO asset_lineage (workspace_id, asset_id, parent_asset_id, op, model, prompt, created_at) "
                "VALUES (?, ?, NULL, ?, ?, ?, ?)",
                (workspace_id, asset_id, op, model, prompt or url or str(source), db.now_iso()),
            )
        except Exception:
            dest.unlink(missing_ok=True)
            raise

        row = db.query_one(
            "SELECT id, path, phash, origin, license_note, kind, created_at FROM media_assets WHERE id = ?",
            (asset_id,),
        )
        return {"asset": row, "deduped": False, "phash": fingerprint, "stored_path": str(dest)}
    finally:
        if tmp_file and tmp_file.exists():
            tmp_file.unlink(missing_ok=True)


def _download(url: str) -> Path:
    if not url.lower().startswith(("http://", "https://")):
        raise BadRequest(f"图片地址不是 http(s)：{url}", "只接受 http(s) 直链", code="E_MEDIA_URL")
    try:
        response = requests.get(
            url,
            timeout=25,
            stream=True,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"},
        )
    except requests.RequestException as exc:
        raise BadRequest(
            f"图片下载失败：{type(exc).__name__}",
            "防盗链常见：让供应商给原图，或先把图下载到本地再挂接；不许把外链直接存库",
            code="E_MEDIA_DOWNLOAD",
        ) from exc
    if response.status_code >= 400:
        raise BadRequest(
            f"图片下载失败 HTTP {response.status_code}",
            "链接可能过期或需要登录；换本地图再试",
            code="E_MEDIA_DOWNLOAD",
        )
    content_type = (response.headers.get("Content-Type") or "").lower()
    if content_type and not content_type.startswith(("image/", "video/")):
        raise BadRequest(f"链接不是图片/视频（{content_type}）", "确认是素材直链，不是网页", code="E_MEDIA_TYPE")

    handle = tempfile.NamedTemporaryFile(prefix="asset_", suffix=".bin", delete=False)
    size = 0
    try:
        for chunk in response.iter_content(64 * 1024):
            if not chunk:
                continue
            size += len(chunk)
            if size > MAX_BYTES:
                raise BadRequest("素材超过 20MB", "压缩后再挂接", code="E_MEDIA_TOO_BIG")
            handle.write(chunk)
    finally:
        handle.close()
    return Path(handle.name)


def _sniff_suffix(path: Path) -> str | None:
    head = path.read_bytes()[:16]
    for magic, suffix in MAGIC:
        if head.startswith(magic):
            return suffix
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    suffix = path.suffix.lower()
    return suffix if suffix in {".jpg", ".jpeg", ".png", ".bmp", ".webp"} else None


def list_assets(product_id: int, workspace_id: str) -> list[dict]:
    rows = db.query(
        "SELECT id, product_id, kind, path, phash, origin, license_note, is_test, created_at "
        "FROM media_assets WHERE workspace_id = ? AND product_id = ? ORDER BY id",
        (workspace_id, product_id),
    )
    if not rows:
        return []
    ids = [row["id"] for row in rows]
    placeholders = ",".join("?" for _ in ids)
    lineage_rows = db.query(
        f"SELECT id, asset_id, parent_asset_id, op, model, prompt, created_at FROM asset_lineage "
        f"WHERE asset_id IN ({placeholders}) ORDER BY id",
        ids,
    )
    by_asset: dict[int, list[dict]] = {}
    for line in lineage_rows:
        by_asset.setdefault(int(line["asset_id"]), []).append(line)
    for row in rows:
        row["lineage"] = by_asset.get(int(row["id"]), [])
    return rows
