# -*- coding: utf-8 -*-
"""本机 1688 收藏页只读采集桥。

只做三件事：
1. 用已登录的浏览器打开 1688 收藏页；
2. 只读页面 DOM，抓当前收藏商品；
3. 返回 JSON 给工作台导入候选池。

不读 cookie、不读浏览器配置、不调用 1688 写接口，也不改收藏关系。
"""
from __future__ import annotations

import importlib
import json
import os
import secrets
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
TOKEN_FILE = DATA_DIR / ".favorites_bridge_token"
LOG_FILE = DATA_DIR / "favorites_bridge.log"
FAVORITES_URL = "https://purchase.1688.com/favorites/favorite_offer.htm"
PORT = int(os.environ.get("FAVORITES_BRIDGE_PORT") or 8792)
MAX_PAGES = 20


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(message: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    line = f"{now_iso()} {message}\n"
    with LOG_FILE.open("a", encoding="utf-8") as fh:
        fh.write(line)


def make_token() -> str:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if TOKEN_FILE.is_file():
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(32)
    TOKEN_FILE.write_text(token + "\n", encoding="utf-8")
    TOKEN_FILE.chmod(0o600)
    return token


class BridgeError(Exception):
    def __init__(self, code: str, message: str, hint: str = "", status: int = 502):
        self.code = code
        self.message = message
        self.hint = hint
        self.status = status
        super().__init__(message)


def _bu():
    # 可选依赖：仅在存在本机浏览器桥时按需加载，普通安装不需要它。
    return importlib.import_module("aha_browser_use")


def _ensure_browser() -> None:
    try:
        _bu().current_tab()
    except Exception as exc:  # noqa: BLE001
        log(f"browser offline: {type(exc).__name__}: {exc}")
        raise BridgeError(
            "E_FAVORITES_BROWSER_OFFLINE",
            "浏览器采集服务没有连上当前浏览器",
            "重新打开工作台页面后再试；如果还不行，重启本机工作台与浏览器采集服务",
            503,
        ) from exc


def _find_or_open_tab():
    bu = _bu()
    tabs = bu.list_tabs()
    for tab in tabs:
        if "purchase.1688.com/favorites/favorite_offer.htm" in str(tab.get("url") or ""):
            return tab
    tab = bu.new_tab(FAVORITES_URL)
    time.sleep(0.8)
    return tab


def _page_text() -> str:
    bu = _bu()
    try:
        return bu.get_page_text(max_chars=1600) or ""
    except Exception:
        return ""


def _looks_like_login(text: str) -> bool:
    head = text[:500]
    markers = ("扫码登录", "账号登录", "请登录", "登录后查看", "登录/注册")
    return any(marker in head for marker in markers)


def _wait_for_list() -> None:
    bu = _bu()
    try:
        bu.wait_for_element(
            ".favorite-offers-wrap, .favorite-offers-offer-list-empty-bg, .next-pagination",
            visible=True,
            timeout=10,
        )
    except Exception:
        # 空收藏夹和登录页都可能没有列表；交给下面的读取和登录判断。
        pass


READ_SCRIPT = r"""
(() => {
  const root = document.querySelector('.favorite-offers-offer-list-content');
  const empty = !!document.querySelector('.favorite-offers-offer-list-empty-bg');
  const current = document.querySelector('.next-pagination-item.current');
  const next = document.querySelector('.next-pagination-item.next');
  const totalMatch = (document.body.innerText || '').match(/全部商品\s*\((\d+)\)/);
  const invalidMatch = (document.body.innerText || '').match(/失效\s*\((\d+)\)/);
  const items = [];
  if (root) {
    for (const card of root.querySelectorAll('.favorite-offers-offer')) {
      const link = card.querySelector('a.favorite-offers-offer-content[href*="/offer/"]');
      const href = link ? link.getAttribute('href') : '';
      const match = String(href || '').match(/\/offer\/(\d+)\.html/);
      if (!match) continue;
      const img = card.querySelector('.favorite-offers-offer-image img');
      const titleEl = card.querySelector('.favorite-offers-offer-title');
      const priceEl = card.querySelector('.favorite-offers-offer-price');
      const title = (titleEl ? titleEl.innerText : '').trim();
      if (!title) continue;
      let image = img ? (img.currentSrc || img.src || img.getAttribute('data-src') || '') : '';
      if (image.startsWith('//')) image = 'https:' + image;
      let detail = href;
      if (detail.startsWith('//')) detail = 'https:' + detail;
      if (detail.startsWith('/')) detail = 'https://detail.1688.com' + detail;
      items.push({
        offer_id: match[1],
        title: title,
        price: (priceEl ? priceEl.innerText : '').replace(/\s+/g, '').trim(),
        image: image,
        detail_url: detail
      });
    }
  }
  return JSON.stringify({
    items,
    empty,
    page: current ? (current.innerText || '').trim() : null,
    nextDisabled: !next || next.disabled === true,
    declared_total: totalMatch ? Number(totalMatch[1]) : null,
    invalid_count: invalidMatch ? Number(invalidMatch[1]) : null
  });
})()
"""


def _read_page() -> dict:
    bu = _bu()
    raw = bu.js(READ_SCRIPT)
    try:
        return json.loads(raw)
    except Exception as exc:  # noqa: BLE001
        raise BridgeError(
            "E_FAVORITES_PARSE",
            "收藏页内容解析失败",
            "刷新 1688 收藏页，确认页面已正常打开后再试",
        ) from exc


def _wait_page_change(before: str | None) -> None:
    bu = _bu()
    deadline = time.time() + 8
    while time.time() < deadline:
        try:
            data = _read_page()
            if data.get("page") and data.get("page") != before:
                return
            if data.get("nextDisabled"):
                return
        except Exception:
            pass
        time.sleep(0.35)


def capture_favorites() -> dict:
    """只读采集收藏页；返回商品字段，不返回账号、订单或浏览器会话信息。"""
    _ensure_browser()
    bu = _bu()
    tab = _find_or_open_tab()
    bu.switch_tab(tab)
    bu.wait_for_load(timeout=8)
    _wait_for_list()

    text = _page_text()
    if _looks_like_login(text):
        raise BridgeError(
            "E_FAVORITES_LOGIN_REQUIRED",
            "1688 登录已失效，采集服务看不到收藏页",
            "在浏览器里打开 1688 并完成一次登录，然后回到工作台点「一键同步」",
            401,
        )

    collected: dict[str, dict] = {}
    pages = 0
    declared_total = None
    invalid_count = None
    empty = False
    last_page = None

    for _ in range(MAX_PAGES):
        data = _read_page()
        pages += 1
        last_page = data.get("page")
        if declared_total is None:
            declared_total = data.get("declared_total")
        if invalid_count is None:
            invalid_count = data.get("invalid_count")
        empty = bool(data.get("empty"))
        for item in data.get("items") or []:
            offer_id = str(item.get("offer_id") or "").strip()
            if offer_id.isdigit() and item.get("title"):
                collected[offer_id] = item
        if data.get("nextDisabled"):
            break
        before = data.get("page")
        try:
            bu.click(bu.css(".next-pagination-item.next", match="first"))
        except Exception:
            break
        _wait_page_change(before)

    items = list(collected.values())
    result = {
        "ok": True,
        "source": "1688 收藏页 · 浏览器只读采集",
        "source_url": FAVORITES_URL,
        "captured_at": now_iso(),
        "count": len(items),
        "declared_total": declared_total,
        "invalid_count": invalid_count,
        "pages": pages,
        "last_page": last_page,
        "empty": empty,
        "items": items,
    }
    log(f"capture ok count={len(items)} pages={pages} declared={declared_total} invalid={invalid_count}")
    return result


class Handler(BaseHTTPRequestHandler):
    server_version = "FavoritesBridge/1.0"

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        token = make_token()
        return self.headers.get("X-Bridge-Token", "").strip() == token

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, {"ok": True, "service": "1688-favorites-bridge", "pid": os.getpid()})
            return
        self._send(404, {"ok": False, "message": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/sync":
            self._send(404, {"ok": False, "message": "not found"})
            return
        if not self._authorized():
            self._send(403, {"ok": False, "code": "E_BRIDGE_TOKEN", "message": "采集服务令牌不对"})
            return
        try:
            result = capture_favorites()
            self._send(200, result)
        except BridgeError as exc:
            log(f"capture error {exc.code}: {exc.message}")
            self._send(exc.status, {
                "ok": False,
                "code": exc.code,
                "message": exc.message,
                "hint": exc.hint,
            })
        except Exception as exc:  # noqa: BLE001
            log(f"capture crashed: {type(exc).__name__}: {exc}")
            self._send(502, {
                "ok": False,
                "code": "E_FAVORITES_CAPTURE",
                "message": "收藏页采集失败",
                "hint": "刷新 1688 收藏页后再试；如果还不行，重启浏览器采集服务",
            })

    def log_message(self, fmt, *args):  # noqa: A003
        log(f"http {self.address_string()} {fmt % args}")


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    token = make_token()
    log(f"bridge starting port={PORT} pid={os.getpid()}")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        log("bridge stopped")


if __name__ == "__main__":
    main()
