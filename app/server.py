"""Flask 入口：唯一启动文件。

启动：python app/server.py
监听：127.0.0.1:8790（只本机）
"""

from __future__ import annotations

import importlib
import signal
import sys
import traceback
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from flask import Flask, jsonify, request  # noqa: E402
from werkzeug.exceptions import HTTPException  # noqa: E402

from config import print_effective_config, settings  # noqa: E402
from core import db  # noqa: E402
from core.errors import AppError  # noqa: E402
from modules.m0_core import api as m0_api  # noqa: E402
from modules.m0_core import queue  # noqa: E402
from modules.m2_product.selection import api as m2_selection_api  # noqa: E402
from modules.m6_publish import api as m6_api  # noqa: E402
from modules.m7_finance import api as m7_api  # noqa: E402
from modules.m8_insight import api as m8_api  # noqa: E402

app = Flask(__name__, static_folder=str(settings.WEB_DIR), static_url_path="")
app.json.ensure_ascii = False
app.register_blueprint(m0_api.bp)
app.register_blueprint(m2_selection_api.bp)
app.register_blueprint(m6_api.bp)
app.register_blueprint(m7_api.bp)
app.register_blueprint(m8_api.bp)


def _register_business_blueprints(application: Flask) -> list[str]:
    """自动挂载 modules/m*_*/api.py 里的 bp（m1..m8）。

    G0 之后的工作包只加自己的 modules/<包>/api.py，不用再改入口文件；
    单个模块导入失败只跳过并在终端报出来，不拖垮整站。
    """
    registered: list[str] = []
    for api_path in sorted((APP_DIR / "modules").glob("m*_*/api.py")):
        package = f"modules.{api_path.parent.name}.api"
        if package == "modules.m0_core.api":
            continue
        try:
            module = importlib.import_module(package)
        except Exception as exc:  # noqa: BLE001
            print(f"[server] 跳过 {package}：{type(exc).__name__}: {exc}")
            continue
        blueprint = getattr(module, "bp", None)
        if blueprint is None:
            continue
        if blueprint.name in application.blueprints:
            # 有的工作包在 import 时就自注册了；这里只记名，不重复挂
            registered.append(blueprint.name)
            continue
        try:
            application.register_blueprint(blueprint)
        except Exception as exc:  # noqa: BLE001 - 别的组可能自注册/重名，跳过不拖垮整站
            print(f"[server] 蓝图 {blueprint.name} 注册跳过：{type(exc).__name__}: {exc}")
            continue
        registered.append(blueprint.name)
    return registered


REGISTERED_BLUEPRINTS = _register_business_blueprints(app)


@app.get("/health")
def health():
    return jsonify(m0_api.health_snapshot())


@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/favicon.ico")
def favicon():
    return ("", 204)


@app.errorhandler(AppError)
def handle_app_error(exc: AppError):
    return jsonify(exc.payload()), exc.http_status


@app.errorhandler(HTTPException)
def handle_http_error(exc: HTTPException):
    if request.path.startswith("/api/"):
        return jsonify({
            "ok": False,
            "error": {
                "code": "E_NOT_FOUND" if exc.code == 404 else f"E_HTTP_{exc.code}",
                "message": exc.description or exc.name,
                "hint": "接口路径/方法不对；看 README 的接口清单，或 /api/v1/m0/system_status 自检",
            },
        }), exc.code
    return exc


@app.errorhandler(Exception)
def handle_unexpected(exc: Exception):
    traceback.print_exc()
    return jsonify({
        "ok": False,
        "error": {
            "code": "E_INTERNAL",
            "message": f"服务内部错误：{type(exc).__name__}",
            "hint": "看服务端终端最后 20 行；把时间点与接口发给维护的人，不要反复重试写操作",
        },
    }), 500


def bootstrap() -> dict:
    settings.ensure_dirs()
    db.init_db()
    migration = db.migrate()
    queue.register_default_handlers()
    worker = queue.start_worker() if settings.WORKER_ENABLED else {"ok": False, "enabled": False}
    # G4：09:00 生成 T-1 日报；启动时幂等回填最近 3 天（无指标就留空并标缺失）
    report_scheduler = m8_api.start_daily_scheduler()
    return {"migration": migration, "worker": worker, "report_scheduler": report_scheduler}


def _graceful(signum, _frame):
    print(f"[server] 收到退出信号 {signum}，停止 worker 后退出")
    queue.stop_worker()
    sys.exit(0)


def main() -> None:
    signal.signal(signal.SIGTERM, _graceful)
    signal.signal(signal.SIGINT, _graceful)
    print("=" * 72)
    print("[server] 通用电商工作台 · 底座（W1）+ 模型网关与闸门（W2）")
    print_effective_config()
    print("=" * 72)

    info = bootstrap()
    print(f"[server] 数据库就绪：{settings.DB_PATH}（表 {len(db.TABLE_NAMES)} 张，migrate={info['migration']}）")
    print(f"[server] worker：thread_alive={info['worker'].get('thread_alive')} "
          f"interval={settings.WORKER_POLL_INTERVAL}s requeued={info['worker'].get('requeued', 0)}")
    print(f"[server] 监听 http://{settings.HOST}:{settings.PORT}（仅本机）")
    print(f"[server] 业务蓝图：{', '.join(REGISTERED_BLUEPRINTS) or '(无)'}")
    print(f"[server] 演示模式={settings.is_mock}（true 时模型返回结构一致但非真实调用）")
    try:
        app.run(host=settings.HOST, port=settings.PORT, debug=settings.DEBUG, use_reloader=False, threaded=True)
    finally:
        queue.stop_worker()
        print("[server] worker 已停止")


if __name__ == "__main__":
    main()
