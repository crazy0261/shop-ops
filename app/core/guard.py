"""合规闸门：所有生成内容在出厂前过这一关。

契约第六节：
    guard.check(kind, payload) -> {"pass": bool, "violations": [{code, message, fix}]}
- 5 个 kind 全部实现
- 每条 violation 必须带 fix（怎么改），前端必须红字阻断，不许静默降级
"""

from __future__ import annotations

import re
from typing import Any, Callable

from config import settings
from core import db

KINDS = (
    "product_attrs", "listing_text", "image_prompt", "video_script", "publish_payload",
    "reference_publish", "reference_reuse",
)

REFERENCE_ORIGINS = {"reference", "instagram", "ig", "reference_item", "reference_collection", "pinterest"}
PUBLISHABLE_RIGHTS = {"licensed", "owned"}

MARKET_LANG = {
    "US": "en", "UK": "en", "GB": "en", "CA": "en", "AU": "en", "NZ": "en", "SG": "en", "PH": "en",
    "DE": "de", "FR": "fr", "IT": "it", "ES": "es", "MX": "es", "BR": "pt", "JP": "ja", "KR": "ko",
    "TH": "th", "VN": "vi", "MY": "ms", "ID": "id", "SA": "ar", "AE": "ar", "CN": "zh",
}

ABSOLUTE_PATTERNS = (
    ("绝对化用语", re.compile(
        r"\b(best(?:[- ]seller)?|number\s?one|no\.?\s?1|#\s?1|top[- ]?rated|world'?s\s+best|"
        r"guaranteed|100\s?%|perfect|ultimate|unbeatable|most\s+popular|cheapest|fastest|"
        r"risk[- ]?free|never\s+fails)\b", re.I)),
    ("绝对化用语", re.compile(
        r"(最好|最佳|最强|最优|第一品牌|全网最低|史上最|绝对|百分百|100%|永久|永不|唯一|独家|"
        r"国家级|世界级|顶级|最便宜|最安全|零风险|包治)")),
)

MEDICAL_PATTERNS = (
    ("医疗功效", re.compile(
        r"\b(cures?|treats?|heals?|therapy|therapeutic|fda[- ]approved|clinically\s+proven|"
        r"antibacterial|steriliz(?:e|es|ing)|medical[- ]grade|pain\s+relief|relieves?\s+pain|"
        r"anti[- ]inflammatory)\b", re.I)),
    ("医疗功效", re.compile(r"(治疗|治愈|疗效|根治|消炎|抗菌|杀菌|医用|药效|缓解疼痛|临床验证|FDA\s?认证|康复功能)")),
)

BRAND_PATTERNS = (
    ("品牌侵权", re.compile(
        r"\b(disney|mickey\s?mouse|marvel|nike|adidas|gucci|louis\s?vuitton|lv\s?monogram|chanel|"
        r"hermes|rolex|iphone|ipad|macbook|apple\s+inc|tesla|taylor\s+swift|hello\s+kitty|"
        r"pokemon|lego)\b", re.I)),
    ("品牌侵权", re.compile(r"(迪士尼|米老鼠|漫威|耐克|阿迪达斯|古驰|路易威登|香奈儿|爱马仕|劳力士|苹果手机|乐高|宝可梦)")),
)

BEFORE_AFTER_RE = re.compile(
    r"(before\s*/\s*after|before\s+and\s+after|before[- ]after|前后对比|使用前后|前后效果|效果对比|对比图|改善前后)", re.I
)
FAKE_SCENE_RE = re.compile(
    r"(买家秀|用户实拍|客户实拍|真实买家|真实客户|真实家庭|真实使用场景|"
    r"in[- ]use\s+(?:customer\s+)?photo|real\s+customer'?s?\s+(?:home|house)|actual\s+customer\s+(?:home|photo)|"
    r"customer[- ]submitted\s+photo|as\s+seen\s+on\s+tv)", re.I
)
PORTRAIT_RE = re.compile(
    r"(celebrity|celebrities|influencer|lookalike|movie\s+star|明星|网红|达人肖像|肖像权|人脸|模特肖像|"
    r"kardashian|taylor\s+swift|长得像)", re.I
)

