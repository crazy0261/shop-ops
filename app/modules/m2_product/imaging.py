"""素材指纹：dHash（感知哈希）+ 文件内容指纹兜底。

不引第三方依赖：用 macOS 自带 sips 把图缩到 9×8 的 BMP，再用纯标准库解析像素算 dHash。
sips 不可用（非 macOS / 图片损坏）时退化为 SHA256 内容指纹——只保证"同一文件"判重，
并在返回值前缀里写清楚，不假装是感知哈希。
"""

from __future__ import annotations

import hashlib
import struct
import subprocess
import tempfile
from pathlib import Path


def phash(path: str | Path) -> str:
    file_path = Path(path)
    try:
        digest = _dhash_via_sips(file_path)
        return f"dh:{digest}"
    except Exception:  # noqa: BLE001 - 任何失败都退化为内容指纹
        return _sha256_fingerprint(file_path)


def _sha256_fingerprint(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            sha.update(chunk)
    return f"sha256:{sha.hexdigest()[:32]}"


def _dhash_via_sips(path: Path) -> str:
    with tempfile.TemporaryDirectory(prefix="phash_") as tmp:
        target = Path(tmp) / "thumb.bmp"
        result = subprocess.run(
            ["sips", "-z", "8", "9", "-s", "format", "bmp", str(path), "--out", str(target)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if result.returncode != 0 or not target.exists():
            raise RuntimeError(f"sips 转换失败：{result.stderr.strip()[:120]}")
        pixels = _read_bmp_gray(target, expect_w=9, expect_h=8)
    bits: list[int] = []
    for row in pixels:
        for x in range(8):
            bits.append(1 if row[x + 1] > row[x] else 0)
    if len(bits) != 64:  # pragma: no cover - 尺寸异常
        raise RuntimeError(f"dHash 位数异常：{len(bits)}")
    value = 0
    for bit in bits:
        value = (value << 1) | bit
    return f"{value:016x}"


def _read_bmp_gray(path: Path, expect_w: int, expect_h: int) -> list[list[int]]:
    data = path.read_bytes()
    if data[:2] != b"BM":
        raise ValueError("不是 BMP")
    offset = struct.unpack_from("<I", data, 10)[0]
    header_size = struct.unpack_from("<I", data, 14)[0]
    if header_size < 40:
        raise ValueError("BMP 头太短")
    width = struct.unpack_from("<i", data, 18)[0]
    height_raw = struct.unpack_from("<i", data, 22)[0]
    bpp = struct.unpack_from("<H", data, 28)[0]
    compression = struct.unpack_from("<I", data, 30)[0]
    if compression != 0 or bpp not in (24, 32):
        raise ValueError(f"不支持的 BMP：bpp={bpp} compression={compression}")
    height = abs(height_raw)
    top_down = height_raw < 0
    if width != expect_w or height != expect_h:
        raise ValueError(f"缩略图尺寸不对：{width}x{height}")
    stride = ((bpp * width + 31) // 32) * 4

    rows: list[list[int]] = []
    for y in range(height):
        src_y = y if top_down else height - 1 - y
        row_start = offset + src_y * stride
        row: list[int] = []
        for x in range(width):
            pos = row_start + x * (bpp // 8)
            b = data[pos]
            g = data[pos + 1]
            r = data[pos + 2]
            row.append(int(0.299 * r + 0.587 * g + 0.114 * b))
        rows.append(row)
    return rows
