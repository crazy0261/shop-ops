"""兼容入口。

派活包 2A 写的是 core/config.py，契约第一节的文件树写的是 app/config.py。
真实实现只有一份（app/config.py），这里只做转发，避免出现两套配置。
"""

from config import (  # noqa: F401
    APP_DIR,
    ROOT,
    VERSION,
    WEB_DIR,
    Settings,
    effective_config,
    mask,
    print_effective_config,
    settings,
)

__all__ = [
    "APP_DIR", "ROOT", "VERSION", "WEB_DIR", "Settings",
    "settings", "mask", "effective_config", "print_effective_config",
]