FAKE_SALES_RE = re.compile(
    r"((?:月销|销量|已售|卖出|售出|好评|五星|回购率|销量突破)\s*[:：]?\s*[\d,，.]+\s*(?:万|千|w|k)?\+?)"
    r"|(\b(?:sold|shipped)\s+[\d,，.]+\+?\s*(?:units?|pcs|pieces)\b)"
    r"|(\b[\d,，.]+\+?\s*(?:five[- ]star|5[- ]star|positive)\s+(?:reviews?|ratings?)\b)"
    r"|(\bbest[- ]selling\b|\b#\s?1\s+best\s+seller\b|\bno\.?\s?1\s+seller\b)"
    r"|(好评如潮|五星好评|百分百好评|100%\s*好评|全网销量第)",
    re.I,
)

PARAM_KEYS = (
    "weight", "weight_g", "dims", "dimension", "dimensions", "size", "length", "width", "height",
    "material", "fabric", "capacity", "volume", "voltage", "power", "watt", "battery", "certification",
    "certificate", "load", "bearing", "thickness", "density", "grade",
    "重量", "尺寸", "长宽高", "材质", "面料", "容量", "电压", "功率", "电池", "承重", "认证", "厚度", "密度",
)


# ---------------------------------------------------------------- 工具函数

def _v(code: str, message: str, fix: str) -> dict:
    return {"code": code, "message": message, "fix": fix}


