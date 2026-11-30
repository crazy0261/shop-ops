"""视频工作台（G3 / W8）模块入口：暴露蓝图与自有表初始化。"""

from . import api, schema

bp = api.bp

__all__ = ["bp", "api", "schema"]
