#!/usr/bin/env python3
"""把本机后端返回的样例 JSON 抓成静态快照，供前端 mock 使用。

只在「已经跑起来、并且库里有演示数据」时执行一次，产出 app/web/mock-data.js。
之后前端不再依赖后端：页面加载 mock.js，直接读这份快照。

    .venv/bin/python scripts/build_mock_data.py
"""

from __future__ import annotations

import base64
import json
import re
import sqlite3
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "app" / "web"
DB = ROOT / "data" / "workbench.db"
BASE = "http://127.0.0.1:8790"
SKIP = ("export", "download", "snapshot_upload")

# 1) 页面脚本里出现过的接口
paths: set[str] = set()
for js in list(WEB.glob("*.js")) + list((WEB / "pages").glob("*.js")):
    text = js.read_text(encoding="utf-8", errors="ignore")
    for match in re.findall(r"['\"`](/api/v[0-9]+/[a-zA-Z0-9_/]+)", text):
        paths.add(match.rstrip("/"))

# 2) 源码里声明的 GET 路由（补全页面没写死的）
for api in (ROOT / "app" / "modules").rglob("api.py"):
    text = api.read_text(encoding="utf-8")
    prefix = re.search(r'url_prefix\s*=\s*["\']([^"\']*)["\']', text)
    pref = prefix.group(1) if prefix else ""
    for route in re.findall(r'@\w+\.get\(\s*["\']([^"\']+)["\']', text):
        if "<" in route:
            continue
        paths.add((pref + route) if pref and not route.startswith(pref) else route)


# 3) 详情类接口需要真实 id：从库里取前几个
def ids_from(table: str, limit: int = 3) -> list[int]:
    try:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        rows = con.execute(f"SELECT id FROM {table} ORDER BY id LIMIT {limit}").fetchall()
        con.close()
        return [int(r[0]) for r in rows]
    except Exception:
        return []


ID_POOL = {
    "product": ids_from("products"), "listing": ids_from("listings"),
    "content": ids_from("content_items", 8), "plan": ids_from("publish_plans"),
    "production": ids_from("productions"), "video": ids_from("video_items"),
    "reference": ids_from("reference_items"), "card": ids_from("selection_cards"),
    "set": ids_from("image_sets"), "asset": ids_from("media_assets"),
}


def queries_for(path: str) -> list[str]:
    out = [""]
    tail = path.rsplit("/", 1)[-1]
    pairs: list[tuple[str, str]] = []
    if "product" in tail:
        pairs += [("product_id", "product"), ("id", "product")]
    if "listing" in tail:
        pairs += [("listing_id", "listing"), ("id", "listing")]
    if tail in ("plan", "plans"):
        pairs += [("id", "plan")]
    if "production" in tail:
        pairs += [("id", "production"), ("production_id", "production")]
    if "video_item" in tail:
        pairs += [("id", "video")]
    if "reference_item" in tail:
        pairs += [("id", "reference")]
    if "card" in tail:
        pairs += [("card_id", "card")]
    if "run" in tail:
        pairs += [("run_id", "card")]
    if tail in ("group", "set"):
        pairs += [("content_item_id", "content"), ("id", "set")]
    if tail == "asset" or "asset_preview" in tail:
        pairs += [("id", "asset")]
    if "evidence" in tail:
        pairs += [("id", "plan")]
    if not pairs:
        pairs += [("id", "product")]
    for name, key in pairs:
        for value in ID_POOL.get(key) or [1]:
            out.append(f"?{name}={value}")
    return out


captured: dict[str, dict] = {}
failed: list[str] = []
for path in sorted(paths):
    if any(word in path for word in SKIP):
        continue
    hit = None
    for query in queries_for(path):
        try:
            with urllib.request.urlopen(BASE + path + query, timeout=25) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            if isinstance(body, dict) and body.get("ok") is not False:
                hit = body
                break
        except Exception:
            continue
    if hit is None:
        failed.append(path)
    else:
        captured[path] = hit


# 3b) 少数详情接口参数名特殊，单独补一轮
HINTS = {
    "/api/v1/m2/field_evidence": ("id", "product"),
    "/api/v1/m4/group": ("content_item_id", "content"),
    "/api/v1/m5/analysis": ("content_item_id", "content"),
    "/api/v1/m5/reference_collection": ("id", "reference"),
    "/api/v1/m6/storyboards": ("production_id", "production"),
    "/api/v1/m6/directions": ("production_id", "production"),
    "/api/v1/m6/prompts": ("production_id", "production"),
    "/api/v1/m5/studio/batch": ("id", "set"),
    "/api/v1/ops/review_item": ("id", "video"),
}
for path, (param, pool) in HINTS.items():
    if path in captured:
        continue
    for value in ID_POOL.get(pool) or [1]:
        try:
            with urllib.request.urlopen(BASE + path + f"?{param}={value}", timeout=20) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            if isinstance(body, dict) and body.get("ok") is not False:
                captured[path] = body
                if path in failed:
                    failed.remove(path)
                break
        except Exception:
            continue


# 4) 图片/文件地址 → 内联 data URI（后端不参与也能显示）
MEDIA_DIR = ROOT / "data" / "media" / "demo"
svgs = sorted(MEDIA_DIR.glob("*.svg")) if MEDIA_DIR.exists() else []
DATA_URIS = ["data:image/svg+xml;base64," + base64.b64encode(p.read_bytes()).decode() for p in svgs]
FILE_ROUTE = re.compile(
    r"^/api/v1/(m3|m4|m5|m6|m9|ops)/(asset_file|asset_preview|reference_file|video_cover|"
    r"video_file|local_image|cover|thumb|file)(\?|$)"
)
_counter = {"n": 0}


def rewrite(node):
    if isinstance(node, dict):
        return {k: rewrite(v) for k, v in node.items()}
    if isinstance(node, list):
        return [rewrite(v) for v in node]
    if isinstance(node, str) and DATA_URIS and (FILE_ROUTE.match(node) or "/data/media/demo/" in node):
        uri = DATA_URIS[_counter["n"] % len(DATA_URIS)]
        _counter["n"] += 1
        return uri
    return node


captured = rewrite(captured)
out = WEB / "mock-data.js"
out.write_text(
    "/* 前端演示快照：页面走查用的静态数据，不含任何账号/店铺/商品真实信息。\n"
    " * 重新生成：scripts/build_mock_data.py（需要本机后端 + 演示库）\n"
    " */\n"
    "window.__MOCK_DATA__ = "
    + json.dumps(captured, ensure_ascii=False, separators=(",", ":"))
    + ";\n",
    encoding="utf-8",
)

print(f"抓到 {len(captured)} 个接口，未取到 {len(failed)} 个")
print(f"内联占位图 {len(DATA_URIS)} 张 / 替换 {_counter['n']} 处；输出 {out.name}（{out.stat().st_size / 1024:.0f} KB）")
if failed:
    print("未覆盖：", ", ".join(failed[:12]), "…" if len(failed) > 12 else "")
