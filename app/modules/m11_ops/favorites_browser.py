# -*- coding: utf-8 -*-
"""1688 收藏页浏览器只读采集。

边界：
- 使用本机 Chrome + 独立持久化配置打开 1688 收藏页；
- 只读页面 DOM 里的收藏卡片，不读 cookie、不读浏览器配置、不调用 1688 写接口；
- 首次需要在这个独立浏览器里登录一次 1688，之后复用登录态；
- 采集结果只包含商品编号、标题、价格、主图、详情链接。
"""
from __future__ import annotations

import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from config import settings

ROOT = Path(__file__).resolve().parents[3]
PROFILE_DIR = Path(settings.DATA_DIR) / "1688_browser_profile"
LOGIN_STATE_FILE = Path(settings.DATA_DIR) / ".favorites_login_state.json"
LOGIN_SCRIPT = ROOT / "scripts" / "favorites_login.py"
FAVORITES_URL = "https://purchase.1688.com/favorites/favorite_offer.htm"
MAX_PAGES = 20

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


class FavoritesLoginRequired(Exception):
    code = "E_FAVORITES_LOGIN_REQUIRED"

    def __init__(self, message: str = "需要登录 1688 才能读取收藏夹"):
        self.message = message
        super().__init__(message)


class FavoritesCaptureError(Exception):
    code = "E_FAVORITES_CAPTURE"

    def __init__(self, message: str, hint: str = "刷新 1688 收藏页后再试"):
        self.message = message
        self.hint = hint
        super().__init__(message)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _chrome_channel() -> str:
    # 用系统已装的 Chrome 渠道，避免再下载一份 Playwright Chromium；
    # 不写死任何本机路径：没装 Chrome 时由下面的启动步骤统一转成可读提示。
    return "chrome"


def _launch_context(playwright, headless: bool):
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        PROFILE_DIR.chmod(0o700)
    except Exception:
        pass
    try:
        return playwright.chromium.launch_persistent_context(
            str(PROFILE_DIR),
            headless=headless,
            channel=_chrome_channel(),
            viewport={"width": 1280, "height": 900},
            args=["--disable-blink-features=AutomationControlled"],
        )
    except Exception as exc:  # noqa: BLE001
        raise FavoritesCaptureError(
            "本机没有找到可用的 Google Chrome",
            "安装 Chrome 后再试，或用工作台的 JSON 导入作为兜底",
        ) from exc


def _is_login_page(page) -> bool:
    url = str(getattr(page, "url", "") or "")
    if "login.taobao.com" in url or "login.1688.com" in url:
        return True
    try:
        head = (page.locator("body").inner_text(timeout=900) or "")[:500]
    except Exception:
        return False
    return any(marker in head for marker in ("扫码登录", "账号登录", "请登录", "登录后查看", "登录/注册"))


def _read_page(page) -> dict:
    raw = page.evaluate(READ_SCRIPT)
    try:
        return json.loads(raw)
    except Exception as exc:  # noqa: BLE001
        raise FavoritesCaptureError("收藏页内容解析失败") from exc


def _wait_page_change(page, before: str | None) -> None:
    deadline = time.time() + 8
    while time.time() < deadline:
        try:
            current = page.locator(".next-pagination-item.current").inner_text(timeout=500).strip()
            if current and current != before:
                return
        except Exception:
            pass
        page.wait_for_timeout(300)


def capture_favorites() -> dict:
    """打开收藏页并采集全部当前页；失败抛 FavoritesLoginRequired / FavoritesCaptureError。"""
    try:
        # 可选依赖：没装 playwright 时不影响其余功能，只关闭浏览器采集入口。
        sync_playwright = importlib.import_module("playwright.sync_api").sync_playwright
    except Exception as exc:  # noqa: BLE001
        raise FavoritesCaptureError(
            "本机缺少浏览器采集依赖",
            "在项目 .venv 里安装 playwright 后再试",
        ) from exc

    with sync_playwright() as p:
        context = _launch_context(p, headless=True)
        page = context.pages[0] if context.pages else context.new_page()
        page.set_default_timeout(15000)
        try:
            page.goto(FAVORITES_URL, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1200)
            if _is_login_page(page):
                raise FavoritesLoginRequired()
            try:
                page.wait_for_selector(
                    ".favorite-offers-wrap, .favorite-offers-offer-list-empty-bg, .next-pagination",
                    timeout=12000,
                )
            except Exception:
                if _is_login_page(page):
                    raise FavoritesLoginRequired()
                raise FavoritesCaptureError("1688 收藏页没有加载出商品列表")

            collected: dict[str, dict] = {}
            pages = 0
            declared_total = None
            invalid_count = None
            empty = False
            last_page = None

            for _ in range(MAX_PAGES):
                data = _read_page(page)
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
                next_btn = page.locator(".next-pagination-item.next")
                if next_btn.count() == 0:
                    break
                try:
                    next_btn.first.click(timeout=5000)
                except Exception:
                    break
                _wait_page_change(page, before)

            items = list(collected.values())
            return {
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
        finally:
            try:
                context.close()
            except Exception:
                pass


def _pid_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def login_status() -> dict:
    state = {}
    if LOGIN_STATE_FILE.is_file():
        try:
            state = json.loads(LOGIN_STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    pid = int(state.get("pid") or 0)
    running = bool(pid and _pid_running(pid))
    return {
        "status": state.get("status") or ("running" if running else "idle"),
        "running": running,
        "started_at": state.get("started_at"),
        "finished_at": state.get("finished_at"),
        "message": state.get("message"),
    }


def start_login_window() -> dict:
    if not LOGIN_SCRIPT.is_file():
        raise FavoritesCaptureError("登录脚本不存在", "检查 scripts/favorites_login.py")
    current = login_status()
    if current.get("running"):
        return current
    LOGIN_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOGIN_STATE_FILE.write_text(json.dumps({
        "status": "starting",
        "started_at": now_iso(),
        "message": "正在打开 1688 登录窗口",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGIN_STATE_FILE.chmod(0o600)
    log_path = Path(settings.DATA_DIR) / "favorites_login.log"
    with log_path.open("a", encoding="utf-8") as logf:
        proc = subprocess.Popen(
            [sys.executable, str(LOGIN_SCRIPT), str(PROFILE_DIR)],
            cwd=str(ROOT),
            env=os.environ.copy(),
            start_new_session=True,
            stdout=logf,
            stderr=subprocess.STDOUT,
        )
    return {"status": "starting", "running": True, "pid": proc.pid, "started_at": now_iso()}
