"""集中配置：唯一读取 .env 的地方。

约定（契约第五节）：
- 只认 ARK_API_KEY / ARK_BASE_URL / ARK_MODEL_* 这组配置项；
- 缺项给默认值，启动时打印生效配置（密钥打码）；
- 其它模块不许直接读 os.environ，一律 from config import settings。
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
WEB_DIR = APP_DIR / "web"

load_dotenv(ROOT / ".env", override=False)

VERSION = "3.4.0"


def _env(name: str, default: str = "") -> str:
    value = os.getenv(name)
    return default if value is None or value.strip() == "" else value.strip()


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    raw = _env(name, "1" if default else "0").lower()
    return raw in {"1", "true", "yes", "on"}


class Settings:
    """进程内唯一配置对象。测试可直接改属性。"""

    def __init__(self) -> None:
        self.VERSION = VERSION
        self.ROOT = ROOT
        self.APP_DIR = APP_DIR
        self.WEB_DIR = WEB_DIR

        self.HOST = _env("WORKBENCH_HOST", "127.0.0.1")
        self.PORT = _int("WORKBENCH_PORT", 8790)
        self.DEBUG = _bool("WORKBENCH_DEBUG", False)
        self.DEFAULT_WORKSPACE = _env("WORKBENCH_WORKSPACE", "demo")

        self.DATA_DIR = Path(_env("WORKBENCH_DATA_DIR", str(ROOT / "data")))
        self.DB_PATH = Path(_env("WORKBENCH_DB_PATH", str(self.DATA_DIR / "workbench.db")))
        self.EXPORT_DIR = Path(_env("WORKBENCH_EXPORT_DIR", str(ROOT / "exports")))
        # DesignKit CLI 绝对路径；留空则从 PATH 找 designkit。
        self.DESIGNKIT_BIN = _env("DESIGNKIT_BIN", "")
        self.EVIDENCE_DIR = Path(_env("WORKBENCH_EVIDENCE_DIR", str(ROOT / "docs" / "evidence")))

        # 模型通道：只读这一组。端点根地址不写默认值，避免代码里出现厂商名；
        # 真实模式必须在 .env 里显式配置 ARK_BASE_URL（见 .env.example）。
        self.ARK_API_KEY = _env("ARK_API_KEY")
        self.ARK_BASE_URL = _env("ARK_BASE_URL")
        self.ARK_MODEL_TEXT = _env("ARK_MODEL_TEXT")
        self.ARK_MODEL_VISION = _env("ARK_MODEL_VISION")
        self.ARK_MODEL_IMAGE = _env("ARK_MODEL_IMAGE")
        self.ARK_MODEL_VIDEO = _env("ARK_MODEL_VIDEO")
        self.ARK_MODEL_AUDIO = _env("ARK_MODEL_AUDIO")
        self.LLM_MODE = _env("LLM_MODE", "auto").lower()  # auto / mock / live
        self.LLM_TIMEOUT = _float("LLM_TIMEOUT", 60.0)

        # 任务队列
        self.WORKER_ENABLED = _bool("WORKER_ENABLED", True)
        self.WORKER_POLL_INTERVAL = _float("WORKER_POLL_INTERVAL", 5.0)
        self.TASK_MAX_ATTEMPTS = _int("TASK_MAX_ATTEMPTS", 3)

        # 合规闸门阈值
        self.GUARD_PUBLISH_DAILY_LIMIT = _int("GUARD_PUBLISH_DAILY_LIMIT", 8)
        self.GUARD_VARIANT_SIMILARITY = _float("GUARD_VARIANT_SIMILARITY", 0.90)
        self.GUARD_MIN_CONFIDENCE = _float("GUARD_MIN_CONFIDENCE", 0.60)

        # ---- 1688 开放平台（只读买家侧；不下单、不付款）----
        # 留空 = 未接入：页面显示「未配置」，接口直接报 E_SRC_UNAVAILABLE，不编候选
        self.ALI1688_APP_KEY = _env("ALI1688_APP_KEY")
        self.ALI1688_APP_SECRET = _env("ALI1688_APP_SECRET")
        self.ALI1688_ACCESS_TOKEN = _env("ALI1688_ACCESS_TOKEN")
        self.ALI1688_REFRESH_TOKEN = _env("ALI1688_REFRESH_TOKEN")
        self.ALI1688_API_BASE = _env("ALI1688_API_BASE", "https://gw.open.1688.com/openapi")
        self.ALI1688_MODE = _env("ALI1688_MODE", "auto").lower()  # auto/openapi/scrape/offline
        self.ALI1688_TIMEOUT = _float("ALI1688_TIMEOUT", 25.0)
        # 真实选品接口：关键词搜索 + 分销商品详情；不同账号开通的 solution 不同，可在这里换路径
        self.ALI1688_SEARCH_API = _env(
            "ALI1688_SEARCH_API", "com.alibaba.fenxiao/product.keywords.search"
        )
        self.ALI1688_DETAIL_API = _env(
            "ALI1688_DETAIL_API", "com.alibaba.fenxiao/alibaba.fenxiao.productInfo.get"
        )
        # 当前「采购解决方案（买家自用版）」只开放关键词搜索，商详接口未获 ACL。
        # 开通后再在 .env 设 ALI1688_DETAIL_AVAILABLE=1；默认不把未开通接口当可用。
        self.ALI1688_DETAIL_AVAILABLE = _bool("ALI1688_DETAIL_AVAILABLE", False)
        # 买家只读接口映射（JSON：{"orders":"param2/1/com.alibaba.trade/alibaba.trade.getBuyerOrderList/"}）
        # 不同账号开通的 API 不同，页面按这里调用；留空 = 该能力待补，不假装调通
        self.ALI1688_READ_APIS = _env("ALI1688_READ_APIS", "{}")

    @property
    def ali1688_configured(self) -> bool:
        return bool(self.ALI1688_APP_KEY and self.ALI1688_APP_SECRET and self.ALI1688_ACCESS_TOKEN)

    # ---- 派生状态 ----
    @property
    def key_present(self) -> bool:
        return bool(self.ARK_API_KEY)

    @property
    def llm_mode(self) -> str:
        """auto（有 Key 走真实通道，无 Key 走 mock）/ mock / live。"""
        if self.LLM_MODE == "mock":
            return "mock"
        if self.LLM_MODE == "live":
            return "live"
        return "live" if self.key_present else "mock"

    @property
    def is_mock(self) -> bool:
        return self.llm_mode == "mock"

    def ensure_dirs(self) -> None:
        for path in (self.DATA_DIR, self.EXPORT_DIR, self.EVIDENCE_DIR):
            path.mkdir(parents=True, exist_ok=True)

    def model_for(self, capability: str) -> str:
        return {
            "text": self.ARK_MODEL_TEXT,
            "vision": self.ARK_MODEL_VISION,
            "image": self.ARK_MODEL_IMAGE,
            "video": self.ARK_MODEL_VIDEO,
            "audio": self.ARK_MODEL_AUDIO,
        }.get(capability, "")


settings = Settings()


def mask(secret: str) -> str:
    """密钥打码：保留前 3 后 2，其余用 *。"""
    if not secret:
        return "(未配置)"
    if len(secret) <= 8:
        return "*" * len(secret)
    return f"{secret[:3]}{'*' * (len(secret) - 5)}{secret[-2:]}"


def effective_config() -> dict:
    """给启动打印与 UI 用的生效配置（已打码，不含密钥原文）。"""
    return {
        "version": settings.VERSION,
        "host": settings.HOST,
        "port": settings.PORT,
        "default_workspace": settings.DEFAULT_WORKSPACE,
        "db_path": str(settings.DB_PATH),
        "export_dir": str(settings.EXPORT_DIR),
        "llm_mode": settings.llm_mode,
        "llm_key": mask(settings.ARK_API_KEY),
        "llm_base_url": settings.ARK_BASE_URL or "(未配置)",
        "llm_models": {
            "text": settings.ARK_MODEL_TEXT or "(未配置)",
            "vision": settings.ARK_MODEL_VISION or "(未配置)",
            "image": settings.ARK_MODEL_IMAGE or "(未配置)",
            "video": settings.ARK_MODEL_VIDEO or "(未配置)",
            "audio": settings.ARK_MODEL_AUDIO or "(未配置)",
        },
        "worker": settings.WORKER_ENABLED,
        "task_max_attempts": settings.TASK_MAX_ATTEMPTS,
    }


def print_effective_config() -> None:
    cfg = effective_config()
    print("[config] 生效配置（密钥已打码）")
    for key in (
        "version", "host", "port", "default_workspace", "db_path", "export_dir",
        "llm_mode", "llm_key", "llm_base_url", "worker", "task_max_attempts",
    ):
        print(f"[config]   {key:18s} = {cfg[key]}")
    models = cfg["llm_models"]
    print(f"[config]   llm_models         = text:{models['text']} / vision:{models['vision']} / "
          f"image:{models['image']} / video:{models['video']} / audio:{models['audio']}")
    if settings.is_mock:
        print("[config]   ⚠ 未检测到 ARK_API_KEY，模型通道进入 mock 演示模式（返回结构与真实一致，但不是真调用）")
