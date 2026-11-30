# -*- coding: utf-8 -*-
"""打开一个可见的 Chrome 窗口，让用户完成 1688 登录。

登录完成后脚本自动关闭浏览器，并写 ready 状态；不读取 cookie。
"""
from __future__ import annotations

import importlib
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
STATE_FILE = DATA_DIR / ".favorites_login_state.json"
LOG_FILE = DATA_DIR / "favorites_login.log"
FAVORITES_URL = "https://purchase.1688.com/favorites/favorite_offer.htm"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(message: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as fh:
        fh.write(f"{now_iso()} {message}\n")


def write_state(status: str, message: str, **extra) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "status": status,
        "message": message,
        "pid": 0 if status in {"ready", "failed"} else __import__("os").getpid(),
        "started_at": extra.pop("started_at", None) or now_iso(),
        "finished_at": now_iso() if status in {"ready", "failed"} else None,
    }
    payload.update(extra)
    STATE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    STATE_FILE.chmod(0o600)


def is_favorites_ready(page) -> bool:
    if "login.taobao.com" in page.url or "login.1688.com" in page.url:
        return False
    try:
        return page.locator(
            ".favorite-offers-wrap, .favorite-offers-offer-list-empty-bg, .next-pagination"
        ).count() > 0
    except Exception:
        return False


def try_dismiss_site_switch(page) -> None:
    for text in ("OK", "确定"):
        try:
            button = page.get_by_text(text, exact=True).first
            if button.is_visible(timeout=800):
                button.click(timeout=800)
                return
        except Exception:
            continue


def main() -> int:
    profile = Path(sys.argv[1]) if len(sys.argv) > 1 else DATA_DIR / "1688_browser_profile"
    profile.mkdir(parents=True, exist_ok=True)
    try:
        profile.chmod(0o700)
    except Exception:
        pass
    write_state("running", "登录窗口已打开，请用 1688 或淘宝 App 扫码")
    log(f"login window starting profile={profile}")
    try:
        # 可选依赖：只在这个登录脚本里按需加载，不影响工作台其他页面。
        sync_playwright = importlib.import_module("playwright.sync_api").sync_playwright
        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                str(profile),
                headless=False,
                channel="chrome",
                viewport={"width": 1100, "height": 800},
                args=["--disable-blink-features=AutomationControlled"],
            )
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(FAVORITES_URL, wait_until="domcontentloaded", timeout=30000)
            try:
                page.bring_to_front()
            except Exception:
                pass
            try_dismiss_site_switch(page)
            deadline = time.time() + 300
            while time.time() < deadline:
                if page.is_closed():
                    write_state("failed", "登录窗口被关闭")
                    return 1
                if is_favorites_ready(page):
                    try_dismiss_site_switch(page)
                    write_state("ready", "1688 已登录，收藏页已打开")
                    log("login ready")
                    page.wait_for_timeout(800)
                    context.close()
                    return 0
                page.wait_for_timeout(1200)
            write_state("failed", "等待登录超时，请重新点登录")
            log("login timeout")
            context.close()
            return 1
    except Exception as exc:  # noqa: BLE001
        log(f"login failed: {type(exc).__name__}: {exc}")
        write_state("failed", f"登录窗口启动失败：{type(exc).__name__}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
