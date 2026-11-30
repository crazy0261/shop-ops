"""模型网关：唯一入口 run(task_type, payload)。

铁律（契约第五节）：
- 模块不许直接 import SDK、不许自己写 URL，全部走这里；
- 只认 task_type 枚举，内部映射到通道，不认厂商；
- 配置只读 ARK_API_KEY / ARK_BASE_URL / ARK_MODEL_*；
- 每次调用写 llm_calls；额度失败抛 E_LLM_QUOTA，限流抛 E_LLM_RATE；
- 无 Key 进 mock 模式：结构一致、model="mock"，绝不假装调通。
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any

import requests

from config import settings
from core import db, events
from core.errors import (
    AppError,
    BadRequest,
    DBError,
    LLMAuthError,
    LLMConfigError,
    LLMError,
    LLMQuotaError,
    LLMRateError,
    LLMRequestError,
    LLMTimeoutError,
)

LEGACY_TASK_TYPES: tuple[str, ...] = (
    "text.extract", "text.copy", "text.translate", "text.audit",
    "vision.describe", "vision.ocr", "vision.compare",
    "image.gen", "image.edit", "image.upscale",
    "video.gen", "video.analyze", "video.storyboard",
    "audio.tts", "audio.asr",
)

# v2 全集：保留旧 15 种（既有页面/模块仍可用），补齐总纲 2.6 与业务动作。
V2_TASK_TYPES: tuple[str, ...] = (
    "text.classify", "text.review",
    "vision.tag", "vision.qa",
    "publish.copy", "finance.explain",
    "selection.score", "listing.title", "listing.bullets",
    "video.script", "image.prompt", "video.prompt",
    "content.qa", "insight.diagnose", "insight.daily_report",
    "category.match", "compliance.check",
)

TASK_TYPES: tuple[str, ...] = LEGACY_TASK_TYPES + V2_TASK_TYPES

# 分组只用于页面展示，不影响 run() 的单一入口。
TASK_GROUPS: dict[str, tuple[str, ...]] = {
    "文本": ("text.extract", "text.copy", "text.translate", "text.audit", "text.classify", "text.review", "category.match"),
    "视觉": ("vision.describe", "vision.ocr", "vision.compare", "vision.tag", "vision.qa"),
    "图片": ("image.gen", "image.edit", "image.upscale", "image.prompt"),
    "视频": ("video.gen", "video.analyze", "video.storyboard", "video.script", "video.prompt", "content.qa"),
    "音频": ("audio.tts", "audio.asr"),
    "经营": ("publish.copy", "finance.explain", "selection.score", "listing.title", "listing.bullets", "insight.diagnose", "insight.daily_report", "compliance.check"),
}

CAPABILITY: dict[str, str] = {
    "text.extract": "text", "text.copy": "text", "text.translate": "text", "text.audit": "text",
    "text.classify": "text", "text.review": "text", "category.match": "text",
    "vision.describe": "vision", "vision.ocr": "vision", "vision.compare": "vision",
    "vision.tag": "vision", "vision.qa": "vision",
    "image.gen": "image", "image.edit": "image", "image.upscale": "image", "image.prompt": "text",
    "video.gen": "video", "video.analyze": "video", "video.storyboard": "video",
    "video.script": "text", "video.prompt": "text", "content.qa": "text",
    "audio.tts": "audio", "audio.asr": "audio",
    "publish.copy": "text", "finance.explain": "text", "selection.score": "text",
    "listing.title": "text", "listing.bullets": "text", "insight.diagnose": "text",
    "insight.daily_report": "text", "compliance.check": "text",
}

# task_type -> 通道内路径（兼容端点）；视觉/文本走 chat，图片/视频/音频走各自端点。
ROUTES: dict[str, str] = {
    "text.extract": "/chat/completions",
    "text.copy": "/chat/completions",
    "text.translate": "/chat/completions",
    "text.audit": "/chat/completions",
    "text.classify": "/chat/completions",
    "text.review": "/chat/completions",
    "category.match": "/chat/completions",
    "vision.describe": "/chat/completions",
    "vision.ocr": "/chat/completions",
    "vision.compare": "/chat/completions",
    "vision.tag": "/chat/completions",
    "vision.qa": "/chat/completions",
    "image.gen": "/images/generations",
    "image.edit": "/images/generations",
    "image.upscale": "/images/generations",
    "image.prompt": "/chat/completions",
    "video.gen": "/contents/generations/tasks",
    "video.analyze": "/chat/completions",
    "video.storyboard": "/chat/completions",
    "video.script": "/chat/completions",
    "video.prompt": "/chat/completions",
    "content.qa": "/chat/completions",
    "audio.tts": "/audio/speech",
    "audio.asr": "/audio/transcriptions",
    "publish.copy": "/chat/completions",
    "finance.explain": "/chat/completions",
    "selection.score": "/chat/completions",
    "listing.title": "/chat/completions",
    "listing.bullets": "/chat/completions",
    "insight.diagnose": "/chat/completions",
    "insight.daily_report": "/chat/completions",
    "compliance.check": "/chat/completions",
}

SYSTEM_PROMPTS: dict[str, str] = {
    "text.extract": "你是电商商品档案抽取器。只输出 JSON，字段缺失就留空，不要猜测参数。",
    "text.copy": "你是跨境电商文案。按目标市场语言写可核实的卖点，禁止绝对化、医疗功效与品牌侵权。",
    "text.translate": "你是翻译。保持术语与单位，不添加原文没有的承诺。",
    "text.audit": "你是合规审核员。按绝对化用语、医疗功效、品牌侵权、语言错配四类给出问题清单。",
    "text.classify": "你是类目与标签分类器。只从给定类目树里选，不确定就返回 null 与理由。",
    "text.review": "你是独立复核员。只挑可核实的问题，不复述原文，不给没有依据的结论。",
    "category.match": "你是 TikTok 类目匹配器。输出叶子类目 id、路径与置信度；不确定时给候选，不硬猜。",
    "vision.describe": "你是商品图片描述器。只描述可见内容，不臆测材质与尺寸。",
    "vision.ocr": "你是 OCR。逐行输出图中文字，保留原始换行。",
    "vision.compare": "你是图片一致性校验器。指出差异点，不要下主观结论。",
    "vision.tag": "你是图片打标器。输出可见物体、场景、风格、颜色标签，不推断不可见属性。",
    "vision.qa": "你是图片质检员。按构图、比例、材质、文字、多余物、水印六项给建议，最终是否通过由人确认。",
    "video.analyze": "你是短视频拆解器。输出钩子、镜头、节奏、卖点结构。",
    "video.storyboard": "你是分镜师。输出可直接拍摄的分镜表，含时长、画面、口播。",
    "video.script": "你是短视频口播编剧。写可核实的事实，字幕与口播不得同文，必须给 AI 披露方案。",
    "image.prompt": "你是商品图提示词工程师。只写主体、材质、场景、光线、比例；禁止品牌词、他人肖像、水印与结构篡改。",
    "video.prompt": "你是视频提示词工程师。写清镜头、运动、时长、比例与商品结构，不写无法验证的功效。",
    "content.qa": "你是内容质检员。按事实、结构、语言、AI 披露、平台规则逐项检查，输出 must-fix 清单。",
    "publish.copy": "你是发布文案编辑。按账号语气写英文文案与话题，不虚构销量、评价与功效。",
    "finance.explain": "你是财务解释器。只解释给定数字与公式，不预测收益，不编造汇率。",
    "selection.score": "你是选品评分器。按给定成本、费率与权重复算三维评分与决策；缺数据就标不可计算。",
    "listing.title": "你是 Listing 标题编辑。按目标市场语言写可核实标题，控制在平台长度内，禁止绝对化与品牌词。",
    "listing.bullets": "你是卖点编辑。每条卖点必须能对应商品档案字段，禁止编造参数与功效。",
    "insight.diagnose": "你是经营诊断器。按给定指标找原因与下一步动作，数据不足就明说。",
    "insight.daily_report": "你是经营日报编辑。只汇总给定数据，缺项标缺失，不补造数字。",
    "compliance.check": "你是合规检查器。逐条给出 code/message/fix，不能只给一个总分。",
}

NEED_HUMAN_THRESHOLD = 3

_streak_lock = threading.Lock()
_fail_streak: dict[str, int] = {}
_need_human: dict[str, bool] = {}


# ---------------------------------------------------------------- 对外元信息

def _group_of(task_type: str) -> str:
    for group, members in TASK_GROUPS.items():
        if task_type in members:
            return group
    return "其他"


def task_types_meta() -> list[dict]:
    mock = settings.is_mock
    return [
        {
            "task_type": t,
            "group": _group_of(t),
            "capability": CAPABILITY[t],
            "model": "mock" if mock else (settings.model_for(CAPABILITY[t]) or "(未配置)"),
            "mock": mock,
            "route": ROUTES[t],
        }
        for t in TASK_TYPES
    ]


def health() -> dict:
    """给 /health 与 UI 角标用：只说通道状态，不泄露 Key。"""
    with _streak_lock:
        failures = dict(_fail_streak)
        need_human = [k for k, v in _need_human.items() if v]
    return {
        "ok": settings.llm_mode != "live" or settings.key_present,
        "mode": settings.llm_mode,
        "mock": settings.is_mock,
        "key_present": settings.key_present,
        "base_url": settings.ARK_BASE_URL or "",
        "models_configured": {
            cap: bool(settings.model_for(cap)) for cap in ("text", "vision", "image", "video", "audio")
        },
        "fail_streak": failures,
        "need_human": need_human,
        "task_types": len(TASK_TYPES),
    }


def failure_state() -> dict:
    with _streak_lock:
        return {"fail_streak": dict(_fail_streak), "need_human": [k for k, v in _need_human.items() if v]}


def reset_failure_state(task_type: str | None = None) -> None:
    with _streak_lock:
        if task_type:
            _fail_streak.pop(task_type, None)
            _need_human.pop(task_type, None)
        else:
            _fail_streak.clear()
            _need_human.clear()


# ---------------------------------------------------------------- 唯一入口

def run(task_type: str, payload: dict | str | None = None, workspace_id: str | None = None, actor: str = "system") -> dict:
    """按 task_type 调模型。成功返回 {ok,data,usage,model,mock,latency_ms}；失败抛 E_LLM_*。"""
    if task_type not in TASK_TYPES:
        raise BadRequest(
            f"未知的 task_type：{task_type}",
            "只能用已注册的 task_type（含 text.extract / text.copy 等）；看 /api/v1/m0/llm_task_types 的完整清单",
            code="E_LLM_TASK_TYPE",
        )

    data_payload = _normalize_payload(payload)
    started = time.perf_counter()

    if settings.is_mock:
        result = _mock_result(task_type, data_payload)
        latency_ms = int((time.perf_counter() - started) * 1000)
        result["latency_ms"] = latency_ms
        _safe_log(task_type, "mock", 0, 0, latency_ms, True, workspace_id,
                  channel="mock", mock=True, request=data_payload, response=result)
        events.emit(
            "llm.run", "llm", task_type,
            {"task_type": task_type, "model": "mock", "mock": True, "latency_ms": latency_ms, "ok": True},
            actor=actor, workspace_id=workspace_id,
        )
        return result

    capability = CAPABILITY[task_type]
    model = settings.model_for(capability)
    if not model:
        raise LLMConfigError(
            f"模型通道没配置 {capability} 能力对应的模型",
            f"在 .env 里填 ARK_MODEL_{capability.upper()}（推理接入点 ID 或模型 ID），重启服务",
        )
    if not settings.ARK_BASE_URL:
        raise LLMConfigError(
            "模型通道缺少 ARK_BASE_URL",
            "在 .env 里填兼容端点根地址（形如 https://<host>/api/v3）后重启服务；mock 模式不需要它",
        )

    try:
        data, usage, model_used = _dispatch(task_type, data_payload, model)
    except AppError as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        _safe_log(task_type, model, 0, 0, latency_ms, False, workspace_id,
                  channel=model, error=exc.code, request=data_payload)
        _safe_event("llm.failed", task_type, {"task_type": task_type, "model": model, "code": exc.code,
                                              "latency_ms": latency_ms, "ok": False}, actor, workspace_id)
        _bump_failure(task_type, exc, workspace_id, actor)
        raise

    latency_ms = int((time.perf_counter() - started) * 1000)
    _safe_log(task_type, model_used, usage.get("input_tokens", 0), usage.get("output_tokens", 0),
              latency_ms, True, workspace_id, channel=model_used, request=data_payload, response=data,
              params={k: data_payload.get(k) for k in ("temperature", "top_p", "max_tokens", "size", "ratio", "duration") if data_payload.get(k) is not None})
    _clear_failure(task_type, workspace_id, actor)
    _safe_event("llm.run", task_type, {"task_type": task_type, "model": model_used, "mock": False,
                                       "latency_ms": latency_ms, "tokens": usage, "ok": True}, actor, workspace_id)
    return {
        "ok": True,
        "data": data,
        "usage": usage,
        "model": model_used,
        "mock": False,
        "latency_ms": latency_ms,
    }


def _normalize_payload(payload: dict | str | None) -> dict:
    if payload is None:
        return {}
    if isinstance(payload, str):
        return {"text": payload}
    if isinstance(payload, dict):
        return payload
    raise BadRequest(
        f"payload 必须是对象，收到 {type(payload).__name__}",
        "按 task_type 传 {text|prompt|messages|images...}；纯文本可直接传字符串",
        code="E_LLM_PAYLOAD",
    )


# ---------------------------------------------------------------- mock

def _mock_result(task_type: str, payload: dict) -> dict:
    data: dict[str, Any] = {
        "_mock": True,
        "note": "演示模式：未调用真实模型，结构与真实返回一致，仅用于联调",
    }
    prompt = str(payload.get("prompt") or payload.get("text") or payload.get("input") or "")

    if task_type == "text.extract":
        keys = payload.get("keys") or []
        data.update({"fields": {str(k): None for k in keys} if isinstance(keys, list) else {}, "text": ""})
    elif task_type == "text.copy":
        data.update({"text": f"【演示占位】{prompt[:40]}", "variants": [], "lang": payload.get("target_lang") or payload.get("lang") or "en"})
    elif task_type == "text.translate":
        data.update({"text": prompt, "source_lang": payload.get("source_lang"), "target_lang": payload.get("target_lang") or "en"})
    elif task_type == "text.audit":
        data.update({"pass": True, "issues": [], "checked": ["absolute", "medical", "brand", "language"]})
    elif task_type == "vision.describe":
        data.update({"description": "【演示占位】图片描述", "tags": [], "objects": []})
    elif task_type == "vision.ocr":
        data.update({"text": "", "blocks": [], "lines": 0})
    elif task_type == "vision.compare":
        data.update({"same": None, "differences": [], "note": "演示模式不做真实比对"})
    elif task_type == "image.gen":
        data.update({"images": [{"url": "mock://image/gen-1.png", "mock": True}], "count": 1})
    elif task_type == "image.edit":
        data.update({"images": [{"url": "mock://image/edit-1.png", "mock": True}], "count": 1})
    elif task_type == "image.upscale":
        data.update({"images": [{"url": "mock://image/upscale-1.png", "mock": True}], "count": 1})
    elif task_type == "video.gen":
        data.update({"task_id": "mock-video-0001", "status": "mock"})
    elif task_type == "video.analyze":
        data.update({"summary": "", "hook": "", "shots": [], "duration_s": 0})
    elif task_type == "video.storyboard":
        data.update({"shots": [{"no": 1, "duration_s": 3, "visual": "【演示占位】", "voiceover": ""}]})
    elif task_type == "audio.tts":
        data.update({"audio_url": "mock://audio/tts-0001.wav", "voice": payload.get("voice") or "default"})
    elif task_type == "audio.asr":
        data.update({"text": "", "segments": [], "duration_s": 0})
    elif task_type == "text.classify":
        data.update({"label": None, "category_id": None, "confidence": None, "alternatives": []})
    elif task_type == "text.review":
        data.update({"pass": None, "issues": [], "reviewed_by": "mock-review"})
    elif task_type == "category.match":
        data.update({"category_id": None, "path": None, "confidence": None, "candidates": []})
    elif task_type == "vision.tag":
        data.update({"tags": [], "objects": [], "scene": None, "style": None})
    elif task_type == "vision.qa":
        data.update({"pass": None, "issues": [], "six_checks": {k: None for k in ("构图", "比例", "材质纹理", "文字正确", "无多余物", "无水印无侵权")}})
    elif task_type == "listing.title":
        data.update({"titles": [], "lang": payload.get("target_lang") or "en", "length_note": "mock"})
    elif task_type == "listing.bullets":
        data.update({"bullets": [], "source_fields": [], "lang": payload.get("target_lang") or "en"})
    elif task_type == "selection.score":
        data.update({"scores": {"margin": None, "competition": None, "content": None}, "total": None, "decision": "watch",
                     "computable": False, "reason": "演示模式不编造供应商评分与市场数据"})
    elif task_type == "video.script":
        data.update({"script": "", "shots": [], "subtitles": [], "ai_disclosure": {"mode": "label", "text": "AI 生成"}})
    elif task_type == "image.prompt":
        data.update({"prompt": "", "negative_prompt": "brand logo, watermark, celebrity face, before/after", "ratio": payload.get("ratio") or "1:1"})
    elif task_type == "video.prompt":
        data.update({"prompt": "", "ratio": payload.get("ratio") or "9:16", "duration_s": payload.get("duration") or 15})
    elif task_type == "content.qa":
        data.update({"pass": None, "issues": [], "must_fix": [], "reviewed_by": "mock-qa"})
    elif task_type == "publish.copy":
        data.update({"caption": "", "hashtags": [], "lang": payload.get("target_lang") or "en", "ai_label": "AI 生成"})
    elif task_type == "finance.explain":
        data.update({"summary": "演示模式：只解释输入数字，不预测收益", "lines": [], "missing": []})
    elif task_type == "insight.diagnose":
        data.update({"summary": "", "causes": [], "actions": [], "data_gaps": []})
    elif task_type == "insight.daily_report":
        data.update({"title": "经营日报（演示）", "sections": [], "data_gaps": []})
    elif task_type == "compliance.check":
        data.update({"pass": None, "violations": [], "checked": ["product_attrs", "listing_text", "image_prompt", "video_script", "publish_payload", "reference_publish", "reference_reuse"]})

    return {
        "ok": True,
        "data": data,
        "usage": {"input_tokens": 0, "output_tokens": 0, "mock": True},
        "model": "mock",
        "mock": True,
    }


# ---------------------------------------------------------------- 真实通道

def _dispatch(task_type: str, payload: dict, model: str) -> tuple[dict, dict, str]:
    route = ROUTES[task_type]
    if route == "/chat/completions":
        return _chat(task_type, payload, model)
    if route == "/images/generations":
        return _image(task_type, payload, model)
    if route == "/contents/generations/tasks":
        return _video_gen(payload, model)
    if route == "/audio/speech":
        return _audio_tts(payload, model)
    if route == "/audio/transcriptions":
        return _audio_asr(payload, model)
    raise LLMError(f"路由未实现：{task_type}", "这是程序 bug，把 task_type 发给维护的人")


def _chat(task_type: str, payload: dict, model: str) -> tuple[dict, dict, str]:
    messages = _build_messages(task_type, payload)
    body: dict[str, Any] = {"model": model, "messages": messages}
    for key in ("temperature", "top_p", "max_tokens", "stop"):
        if key in payload and payload[key] is not None:
            body[key] = payload[key]

    resp = _post_json("/chat/completions", body)
    usage = _parse_usage(resp)
    choices = resp.get("choices") or []
    content = ""
    if choices:
        msg = choices[0].get("message") or {}
        content = msg.get("content")
        if isinstance(content, list):
            content = "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    data = {
        "text": content or "",
        "finish_reason": (choices[0].get("finish_reason") if choices else None),
        "_raw_usage": resp.get("usage") or {},
    }
    return data, usage, str(resp.get("model") or model)


def _build_messages(task_type: str, payload: dict) -> list[dict]:
    system = payload.get("system") or SYSTEM_PROMPTS.get(task_type)
    if payload.get("messages"):
        messages = list(payload["messages"])
        if system and not any(m.get("role") == "system" for m in messages):
            messages.insert(0, {"role": "system", "content": system})
        return messages

    text = str(payload.get("prompt") or payload.get("text") or payload.get("input") or "")
    parts: list[dict] = []
    images = payload.get("images") or payload.get("image_urls") or []
    if isinstance(images, str):
        images = [images]
    for url in images:
        parts.append({"type": "image_url", "image_url": {"url": url}})
    videos = payload.get("videos") or []
    if isinstance(videos, str):
        videos = [videos]
    for url in videos:
        parts.append({"type": "video_url", "video_url": {"url": url}})

    images_meta = payload.get("image_meta")
    if images_meta:
        text = f"{text}\n[参考图元信息] {json.dumps(images_meta, ensure_ascii=False)}"

    content: Any = parts + [{"type": "text", "text": text}] if parts else text
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": content})
    return messages


def _image(task_type: str, payload: dict, model: str) -> tuple[dict, dict, str]:
    prompt = str(payload.get("prompt") or payload.get("text") or "")
    if not prompt:
        raise LLMRequestError("生图请求缺少 prompt", "在 payload 里给 {prompt:'...'}")
    body: dict[str, Any] = {"model": model, "prompt": prompt, "response_format": "url"}
    for key in ("size", "n", "seed", "guidance_scale", "watermark"):
        if payload.get(key) is not None:
            body[key] = payload[key]
    source_image = payload.get("image") or payload.get("image_url")
    if source_image:
        body["image"] = source_image
    if payload.get("images"):
        body["image"] = payload["images"] if len(payload["images"]) > 1 else payload["images"][0]

    resp = _post_json("/images/generations", body)
    usage = _parse_usage(resp)
    items = resp.get("data") or []
    images: list[dict] = []
    for i, item in enumerate(items):
        if item.get("url"):
            images.append({"url": item["url"], "revised_prompt": item.get("revised_prompt")})
        elif item.get("b64_json"):
            path = _save_b64(item["b64_json"], f"{task_type}-{int(time.time())}-{i}")
            images.append({"path": str(path), "revised_prompt": item.get("revised_prompt")})
    return {"images": images, "count": len(images)}, usage, str(resp.get("model") or model)


def _video_gen(payload: dict, model: str) -> tuple[dict, dict, str]:
    prompt = str(payload.get("prompt") or payload.get("text") or "")
    if not prompt:
        raise LLMRequestError("视频生成缺少 prompt", "在 payload 里给 {prompt:'...'}，可附 images")
    content = [{"type": "text", "text": prompt}]
    images = payload.get("images") or []
    if isinstance(images, str):
        images = [images]
    for url in images[:4]:
        content.append({"type": "image_url", "image_url": {"url": url}})
    body: dict[str, Any] = {"model": model, "content": content}
    for key in ("ratio", "duration", "resolution", "seed", "watermark"):
        if payload.get(key) is not None:
            body[key] = payload[key]

    resp = _post_json("/contents/generations/tasks", body)
    usage = _parse_usage(resp)
    return {
        "task_id": resp.get("id") or resp.get("task_id"),
        "status": resp.get("status") or "queued",
        "raw": {k: resp.get(k) for k in ("ratio", "duration", "resolution") if resp.get(k) is not None},
    }, usage, str(resp.get("model") or model)


def _audio_tts(payload: dict, model: str) -> tuple[dict, dict, str]:
    text = str(payload.get("text") or payload.get("input") or "")
    if not text:
        raise LLMRequestError("语音合成缺少文本", "在 payload 里给 {text:'...'}")
    body: dict[str, Any] = {"model": model, "input": text}
    for key in ("voice", "response_format", "speed"):
        if payload.get(key) is not None:
            body[key] = payload[key]

    raw, content_type = _post("/audio/speech", body, want_bytes=True)
    ext = ".wav" if "wav" in (content_type or "") else ".mp3"
    target_dir = settings.DATA_DIR / "llm_audio"
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"tts-{int(time.time())}{ext}"
    path.write_bytes(raw)
    return {"audio_path": str(path), "bytes": len(raw), "content_type": content_type}, _empty_usage(), model


def _audio_asr(payload: dict, model: str) -> tuple[dict, dict, str]:
    audio_path = payload.get("audio_path") or payload.get("path")
    if not audio_path:
        raise LLMRequestError(
            "转写缺少本地音频路径",
            "先下载/录制到 data/ 下，再传 {audio_path:'/abs/path.wav'}；不接受外链直传",
        )
    path = Path(str(audio_path))
    if not path.exists():
        raise LLMRequestError(f"音频文件不存在：{path}", "确认路径是绝对路径且文件已落盘")

    with path.open("rb") as fh:
        files = {"file": (path.name, fh, "application/octet-stream")}
        data = {"model": model, "response_format": payload.get("response_format") or "json"}
        resp = _post("/audio/transcriptions", None, files=files, data=data, want_json=True)
    usage = _parse_usage(resp)
    return {
        "text": resp.get("text") or "",
        "segments": resp.get("segments") or [],
        "language": resp.get("language"),
    }, usage, str(resp.get("model") or model)


# ---------------------------------------------------------------- HTTP

def _headers() -> dict:
    return {"Authorization": f"Bearer {settings.ARK_API_KEY}", "Accept": "application/json"}


def _url(path: str) -> str:
    return settings.ARK_BASE_URL.rstrip("/") + path


def _post(path: str, body: dict | None = None, *, files=None, data=None, want_bytes: bool = False, want_json: bool = False):
    timeout = settings.LLM_TIMEOUT
    try:
        resp = requests.post(
            _url(path),
            headers=_headers(),
            json=body if files is None else None,
            data=data if files is not None else None,
            files=files,
            timeout=timeout,
        )
    except requests.Timeout as exc:
        raise LLMTimeoutError(
            f"模型通道超时（>{int(timeout)}s）",
            "稍后用同一 task_type 重试；持续超时把 LLM_TIMEOUT 调大或换更小的模型",
        ) from exc
    except requests.RequestException as exc:
        raise LLMError(
            "模型通道连不上",
            "检查本机网络/代理与 ARK_BASE_URL；不要重试超过 3 次，失败会转人工",
            extra={"error": str(exc)[:200]},
        ) from exc

    if resp.status_code >= 400:
        raise _classify(resp)

    if want_bytes:
        return resp.content, resp.headers.get("Content-Type", "")
    try:
        return resp.json()
    except ValueError as exc:
        raise LLMError("模型通道返回的不是 JSON", "把返回体交给维护的人排查；检查 ARK_BASE_URL 是否指错") from exc


def _post_json(path: str, body: dict) -> dict:
    return _post(path, body)  # type: ignore[return-value]


def _classify(resp: requests.Response) -> AppError:
    body = (resp.text or "")[:400]
    low = body.lower()
    status = resp.status_code

    if status in (401, 403):
        return LLMAuthError(
            f"模型通道拒绝访问（HTTP {status}）",
            "检查 .env 里 ARK_API_KEY 是否有效、是否开通了对应能力；Key 只放 .env，不要贴到聊天里",
            extra={"status": status, "upstream": body},
        )
    if status == 402:
        return LLMQuotaError(
            "模型额度不足（HTTP 402）",
            "到控制台充值或换 Key；本工作台不会自动扣费，失败的任务可按 E_LLM_QUOTA 重排",
            extra={"status": status, "upstream": body},
        )
    if status == 429:
        if any(k in low for k in ("quota", "insufficient", "balance", "arrears", "额度", "欠费", "余额")):
            return LLMQuotaError(
                "模型额度用尽（HTTP 429）",
                "充值或换 Key 后把任务重排；连续失败 3 次会自动标记转人工",
                extra={"status": status, "upstream": body},
            )
        return LLMRateError(
            "模型通道限流（HTTP 429）",
            "按 1s / 5s / 15s 退避重试，或降低并发；任务会回到 pending 队列",
            extra={"status": status, "upstream": body},
        )
    if status == 400:
        return LLMRequestError(
            "模型通道拒收请求参数（HTTP 400）",
            "按 task_type 检查 payload 字段（prompt/messages/size 等），或确认模型 ID 支持这个能力",
            extra={"status": status, "upstream": body},
        )
    if status >= 500:
        return LLMError(
            f"模型通道服务异常（HTTP {status}）",
            "隔几分钟重试；连续失败 3 次会转人工，不要改代码去猜",
            extra={"status": status, "upstream": body},
        )
    return LLMError(
        f"模型通道返回异常（HTTP {status}）",
        "把错误码与返回体发给维护的人；先别重试",
        extra={"status": status, "upstream": body},
    )


# ---------------------------------------------------------------- 记账与失败计数

def _empty_usage() -> dict:
    return {"input_tokens": 0, "output_tokens": 0}


def _parse_usage(resp: dict) -> dict:
    usage = resp.get("usage") or {}
    return {
        "input_tokens": int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
        "output_tokens": int(usage.get("completion_tokens") or usage.get("output_tokens") or 0),
    }


def _db_json(value: Any, limit: int = 4000) -> str | None:
    """JSON 入库；超长截断，避免把整张参考图 base64 写进账单。"""
    if value is None:
        return None
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = str(value)
    return text[:limit]


def _safe_log(task_type: str, model: str, input_tokens: int, output_tokens: int,
              latency_ms: int, ok: bool, workspace_id: str | None,
              channel: str | None = None, mock: bool = False, error: str | None = None,
              request: Any = None, response: Any = None, params: Any = None) -> None:
    try:
        ws = workspace_id or _workspace()
        request_json = _db_json(request)
        prompt_hash = hashlib.sha256((request_json or "").encode("utf-8")).hexdigest() if request_json else None
        db.execute(
            "INSERT INTO llm_calls (workspace_id, task_type, model, channel, input_tokens, output_tokens, "
            "latency_ms, ok, mock, cost, error, request_json, response_json, params_json, prompt_hash, is_test, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (ws, task_type, model, channel or model, int(input_tokens), int(output_tokens), int(latency_ms),
             1 if ok else 0, 1 if mock else 0, "0", error, request_json, _db_json(response),
             _db_json(params), prompt_hash, db.now_iso()),
        )
    except DBError as exc:  # 记账失败不掩盖原始模型错误
        print(f"[llm] WARN 记账失败：{exc.message}")


def _workspace() -> str:
    from core.workspace import current_workspace

    return current_workspace()


def _safe_event(type_: str, task_type: str, payload: dict, actor: str, workspace_id: str | None) -> None:
    try:
        events.emit(type_, "llm", task_type, payload, actor=actor, workspace_id=workspace_id or _workspace())
    except AppError as exc:
        print(f"[llm] WARN 事件写入失败（{type_}）：{exc.message}")


def _bump_failure(task_type: str, exc: AppError, workspace_id: str | None, actor: str) -> None:
    should_emit = False
    with _streak_lock:
        count = _fail_streak.get(task_type, 0) + 1
        _fail_streak[task_type] = count
        if count >= NEED_HUMAN_THRESHOLD and not _need_human.get(task_type):
            _need_human[task_type] = True
            should_emit = True

    exc.extra = dict(exc.extra or {})
    exc.extra["failures"] = count
    if count >= NEED_HUMAN_THRESHOLD:
        exc.extra["need_human"] = True
        exc.hint = f"{exc.hint}；该任务类型已连续失败 {count} 次，已标记转人工：先核对 Key/额度/模型 ID，再恢复队列"

    if should_emit:
        _safe_event(
            "llm.need_human", task_type,
            {"task_type": task_type, "failures": count, "code": exc.code, "message": exc.message},
            actor, workspace_id,
        )


def _clear_failure(task_type: str, workspace_id: str | None, actor: str) -> None:
    recovered = False
    with _streak_lock:
        if _fail_streak.get(task_type):
            _fail_streak[task_type] = 0
        if _need_human.get(task_type):
            _need_human[task_type] = False
            recovered = True
    if recovered:
        _safe_event("llm.recovered", task_type, {"task_type": task_type}, actor, workspace_id)


def _save_b64(b64: str, stem: str) -> Path:
    target_dir = settings.DATA_DIR / "llm_images"
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{stem}.png"
    path.write_bytes(base64.b64decode(b64))
    return path
