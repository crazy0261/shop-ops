"""生成 Instagram 采集会话（一次性）。

用法：
    .venv/bin/python scripts/ig_login.py --username <小号>
    IG_USERNAME=<小号> .venv/bin/python scripts/ig_login.py

会话默认落在 data/ig_session/session-<小号>，之后采集器直接复用。
强烈建议用专用小号：采集在 Instagram 看来就是账号在刷页，主号不要拿来跑。
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from config import settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="登录 Instagram 小号并保存会话文件")
    parser.add_argument("--username", "-u", default=os.environ.get("IG_USERNAME", ""), help="小号用户名")
    parser.add_argument("--session-file", default="", help="会话文件路径（默认 data/ig_session/session-<用户名>）")
    parser.add_argument("--password", default="", help="不传则交互输入，避免进 shell history")
    args = parser.parse_args()

    username = args.username.strip().lstrip("@")
    if not username:
        username = input("小号用户名（不带 @）：").strip().lstrip("@")
    if not username:
        print("没填用户名，先想好用哪个小号再来。")
        return 2

    try:
        import instaloader
    except ImportError:
        print("没装 instaloader：.venv/bin/pip install instaloader")
        return 2

    session_path = Path(args.session_file) if args.session_file else Path(settings.DATA_DIR) / "ig_session" / f"session-{username}"
    session_path.parent.mkdir(parents=True, exist_ok=True)

    password = args.password or getpass.getpass(f"@{username} 的密码（只在本机使用）：")

    loader = instaloader.Instaloader(quiet=False, download_pictures=False, download_videos=False,
                                     save_metadata=False, compress_json=False)
    try:
        loader.login(username, password)
    except instaloader.TwoFactorAuthRequiredException:
        code = input("两步验证码（6 位，或 8 位备份码）：").strip()
        loader.two_factor_login(code)
    except instaloader.BadCredentialsException:
        print("登录失败：账号或密码不对")
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"登录失败：{type(exc).__name__}: {exc}")
        print("如果提示 checkpoint，先在浏览器里打开 Instagram 完成验证，再重跑本脚本。")
        return 1

    loader.save_session_to_file(str(session_path))
    print(f"会话已保存：{session_path}")
    print(f"账号：@{loader.username}")
    print("下一步：在 .env 里写 IG_USERNAME=%s，然后到 ins 采集台点「开始采集」。" % username)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
