"""候选与档案的状态字典：库内英文码，界面中文标签。"""

from __future__ import annotations

CANDIDATE_DECISIONS = ("to_compare", "focus", "backup", "not_adopted", "converted")
CANDIDATE_LABELS = {
    "to_compare": "待比较",
    "focus": "重点看",
    "backup": "备选",
    "not_adopted": "不采用",
    "converted": "已建档",
}

PRODUCT_STATUSES = ("draft", "completed", "ready", "locked", "listed", "archived", "rejected")
PRODUCT_LABELS = {
    "draft": "草稿",
    "completed": "已补全",
    "ready": "可上架",
    "locked": "已锁定",
    "listed": "已上架",
    "archived": "已归档",
    "rejected": "已驳回",
}

SOURCE_TYPES = ("ali1688", "import", "manual", "erp", "snapshot")

# 档案页七页签 → 查询条件（页签不是状态）。
PRODUCT_TABS = {
    "draft": ("draft",),
    "reviewing": ("completed", "ready"),
    "attention": None,  # 就绪度为警告/差，需计算后过滤
    "listed": ("listed",),
    "archived": ("archived",),
    "rejected": ("rejected",),
    "all": None,
}
