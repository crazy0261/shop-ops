#!/usr/bin/env bash
# 通用电商工作台 · 一键装机（macOS / Linux）
#
# 做什么：检查 Python 版本 → 建 .venv → 装依赖 → 复制 .env → 建库
# 不做：不联网下载模型、不改系统 Python、不自动发布任何东西
#
# 用法：
#   bash install.sh            # 装好并打印启动命令
#   bash install.sh --start    # 装好直接起服务（Ctrl+C 退出）
#   PYTHON=python3.12 bash install.sh   # 指定解释器
#
# Windows 用户看 README 的「Windows 三步」，不用这个脚本。

set -eu

cd "$(dirname "$0")"
ROOT="$(pwd)"
PY="${PYTHON:-python3}"
VENV="$ROOT/.venv"
VENV_PY="$VENV/bin/python"

say() { printf '[install] %s\n' "$*"; }
die() { printf '[install] ✗ %s\n' "$*" >&2; exit 1; }

command -v "$PY" >/dev/null 2>&1 || die "找不到 $PY。先装 Python 3.11+，或用 PYTHON=/path/to/python3.11 bash install.sh"

"$PY" - <<'PY' || die "Python 版本不够：需要 3.11+（python3 -V 看一下）"
import sys
if sys.version_info < (3, 11):
    raise SystemExit(1)
PY
say "Python 版本 OK：$("$PY" -V 2>&1)"

if [ ! -x "$VENV_PY" ]; then
  say "建虚拟环境 .venv（只在第一次，约 5 秒）"
  "$PY" -m venv "$VENV" || die "建 venv 失败：Debian/Ubuntu 先 apt install python3-venv"
else
  say "已存在 .venv，跳过创建"
fi

say "装依赖（requirements.txt 白名单：Flask / python-dotenv / requests / openpyxl / pytest）"
"$VENV_PY" -m pip install --upgrade pip -q
"$VENV_PY" -m pip install -r requirements.txt -q
say "依赖装好"

if [ ! -f "$ROOT/.env" ]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
  say "已生成 .env（值全空 = 演示模式；要接真实模型再填 ARK_API_KEY）"
else
  say "已存在 .env，不动它（密钥只留在这里，别提交）"
fi

say "建库（SQLite WAL + 22 张核心表 + 辅助表，自动迁移到 schema v2）"
PYTHONPATH="$ROOT/app" "$VENV_PY" - <<'PY' || die "建库失败，看上面的报错"
from config import settings
settings.ensure_dirs()
from core import db
db.init_db()
info = db.migrate()
print(f"[install] 数据库就绪：{settings.DB_PATH}")
print(f"[install] 迁移：{info}")
PY

case ":$PATH:" in
  *":$VENV/bin:"*) ;;
  *) say "提示：要用 python app/server.py，先 source .venv/bin/activate" ;;
esac

say "装好了。启动命令："
printf '\n    %s app/server.py\n\n' "$VENV_PY"
say "然后打开 http://127.0.0.1:8790/ ，/health 应全绿。"

if [ "${1:-}" = "--start" ]; then
  say "起服务（Ctrl+C 退出）"
  exec "$VENV_PY" app/server.py
fi