def _collect_text(value: Any) -> str:
    """把 title/bullets/desc/script/shots 等揉成一段纯文本用于规则匹配。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "\n".join(_collect_text(v) for v in value)
    if isinstance(value, dict):
        parts = []
        for k, v in value.items():
            if k in {"payload", "meta", "usage"}:
                continue
            parts.append(_collect_text(v))
        return "\n".join(parts)
    return str(value)


def _scan(patterns, text: str, code: str, label: str, fix: str) -> dict | None:
    hits = sorted({m.group(0).strip() for _, pattern in patterns for m in pattern.finditer(text)})
    if not hits:
        return None
    shown = "、".join(hits[:5]) + ("…" if len(hits) > 5 else "")
    return _v(code, f"文案命中{label}：{shown}", fix)


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text))


# ---------------------------------------------------------------- product_attrs

def check_product_attrs(payload: Any) -> list[dict]:
    if not isinstance(payload, dict):
        return [_v("E_GUARD_BAD_PAYLOAD", "product_attrs 需要 {attrs:{...}} 结构", "把属性装进 {attrs:{key:value}} 再提交")]

    attrs = payload.get("attrs")
    if attrs is None:
        attrs = payload.get("fields")
    if not isinstance(attrs, dict) or not attrs:
        return [_v("E_ATTR_NO_DATA", "没有任何属性可校验", "先从供应商文件/ERP 导入属性，或在 product_fields 手工录入")]

    product_id = payload.get("product_id")
    provided_sources = payload.get("sources") or {}
    if not isinstance(provided_sources, dict):
        provided_sources = {}

    known: dict[str, dict] = {}
    if product_id:
        rows = db.query(
            "SELECT key, source, confidence FROM product_fields WHERE product_id = ?", (product_id,)
        )
        known = {row["key"]: row for row in rows}

    violations: list[dict] = []
    missing: list[str] = []
    ai_filled: list[str] = []
    weak: list[str] = []

    for key, value in attrs.items():
        if value in (None, "", [], {}):
            continue
        src = provided_sources.get(key)
        if isinstance(src, str):
            src = {"source": src}
        if not src:
            src = known.get(key)
        source = (src or {}).get("source")
        confidence = (src or {}).get("confidence")
        is_param = any(token in str(key).lower() or token in str(key) for token in PARAM_KEYS)

        if not source:
            missing.append(str(key))
            continue
        if str(source).lower() == "ai" and is_param:
            ai_filled.append(str(key))
            continue
        try:
            conf = float(confidence) if confidence is not None else 1.0
        except (TypeError, ValueError):
            conf = 1.0
        if conf < settings.GUARD_MIN_CONFIDENCE and is_param:
            weak.append(f"{key}({conf:.2f})")

    if missing:
        violations.append(_v(
            "E_ATTR_NO_SOURCE",
            f"以下属性在 product_fields 找不到来源：{'、'.join(missing[:8])}",
            "回到商品档案补录这些字段（source=import/manual），或从 Listing 里删掉；AI 不许补参数",
        ))
    if ai_filled:
        violations.append(_v(
            "E_ATTR_AI_FABRICATED",
            f"以下参数是 AI 生成的，属于伪造：{'、'.join(ai_filled[:8])}",
            "删除这些 AI 值；重量/尺寸/材质/容量/认证只能来自供应商资料或人工实测，并在 product_fields 标 source=import/manual",
        ))
    if weak:
        violations.append(_v(
            "E_ATTR_LOW_CONFIDENCE",
            f"以下参数置信度低于 {settings.GUARD_MIN_CONFIDENCE:.2f}：{'、'.join(weak[:8])}",
            "抽样复核实物或供应商文件，确认后把 product_fields.source 改为 manual 并提高 confidence",
        ))
    return violations


# ---------------------------------------------------------------- listing_text

def check_listing_text(payload: Any) -> list[dict]:
    if isinstance(payload, str):
        payload = {"text": payload}
    if not isinstance(payload, dict):
        return [_v("E_GUARD_BAD_PAYLOAD", "listing_text 需要 {title,bullets,desc,lang,market}", "按 Listing 字段提交，不要只贴一个片段")]

    text = _collect_text({k: payload.get(k) for k in ("title", "bullets", "desc", "text", "keywords")})
    if not text.strip():
        return [_v("E_LISTING_EMPTY", "Listing 内容为空，无法过闸门", "先补齐标题/五点/描述再提交")]

    violations: list[dict] = []

    market = str(payload.get("market") or payload.get("region") or "").upper()
    lang = str(payload.get("lang") or "").lower()
    expected = MARKET_LANG.get(market)
    if expected and lang and not lang.startswith(expected):
        violations.append(_v(
            "E_LISTING_LANG",
            f"目标市场 {market} 应为 {expected}，当前标的是 {lang}",
            f"把 lang 改成 {expected} 并重写正文；语言不符会被平台判为低质/错配",
        ))
    if expected and expected != "zh" and _has_cjk(text):
        violations.append(_v(
            "E_LISTING_LANG_SCRIPT",
            f"目标市场 {market} 的正文里出现中文字符",
            f"整篇改为 {expected}，包括五点与描述；中文备注留在内部档案，不进 Listing",
        ))

    compact = _scan(ABSOLUTE_PATTERNS, text, "E_LISTING_ABSOLUTE", "绝对化用语",
                    "删掉'最好/第一/100%/guaranteed'这类说法，改成可验证的具体描述（如'承重 200 lb 实测'）")
    if compact:
        violations.append(compact)
    medical = _scan(MEDICAL_PATTERNS, text, "E_LISTING_MEDICAL", "医疗功效",
                    "删除治疗/抗菌/医用等表述；家居商品不主张医疗功效，改写为使用场景描述")
    if medical:
        violations.append(medical)
    brand = _scan(BRAND_PATTERNS, text, "E_LISTING_BRAND", "品牌侵权词",
                  "删掉品牌名与 IP 形象，改为通用描述（如'手机支架'而非'iPhone 支架'），或提供品牌授权文件后再用")
    if brand:
        violations.append(brand)

    return violations


# ---------------------------------------------------------------- image_prompt

def check_image_prompt(payload: Any) -> list[dict]:
    if isinstance(payload, str):
        payload = {"prompt": payload}
    if not isinstance(payload, dict):
        return [_v("E_GUARD_BAD_PAYLOAD", "image_prompt 需要 {prompt}", "提交 {prompt:'...'}")]

    prompt = _collect_text(payload.get("prompt") or payload.get("text"))
    if not prompt.strip():
        return [_v("E_IMG_EMPTY", "生图提示词为空", "先写清主体、材质、场景、比例再生成")]

    violations: list[dict] = []
    if BEFORE_AFTER_RE.search(prompt):
        violations.append(_v(
            "E_IMG_BEFORE_AFTER",
            "提示词含 before/after 对比表达",
            "改成单一结果图（成品图/细节图/场景图）；效果对比图属于平台禁用的夸大对比素材",
        ))
    if FAKE_SCENE_RE.search(prompt):
        violations.append(_v(
            "E_IMG_FAKE_SCENE",
            "提示词要求伪造真实买家/真实使用场景",
            "改为棚拍或明确标注的合成场景（如'浅灰背景产品图'）；不得声称是客户实拍或真实家庭照片",
        ))
    consent = payload.get("portrait_consent") is True
    if PORTRAIT_RE.search(prompt) and not consent:
        violations.append(_v(
            "E_IMG_PORTRAIT",
            "提示词涉及明星/网红/他人肖像",
            "换成自有模特或无人出镜；必须用真人肖像时，先取得书面授权并在 payload 标 portrait_consent=true",
        ))
    if payload.get("reference_item_id") or payload.get("reference_asset_id"):
        if payload.get("structure_only") is not True:
            violations.append(_v(
                "E_IMG_REFERENCE_NOT_STRUCTURE",
                "参考素材未声明只拆结构",
                "payload 标 structure_only=true；只取构图/光线/配色，商品主体必须换成自有素材",
            ))
        if payload.get("reuse_pixels") is True:
            violations.append(_v(
                "E_IMG_REFERENCE_PIXELS",
                "生成输入直接复用了参考图画面",
                "参考图只做结构拆解，不作为 image 输入；用自有底图重新生成，避免版权与同质化",
            ))
    return violations


# ---------------------------------------------------------------- video_script

def check_video_script(payload: Any) -> list[dict]:
    if isinstance(payload, str):
        payload = {"script": payload}
    if not isinstance(payload, dict):
        return [_v("E_GUARD_BAD_PAYLOAD", "video_script 需要 {script, ai_disclosure}", "提交 {script:'...', ai_disclosure:{mode,text}}")]

    text = _collect_text({k: payload.get(k) for k in ("script", "hook", "lines", "shots", "voiceover", "subtitles", "cta")})
    if not text.strip():
        return [_v("E_VIDEO_EMPTY", "视频脚本为空", "先写钩子/分镜/口播再提交")]

    violations: list[dict] = []
    disclosure = payload.get("ai_disclosure")
    disclosed = bool(disclosure) and (
        disclosure is True
        or (isinstance(disclosure, dict) and (disclosure.get("mode") or disclosure.get("text")))
    )
    if not disclosed:
        violations.append(_v(
            "E_VIDEO_NO_DISCLOSURE",
            "脚本没有 AI 披露方案",
            "在 payload 加 ai_disclosure={mode:'label|watermark|caption', text:'AI 生成'}，并在片头/片尾或字幕里真实呈现",
        ))
    if FAKE_SALES_RE.search(text):
        violations.append(_v(
            "E_VIDEO_FAKE_SALES",
            "脚本出现销量/好评等未经证实的数字",
            "删掉具体销量与评价数字，改成'已售出'以外的可核实表述；真实数据须来自平台后台截图并在脚本标注来源",
        ))
    medical = _scan(MEDICAL_PATTERNS, text, "E_VIDEO_MEDICAL", "医疗功效",
                    "删除治疗/抗菌/医用表述，改为材质与使用方式描述")
    if medical:
        violations.append(medical)
    absolute = _scan(ABSOLUTE_PATTERNS, text, "E_VIDEO_ABSOLUTE", "绝对化用语",
                     "改成可验证的具体承诺，如'承重 200 lb'，不要用'最好/第一/100%'")
    if absolute:
        violations.append(absolute)
    return violations


# ---------------------------------------------------------------- publish_payload

def check_publish_payload(payload: Any) -> list[dict]:
    if not isinstance(payload, dict):
        return [_v("E_GUARD_BAD_PAYLOAD", "publish_payload 需要 {account_id, privacy_level, precheck_passed...}",
                   "按发布单字段提交，不要只给一个 id")]

    violations: list[dict] = []
    account_id = payload.get("account_id")
    if not account_id:
        violations.append(_v("E_PUB_NO_ACCOUNT", "发布单没有绑定账号", "先选定账号（accounts 表）再排期，避免发到错店"))

    precheck = payload.get("precheck") or {}
    precheck_passed = payload.get("precheck_passed") is True or (
        isinstance(precheck, dict) and str(precheck.get("status") or precheck.get("result") or "").lower() in {"pass", "passed", "ok", "ready"}
    )
    privacy = str(payload.get("privacy_level") or payload.get("privacy") or "").upper()
    if not precheck_passed and privacy not in {"SELF_ONLY", "PRIVATE"}:
        violations.append(_v(
            "E_PUB_UNREVIEWED",
            "内容未过合规预检，却要公开发布",
            "未过审内容只能 SELF_ONLY；先在 Listing/内容页跑闸门并修完 violations，再改公开发布",
        ))

    limit = int(payload.get("daily_limit") or settings.GUARD_PUBLISH_DAILY_LIMIT)
    try:
        published_24h = int(payload.get("last_24h_publish_count") or 0)
    except (TypeError, ValueError):
        published_24h = 0
    if published_24h >= limit:
        violations.append(_v(
            "E_PUB_QUOTA",
            f"该账号 24 小时内已发 {published_24h} 条，达到上限 {limit}",
            f"换账号，或把 scheduled_at 推到 24 小时窗口之后；不要靠改本地时间绕过平台配额",
        ))

    try:
        similarity = float(payload.get("variant_similarity") or 0.0)
    except (TypeError, ValueError):
        similarity = 0.0
    if similarity >= settings.GUARD_VARIANT_SIMILARITY:
        violations.append(_v(
            "E_PUB_VARIANT",
            f"与最近已发内容相似度 {similarity:.2f}，超过阈值 {settings.GUARD_VARIANT_SIMILARITY:.2f}",
            "改写前 3 秒钩子、换镜头与封面，确保与已发内容差异度 ≥ 30% 再发；同素材重复投会被判同质化",
        ))
    content_hash = str(payload.get("content_hash") or "")
    recent_hashes = payload.get("recent_content_hashes") or []
    if content_hash and isinstance(recent_hashes, list) and content_hash in [str(h) for h in recent_hashes]:
        violations.append(_v(
            "E_PUB_DUPLICATE",
            "这条内容与该账号最近发布的内容哈希完全相同",
            "换素材或重剪后再发；完全相同的文件重复发布会触发去重降流",
        ))
    return violations


# ---------------------------------------------------------------- reference_publish

def check_reference_publish(payload: Any) -> list[dict]:
    """参考原图不得直接发布：必须重绘/重拍并留下新资产，且版权状态可发布。"""
    if isinstance(payload, str):
        payload = {"origin": payload}
    if not isinstance(payload, dict):
        return [_v("E_GUARD_BAD_PAYLOAD", "reference_publish 需要 {origin, rights_status, transformed, new_asset_id}",
                   "按发布资产字段提交；参考图不能直接当成品")]

    origin = str(payload.get("origin") or payload.get("media_origin") or payload.get("source_type") or "").lower()
    rights = str(payload.get("rights_status") or payload.get("copyright_status") or "unknown").lower()
    is_reference = bool(
        payload.get("is_reference") is True
        or payload.get("reference_item_id")
        or payload.get("reference_collection_id")
        or origin in REFERENCE_ORIGINS
    )
    if not is_reference:
        return []

    violations: list[dict] = []
    transformed = payload.get("transformed") is True or bool(payload.get("new_asset_id"))
    same_asset = payload.get("output_asset_id") is not None and payload.get("source_asset_id") is not None and str(
        payload.get("output_asset_id")) == str(payload.get("source_asset_id"))
    if not transformed or same_asset or payload.get("publish_direct") is True:
        violations.append(_v(
            "E_GUARD_REFERENCE_DIRECT",
            "参考原图被直接当作发布成品",
            "先拆结构（构图/镜头/配色），再用自己的商品重绘或重拍，产出新 asset_id 并写 asset_lineage；原图只留在参考库，不进发布媒体",
        ))
    if rights not in PUBLISHABLE_RIGHTS:
        violations.append(_v(
            "E_GUARD_REFERENCE_RIGHTS",
            f"参考素材版权状态为 {rights or 'unknown'}，不能发布",
            "只有 licensed / owned 才可进入发布；unknown / reference_only 只能做内部构图参考，页面必须显示来源与授权备注",
        ))
    return violations


# ---------------------------------------------------------------- reference_reuse

def check_reference_reuse(payload: Any) -> list[dict]:
    """参考素材只可拆结构、不可复用画面：禁止裁切/换底/局部复用原图画面。"""
    if isinstance(payload, str):
        payload = {"prompt": payload}
    if not isinstance(payload, dict):
        return [_v("E_GUARD_BAD_PAYLOAD", "reference_reuse 需要 {operation, structure_only, reuse_pixels}",
                   "提交拆结构或改图的动作描述")]

    operation = str(payload.get("operation") or payload.get("op") or "").lower()
    reuse = payload.get("reuse_pixels") is True or payload.get("direct_reuse") is True or payload.get("copy_pixels") is True
    structure_only = payload.get("structure_only") is True
    reference = bool(payload.get("reference_item_id") or payload.get("reference_asset_id") or payload.get("reference_url"))
    text = _collect_text({k: payload.get(k) for k in ("prompt", "note", "description")})
    copy_words = re.search(
        r"(同款图|原图复用|直接复用|裁切复用|换底|抠图复用|same\s+(?:photo|image)|reuse\s+(?:the\s+)?(?:photo|image)|crop\s+(?:and\s+)?reuse)",
        text, re.I,
    )

    violations: list[dict] = []
    if reuse or operation in {"copy", "reuse", "paste", "crop_reuse", "pixel_copy"}:
        violations.append(_v(
            "E_GUARD_REFERENCE_PIXELS",
            "参考素材被整图或局部复用画面",
            "只提取结构参数（构图、机位、光线、配色、节奏），商品主体必须换成自己的素材后重新生成；不得裁切、换底、抠图复用原图",
        ))
    if reference and not structure_only:
        violations.append(_v(
            "E_GUARD_REFERENCE_STRUCTURE_ONLY",
            "参考素材未声明“只拆结构”",
            "payload 标 structure_only=true，并记录拆出的结构字段（layout / lighting / palette / shot_list）；画面像素一律不复用",
        ))
    if copy_words and not structure_only:
        violations.append(_v(
            "E_GUARD_REFERENCE_COPY_WORDING",
            "提示词要求复用参考图画面",
            "改写为“参考构图/光线/配色，商品主体用自有素材重绘”；参考原图不得出现在生成输入里",
        ))
    return violations


# ---------------------------------------------------------------- 入口

_CHECKS: dict[str, Callable[[Any], list[dict]]] = {
    "product_attrs": check_product_attrs,
    "listing_text": check_listing_text,
    "image_prompt": check_image_prompt,
    "video_script": check_video_script,
    "publish_payload": check_publish_payload,
    "reference_publish": check_reference_publish,
    "reference_reuse": check_reference_reuse,
}


def check(kind: str, payload: Any) -> dict:
    """唯一闸门入口。永不抛异常：结构错误也变成一条 violation。"""
    handler = _CHECKS.get(kind)
    if handler is None:
        return {
            "pass": False,
            "violations": [_v(
                "E_GUARD_UNKNOWN_KIND",
                f"未知的闸门类型：{kind}",
                f"只能是 {'/'.join(KINDS)} 之一；新类型要回主脑改契约",
            )],
        }
    try:
        violations = handler(payload)
    except Exception as exc:  # 闸门自身出错时也要拦住，绝不放过
        return {
            "pass": False,
            "violations": [_v(
                "E_GUARD_BAD_PAYLOAD",
                f"闸门 {kind} 无法解析这份数据：{exc}",
                "按该 kind 要求的结构提交；拿不准就先用最小样例（见 docs/W2_模型网关与合规闸门.md）",
            )],
        }
    return {"pass": not violations, "violations": violations}


def describe() -> list[dict]:
    """给 UI/文档看的闸门清单。"""
    return [
        {"kind": "product_attrs", "must": "每个属性必须能在 product_fields 找到来源；禁止 AI 补参数"},
        {"kind": "listing_text", "must": "目标市场语言；无绝对化用语；无医疗功效；无品牌侵权词"},
        {"kind": "image_prompt", "must": "禁止 before/after、禁止伪造使用场景、禁止他人肖像"},
        {"kind": "video_script", "must": "必须含 AI 披露方案；不得虚构销量/评价"},
        {"kind": "publish_payload", "must": "未过审只能 SELF_ONLY；同账号 24h 配额；变异度检查"},
        {"kind": "reference_publish", "must": "参考原图不得直接发布；必须有新 asset 且版权可发布"},
        {"kind": "reference_reuse", "must": "参考素材只可拆结构，不可复用画面；禁止裁切/换底/抠图复用"},
    ]
