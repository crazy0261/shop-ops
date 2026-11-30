"""W6 平台客户端：沙箱实现 + 预留真实接口位。

现状（回执里也会写）：
- 主脑未提供测试店凭证，config.py（G0 维护）里也没有平台配置项；
- 因此这里只实现**确定性沙箱**：接口签名、错误码、返回结构按官方口径留好，
  平台引用带 SBX- 前缀，绝不伪装成真实店铺；
- 要接真实店：先由主脑给测试店凭证，再由 G0 在 config.py 增加配置项，本文件只换实现。
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

from core.errors import AppError

SANDBOX_PREFIX = "SBX-P-"
ALLOWED_SUFFIX = {".png", ".jpg", ".jpeg"}
MIN_IMAGE_PX = 600


class PlatformError(AppError):
    code = "E_PLATFORM"
    http_status = 400


def mode() -> dict:
    return {
        "mode": "sandbox",
        "label": "沙箱模拟",
        "sandbox": True,
        "note": "无测试店凭证：提交只写沙箱引用 SBX-P-*，不是真实店铺数据",
        "live_blockers": [
            "测试店 app_key / app_secret / shop_id 未提供（等主脑）",
            "config.py 未增加平台配置项（G0 维护，不许 G2 改）",
        ],
    }


# ---------------------------------------------------------------- 图片信息（不依赖 Pillow）

def media_info(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        return {"ok": False, "error": "文件不存在", "path": str(p)}
    data = p.read_bytes()[:4096]
    size = p.stat().st_size
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        if len(data) < 24 or data[12:16] != b"IHDR":
            return {"ok": False, "error": "PNG 头不完整", "path": str(p)}
        width, height = struct.unpack(">II", data[16:24])
        return {"ok": True, "format": "png", "width": int(width), "height": int(height), "bytes": size, "path": str(p)}
    if data[:2] == b"\xff\xd8":
        width = height = 0
        index = 2
        while index + 9 < len(data):
            if data[index] != 0xFF:
                index += 1
                continue
            marker = data[index + 1]
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                index += 2
                continue
            length = struct.unpack(">H", data[index + 2:index + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                height, width = struct.unpack(">HH", data[index + 5:index + 9])
                break
            index += 2 + length
        if width and height:
            return {"ok": True, "format": "jpeg", "width": int(width), "height": int(height), "bytes": size, "path": str(p)}
        return {"ok": False, "error": "JPEG 尺寸解析失败", "path": str(p)}
    return {"ok": False, "error": "只支持 PNG/JPG", "path": str(p)}


def _sha(path: Path) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:10]
    return digest


# ---------------------------------------------------------------- 沙箱 API

def upload_image(path: str | Path) -> dict:
    info = media_info(path)
    if not info.get("ok"):
        raise PlatformError(
            f"图片不合格：{info.get('error')}（{Path(path).name}）",
            "换 PNG/JPG，短边至少 600px；演示占位图应 ≥600×600",
            code="E_PLATFORM_IMAGE_INVALID",
            extra={"path": str(path)},
        )
    if info["width"] < MIN_IMAGE_PX or info["height"] < MIN_IMAGE_PX:
        raise PlatformError(
            f"图片尺寸 {info['width']}×{info['height']} 小于 {MIN_IMAGE_PX}px",
            "按平台要求短边 ≥600px，建议 1:1、600×600 以上",
            code="E_PLATFORM_IMAGE_SIZE",
            extra={"width": info["width"], "height": info["height"]},
        )
    uri = f"sandbox://shop/img/{_sha(Path(path))}"
    return {"platform_uri": uri, "width": info["width"], "height": info["height"],
            "bytes": info["bytes"], "sandbox": True}


def listing_check(payload: dict) -> dict:
    """预留的平台侧预检接口：真实接入时换成官方 listing_check。"""
    issues = []
    title = str(payload.get("title") or "")
    if not 25 <= len(title) <= 255:
        issues.append({"code": "E_PLATFORM_TITLE", "message": f"标题长度 {len(title)} 不在 25–255",
                       "fix": "把标题控制在 25–255 字符"})
    if len(str(payload.get("description") or "")) < 200:
        issues.append({"code": "E_PLATFORM_DESC", "message": "描述短于 200 字符", "fix": "补规格与使用场景，别写空话"})
    images = payload.get("images") or []
    if not images:
        issues.append({"code": "E_PLATFORM_IMAGE", "message": "没有平台图片 URI", "fix": "先上传图片拿 platform_uri 再挂 listing"})
    if not payload.get("category_path"):
        issues.append({"code": "E_PLATFORM_CATEGORY", "message": "缺类目路径", "fix": "在 category_map.json 里配好类目路径"})
    return {"ok": not issues, "codes": issues, "mode": "sandbox"}


def create_product(payload: dict) -> dict:
    issues = listing_check(payload)
    if not issues["ok"]:
        first = issues["codes"][0]
        raise PlatformError(first["message"], first["fix"], code=first["code"])
    price = payload.get("price") or {}
    try:
        amount = float(price.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0
    if amount <= 0:
        raise PlatformError("价格必须大于 0", "先在选品台补市场价，再重试提交", code="E_PLATFORM_PRICE")

    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    ref = SANDBOX_PREFIX + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
    return {
        "platform_ref": ref,
        "status": "UNDER_REVIEW",
        "sandbox": True,
        "raw": {"id": ref, "status": "UNDER_REVIEW", "shop": "sandbox"},
    }


def get_status(platform_ref: str) -> dict:
    if not platform_ref or not str(platform_ref).startswith(SANDBOX_PREFIX):
        return {"status": "REJECTED", "reason": "unknown platform_ref", "sandbox": True}
    return {"status": "LIVE", "reason": "", "sandbox": True}
