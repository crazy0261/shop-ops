"""感知哈希（pHash）：纯 Python，不引 Pillow。

为什么要自己写：
- 白名单里没有 Pillow / numpy，加依赖要报批；
- W7 素材去重与 W8 封面三重判重都需要“图相似”这一重，不能拿文件名当判重。

能力边界（写清楚，避免被当成万能）：
- 原生支持 8 位、非隔行的 PNG（灰度/RGB/调色板/灰度+Alpha/RGBA）；
- 其它格式（JPEG/HEIC/16 位 PNG）在 macOS 下用系统 `sips` 转成 PNG 再算；
- 转不了就返回 None，调用方必须把“算不出哈希”显式记成数据缺失，不许默默当“不同”。

pHash 口径：32×32 灰度 → 2D DCT → 取左上 8×8（含 DC）→ 中位数二值化 → 64 bit。
库里存 16 位十六进制字符串，比较用汉明距离。
"""

from __future__ import annotations

import binascii
import math
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

PNG_SIGN = b"\x89PNG\r\n\x1a\n"
_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png_gray(data: bytes) -> tuple[int, int, list[float]] | None:
    """返回 (width, height, 灰度像素 list)。不支持就返回 None，不抛异常。"""
    if not data.startswith(PNG_SIGN):
        return None
    pos, idat, plte, trns = 8, [], None, None
    width = height = depth = color = interlace = None
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length  # length + type + body + crc
        if ctype == b"IHDR":
            width, height, depth, color, _comp, _filt, interlace = struct.unpack(">IIBBBBB", body[:13])
        elif ctype == b"PLTE":
            plte = body
        elif ctype == b"tRNS":
            trns = body
        elif ctype == b"IDAT":
            idat.append(body)
        elif ctype == b"IEND":
            break
    if not idat or not width or not height or depth != 8 or interlace != 0 or color not in _CHANNELS:
        return None

    try:
        raw = zlib.decompress(b"".join(idat))
    except zlib.error:
        return None
    stride = width * _CHANNELS[color]
    if len(raw) < height * (stride + 1):
        return None

    prev = bytearray(stride)
    pixels: list[float] = []
    palette = None
    if color == 3:
        if plte is None or len(plte) < 3:
            return None
        palette = [(plte[i], plte[i + 1], plte[i + 2]) for i in range(0, len(plte) - 2, 3)]
        alpha_map = list(trns or b"")

    offset = 0
    for _y in range(height):
        ftype = raw[offset]
        offset += 1
        line = bytearray(raw[offset:offset + stride])
        offset += stride
        if ftype == 1:  # Sub
            for i in range(stride):
                left = line[i - _CHANNELS[color]] if i >= _CHANNELS[color] else 0
                line[i] = (line[i] + left) & 0xFF
        elif ftype == 2:  # Up
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:  # Average
            for i in range(stride):
                left = line[i - _CHANNELS[color]] if i >= _CHANNELS[color] else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for i in range(stride):
                left = line[i - _CHANNELS[color]] if i >= _CHANNELS[color] else 0
                up = prev[i]
                upleft = prev[i - _CHANNELS[color]] if i >= _CHANNELS[color] else 0
                line[i] = (line[i] + _paeth(left, up, upleft)) & 0xFF
        elif ftype != 0:
            return None
        prev = line

        for x in range(width):
            base = x * _CHANNELS[color]
            if color == 0:
                r = g = b = line[base]
                a = 255
            elif color == 2:
                r, g, b = line[base], line[base + 1], line[base + 2]
                a = 255
            elif color == 3:
                idx = line[base]
                if idx >= len(palette):
                    r = g = b = 255
                else:
                    r, g, b = palette[idx]
                a = alpha_map[idx] if idx < len(alpha_map) else 255
            elif color == 4:
                r = g = b = line[base]
                a = line[base + 1]
            else:  # 6
                r, g, b = line[base], line[base + 1], line[base + 2]
                a = line[base + 3]
            gray = 0.299 * r + 0.587 * g + 0.114 * b
            if a < 255:  # 透明底按白底合成，避免把透明区域算成黑色
                gray = (gray * a + 255 * (255 - a)) / 255.0
            pixels.append(gray)
    return width, height, pixels


