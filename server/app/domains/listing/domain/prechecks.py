"""B2B 22 项预检：第 4 项提醒，第 15 项随属性闸门动态扩展。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from app.domains.listing.domain import rules


@dataclass
class Check:
    number: int
    name: str
    hard: bool
    passed: bool
    note: str = ""
    fix: str = ""


@dataclass
class PrecheckResult:
    items: list[Check] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.items)

    @property
    def hard_fail(self) -> int:
        return sum(1 for item in self.items if item.hard and not item.passed)

    @property
    def reminders(self) -> int:
        return sum(1 for item in self.items if not item.hard and not item.passed)

    @property
    def ready_allowed(self) -> bool:
        return self.hard_fail == 0

    def as_dict(self) -> dict:
        return {
            "items": [asdict(item) for item in self.items],
            "total": self.total,
            "hard_fail": self.hard_fail,
            "reminders": self.reminders,
            "ready_allowed": self.ready_allowed,
        }


def _text(value) -> str:
    return "" if value is None else str(value)


def run_prechecks(ctx: Mapping) -> PrecheckResult:
    result = PrecheckResult()
    items = result.items

    title = _text(ctx.get("title"))
    language = ctx.get("language")
    description = _text(ctx.get("description"))
    bullets: Sequence = ctx.get("bullets") or []
    keywords = _text(ctx.get("keywords"))
    images: Sequence = ctx.get("images") or []
    attributes: Mapping = ctx.get("attributes") or {}
    required: Sequence = ctx.get("category_required") or []
    skus: Sequence = ctx.get("skus") or []
    compliance: Mapping = ctx.get("compliance") or {}
    platform_errors: Sequence = ctx.get("platform_errors") or []
    package = ctx.get("package") or {}
    scheduled_at = ctx.get("scheduled_at")

    items.append(Check(1, "标题非空且 25–255 字符", True, 25 <= len(title.strip()) <= 255,
                       note=f"当前 {len(title.strip())} 字符", fix="太短补信息，太长会被平台截断"))
    texts = [title, description] + [_text(b) for b in bullets]
    chinese = language == "en" and any(rules.CHINESE_PATTERN.search(t) for t in texts)
    items.append(Check(2, "英文 Listing 无中文字符", True, not chinese,
                       note="检测到中文字符" if chinese else "", fix="面向 US 市场用中文会被拒"))
    items.append(Check(3, "类目为类目树叶子", True, bool(_text(ctx.get("category_leaf")).strip()),
                       fix="手填类目会造成错类目"))
    verified = bool(ctx.get("category_verified"))
    items.append(Check(4, "平台类目编号已核对", False, verified,
                       note="演示编号是占位" if not verified else "",
                       fix="核对前只能走沙箱"))
    items.append(Check(5, "品牌必填", True, bool(_text(ctx.get("brand")).strip()), fix="无品牌填 No Brand"))
    items.append(Check(6, "关键词 ≤250 字符", True, len(keywords) <= 250,
                       note=f"当前 {len(keywords)} 字符", fix="整段描述塞关键词会被判违规"))

    main = images[0] if images else None
    has_image = len(images) >= 1
    items.append(Check(7, "图片 ≥1 张", True, has_image, fix="素材编号找不到会导致提交后缺图"))
    if not has_image:
        items.append(Check(8, "主图宽高均 ≥600", True, False, note="缺主图", fix="低于最低清晰度会被拒"))
    else:
        width = int(main.get("width") or 0)
        height = int(main.get("height") or 0)
        size_ok = width >= 600 and height >= 600
        square = width == height
        items.append(Check(8, "主图宽高均 ≥600", True, size_ok,
                           note="" if square else "非正方形只提醒",
                           fix="低于最低清晰度会被拒；非正方形只提醒"))
    items.append(Check(9, "图片 ≤9 张", True, len(images) <= 9,
                       note=f"当前 {len(images)} 张", fix="平台图片数量上限"))
    items.append(Check(10, "描述非空", True, bool(description.strip()), fix="空描述无法上架"))
    items.append(Check(11, "描述 200–4000 字符", True, 200 <= len(description) <= 4000,
                       note=f"当前 {len(description)} 字符", fix="太短信息不足，太长超上限"))
    items.append(Check(12, "五点 3–5 条", True, 3 <= len(bullets) <= 5,
                       note=f"当前 {len(bullets)} 条", fix="平台规定数量区间"))
    long_bullet = any(len(_text(b)) > 220 for b in bullets)
    items.append(Check(13, "每条卖点 ≤220 字符", True, not long_bullet, fix="平台单条上限"))
    missing_required = [key for key in required if not _value_present(attributes, key)]
    items.append(Check(14, "类目必填属性齐全", True, not missing_required,
                       note="缺失：" + "、".join(missing_required) if missing_required else "",
                       fix="缺了平台不收"))

    violations = rules.attribute_gate(attributes)
    if violations:
        for reason in violations:
            items.append(Check(15, "属性值有来源且非模型编造", True, False, note=reason,
                               fix="敏感参数必须有出处"))
    else:
        items.append(Check(15, "属性值有来源且非模型编造", True, True))

    items.append(Check(16, "价格 >0 美元", True, int(ctx.get("price_cents") or 0) > 0, fix="0 价无法上架"))
    items.append(Check(17, "库存 >0", True, int(ctx.get("stock") or 0) > 0, fix="0 库存提交即售罄"))

    sku_values = [_text(item.get("sku")) for item in skus]
    skus_ok = (
        len(sku_values) > 0
        and all(sku_values)
        and len(set(sku_values)) == len(sku_values)
        and all(_text(item.get("variant")).strip() for item in skus)
    )
    items.append(Check(18, "SKU 非空且唯一、变体有效", True, skus_ok, fix="重复 SKU 会让平台识别混乱"))

    dims = package.get("dimensions") or {}
    package_ok = (
        float(package.get("weight_g") or 0) > 0
        and all(float(dims.get(key) or 0) > 0 for key in ("length", "width", "height"))
    )
    items.append(Check(19, "包装重量 >0、三边尺寸齐全", True, package_ok, fix="用单品裸重会算错运费"))

    flags = all(bool(compliance.get(key)) for key in ("dangerous", "battery", "carcinogen", "declaration"))
    items.append(Check(20, "合规四项均已勾选", True, flags, fix="危险品/电池/致癌物声明是平台红线"))

    blocking = [err for err in platform_errors if "image_url" not in _text(err).lower()]
    items.append(Check(21, "平台侧检查除缺图片地址外无错", True, len(blocking) == 0,
                       note="；".join(_text(err) for err in blocking), fix="按平台原文处理"))

    schedule_ok = True
    if scheduled_at is not None:
        if isinstance(scheduled_at, datetime):
            schedule_ok = scheduled_at.tzinfo is not None and scheduled_at > datetime.now(timezone.utc)
        else:
            schedule_ok = False
    items.append(Check(22, "定时时间合法", True, schedule_ok, fix="带时区且晚于当前时间；不确定就清空"))

    return result


def _value_present(attributes: Mapping, key: str) -> bool:
    attr = attributes.get(key)
    if attr is None:
        return False
    value = attr.get("value") if isinstance(attr, Mapping) else attr
    return value is not None and str(value).strip() != ""