def _box_resize(gray: list[float], width: int, height: int, size: int) -> list[float]:
    out = [0.0] * (size * size)
    for y in range(size):
        y0, y1 = y * height // size, max(y * height // size + 1, (y + 1) * height // size)
        for x in range(size):
            x0, x1 = x * width // size, max(x * width // size + 1, (x + 1) * width // size)
            total, count = 0.0, 0
            for yy in range(y0, y1):
                row_start = yy * width
                for xx in range(x0, x1):
                    total += gray[row_start + xx]
                    count += 1
            out[y * size + x] = total / count if count else 0.0
    return out


def _dct1d(vec: list[float], k: int) -> list[float]:
    n = len(vec)
    out = []
    for u in range(k):
        cu = math.sqrt(1.0 / n) if u == 0 else math.sqrt(2.0 / n)
        acc = 0.0
        for x, value in enumerate(vec):
            acc += value * math.cos((2 * x + 1) * u * math.pi / (2 * n))
        out.append(cu * acc)
    return out


def phash_from_gray(gray: list[float], width: int, height: int) -> str:
    small = _box_resize(gray, width, height, 32)
    rows = [_dct1d(small[y * 32:(y + 1) * 32], 8) for y in range(32)]
    low = [[0.0] * 8 for _ in range(8)]
    for x in range(8):
        col = [rows[y][x] for y in range(32)]
        coeff = _dct1d(col, 8)
        for u in range(8):
            low[u][x] = coeff[u]
    values = [low[u][v] for u in range(8) for v in range(8)]
    median = sorted(values)[len(values) // 2]
    bits = "".join("1" if v > median else "0" for v in values)
    return f"{int(bits, 2):016x}"


def _sips_to_png(data: bytes) -> bytes | None:
    """macOS 兜底：JPEG/HEIC/16 位 PNG 交给系统 sips 转 8 位 PNG。"""
    if not shutil.which("sips"):
        return None
    tmp_in = tmp_out = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".img", delete=False) as fh:
            fh.write(data)
            tmp_in = fh.name
        tmp_out = tmp_in + ".png"
        proc = subprocess.run(
            ["sips", "-s", "format", "png", "--resampleHeightWidthMax", "512", tmp_in, "--out", tmp_out],
            capture_output=True, timeout=15,
        )
        if proc.returncode != 0 or not Path(tmp_out).exists():
            return None
        return Path(tmp_out).read_bytes()
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        for path in (tmp_in, tmp_out):
            if path:
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    pass


def phash_bytes(data: bytes) -> str | None:
    decoded = decode_png_gray(data)
    if decoded is None:
        converted = _sips_to_png(data)
        if converted:
            decoded = decode_png_gray(converted)
    if decoded is None:
        return None
    width, height, gray = decoded
    if not width or not height:
        return None
    return phash_from_gray(gray, width, height)


def phash_path(path: str | Path) -> str | None:
    p = Path(path)
    if not p.exists() or p.stat().st_size < 1024:
        return None
    try:
        return phash_bytes(p.read_bytes())
    except OSError:
        return None


def hamming(hash_a: str | None, hash_b: str | None) -> int:
    """返回 0–64；任一为空返回 64（调用方应显式区分“缺哈希”，不要当相似）。"""
    if not hash_a or not hash_b:
        return 64
    try:
        a = int(hash_a, 16)
        b = int(hash_b, 16)
    except (TypeError, ValueError):
        return 64
    return bin(a ^ b).count("1")


def demo_png(width: int = 64, height: int = 64, pattern: str = "gradient", shift: int = 0) -> bytes:
    """测试/演示用最小 PNG 生成器（不引入依赖，只写 8 位 RGB 无滤波）。"""
    rows = bytearray()
    for y in range(height):
        rows.extend(b"\x00")  # filter 0
        for x in range(width):
            xx = (x + shift) % width
            if pattern == "gradient":
                v = int(255 * xx / max(1, width - 1))
                rows.extend((v, v, v))
            elif pattern == "checker":
                v = 255 if ((xx // 8) + (y // 8)) % 2 else 16
                rows.extend((v, v, v))
            else:
                rows.extend((40, 40, 40))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 9)

    def chunk(tag: bytes, body: bytes) -> bytes:
        crc = binascii.crc32(tag + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + tag + body + crc.to_bytes(4, "big")

    return PNG_SIGN + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")
