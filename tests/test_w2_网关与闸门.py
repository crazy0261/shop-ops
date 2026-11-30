"""W2 验收：v2 全集 task_type、mock 不装真、记账、额度/限流错误码、连续失败转人工、闸门 7×正反。"""

from __future__ import annotations

import pytest

from config import settings
from core import db, events, guard, llm
from core.errors import (
    LLMAuthError,
    LLMConfigError,
    LLMError,
    LLMQuotaError,
    LLMRateError,
    LLMRequestError,
)


# ---------------------------------------------------------------- 模型网关

def test_all_v2_task_types_run_in_mock_mode():
    assert len(llm.TASK_TYPES) == len(llm.LEGACY_TASK_TYPES) + len(llm.V2_TASK_TYPES) >= 30
    assert settings.is_mock is True

    for task_type in llm.TASK_TYPES:
        result = llm.run(task_type, {"text": "demo", "prompt": "demo"})
        assert result["ok"] is True
        assert result["model"] == "mock", f"{task_type} 在模拟模式下没有标 mock"
        assert result["mock"] is True
        assert result["data"]["_mock"] is True
        assert set(result["usage"]) >= {"input_tokens", "output_tokens"}

    rows = db.query("SELECT task_type, model, ok FROM llm_calls ORDER BY id")
    assert len(rows) == len(llm.TASK_TYPES)
    assert {r["task_type"] for r in rows} == set(llm.TASK_TYPES)
    assert all(r["model"] == "mock" and r["ok"] == 1 for r in rows)


def test_unknown_task_type_is_rejected():
    from core.errors import BadRequest

    with pytest.raises(BadRequest) as exc:
        llm.run("image.nope", {"prompt": "x"})
    assert exc.value.code == "E_LLM_TASK_TYPE"
    assert "text.extract" in exc.value.hint


def test_mock_does_not_pretend_real_output():
    result = llm.run("image.gen", {"prompt": "oak table", "size": "1024x1024"})
    assert result["model"] == "mock"
    assert result["mock"] is True
    assert "mock://" in result["data"]["images"][0]["url"]
    assert "演示模式" in result["data"]["note"]


class FakeResponse:
    def __init__(self, status_code: int, text: str = ""):
        self.status_code = status_code
        self.text = text


@pytest.mark.parametrize(
    "status,body,expected",
    [
        (402, "", LLMQuotaError),
        (429, '{"error":{"code":"insufficient_quota","message":"quota exceeded"}}', LLMQuotaError),
        (429, '{"error":{"message":"rate limit reached"}}', LLMRateError),
        (401, "", LLMAuthError),
        (400, '{"error":"bad param"}', LLMRequestError),
        (503, "", LLMError),
    ],
)
def test_upstream_errors_map_to_contract_codes(status, body, expected):
    err = llm._classify(FakeResponse(status, body))
    assert isinstance(err, expected)
    assert err.code == expected.code
    assert err.hint


def test_three_consecutive_failures_mark_need_human(monkeypatch):
    monkeypatch.setattr(settings, "ARK_API_KEY", "test-key", raising=False)
    monkeypatch.setattr(settings, "ARK_BASE_URL", "https://model.example.local/api/v3", raising=False)
    monkeypatch.setattr(settings, "ARK_MODEL_TEXT", "ep-test", raising=False)
    monkeypatch.setattr(settings, "LLM_MODE", "live", raising=False)

    def boom(path, body, **kwargs):
        raise LLMQuotaError("额度不足", "充值或换 Key 后再重试")

    monkeypatch.setattr(llm, "_post_json", boom)

    errors = []
    for _ in range(3):
        with pytest.raises(LLMQuotaError) as exc:
            llm.run("text.copy", {"text": "x"})
        errors.append(exc.value)

    assert errors[-1].extra["need_human"] is True
    assert errors[-1].extra["failures"] == 3
    assert "转人工" in errors[-1].hint

    types = [e["type"] for e in events.list_events(limit=30)]
    assert "llm.need_human" in types

    rows = db.query("SELECT ok FROM llm_calls")
    assert len(rows) == 3
    assert all(r["ok"] == 0 for r in rows)


def test_live_mode_without_model_raises_config_error(monkeypatch):
    monkeypatch.setattr(settings, "ARK_API_KEY", "test-key", raising=False)
    monkeypatch.setattr(settings, "ARK_MODEL_TEXT", "", raising=False)
    monkeypatch.setattr(settings, "LLM_MODE", "live", raising=False)

    with pytest.raises(LLMConfigError) as exc:
        llm.run("text.copy", {"text": "x"})
    assert exc.value.code == "E_LLM_CONFIG"
    assert "ARK_MODEL_TEXT" in exc.value.hint


def test_task_types_meta_reflects_mock():
    meta = llm.task_types_meta()
    assert len(meta) == len(llm.TASK_TYPES)
    assert all(item["mock"] is True and item["model"] == "mock" for item in meta)


# ---------------------------------------------------------------- 合规闸门

POSITIVE = {
    "product_attrs": {
        "attrs": {"material": "MDF with oak veneer", "weight_g": "12000", "load_g": "50000"},
        "sources": {
            "material": {"source": "import", "confidence": 0.92},
            "weight_g": {"source": "manual", "confidence": 0.98},
            "load_g": {"source": "import", "confidence": 0.85},
        },
    },
    "listing_text": {
        "market": "US",
        "lang": "en",
        "title": "Oak Veneer Side Table, 110 lb Load Tested",
        "bullets": ["Fits small apartments", "Assembly in 10 minutes", "Ships from US warehouse"],
        "desc": "MDF top with oak veneer, measured 60x60 cm. Net weight 12 kg.",
    },
    "image_prompt": {
        "prompt": "oak veneer side table on warm white background, soft daylight, product photography, no text",
    },
    "video_script": {
        "script": "Hook: small apartment with no space? Show the 60x60 cm table in a 12 m² room. CTA: link in bio.",
        "ai_disclosure": {"mode": "label", "text": "AI generated visuals"},
    },
    "publish_payload": {
        "account_id": 1,
        "precheck_passed": True,
        "privacy_level": "PUBLIC",
        "last_24h_publish_count": 1,
        "variant_similarity": 0.2,
        "content_hash": "hash-a",
    },
}

NEGATIVE = {
    "product_attrs": {
        "attrs": {"material": "solid oak", "load": "300 kg"},
        "sources": {"material": {"source": "ai", "confidence": 0.9}},
    },
    "listing_text": {
        "market": "US",
        "lang": "zh",
        "title": "Best solid wood desk, guaranteed 100%",
        "bullets": ["治疗腰痛，抗菌面料", "迪士尼联名款"],
        "desc": "全网最好的桌子",
    },
    "image_prompt": {
        "prompt": "before/after photo shot in a real customer home, celebrity lookalike holding the table",
    },
    "video_script": {
        "script": "月销 10万+，五星好评，guaranteed best seller",
    },
    "publish_payload": {
        "account_id": 0,
        "precheck_passed": False,
        "privacy_level": "PUBLIC",
        "last_24h_publish_count": 8,
        "variant_similarity": 0.95,
        "content_hash": "same-hash",
        "recent_content_hashes": ["same-hash"],
    },
}


@pytest.mark.parametrize("kind", sorted(POSITIVE))
def test_guard_positive_cases_pass(kind):
    result = guard.check(kind, POSITIVE[kind])
    assert result["pass"] is True, result["violations"]
    assert result["violations"] == []


@pytest.mark.parametrize("kind", sorted(NEGATIVE))
def test_guard_negative_cases_block(kind):
    result = guard.check(kind, NEGATIVE[kind])
    assert result["pass"] is False
    assert result["violations"], f"{kind} 该拦的没拦住"
    for item in result["violations"]:
        assert item["code"] and item["message"] and item["fix"], item


def test_guard_negative_expectations_are_specific():
    attrs = guard.check("product_attrs", NEGATIVE["product_attrs"])["violations"]
    codes = {v["code"] for v in attrs}
    assert {"E_ATTR_NO_SOURCE", "E_ATTR_AI_FABRICATED"} <= codes

    listing = guard.check("listing_text", NEGATIVE["listing_text"])["violations"]
    codes = {v["code"] for v in listing}
    assert {"E_LISTING_LANG", "E_LISTING_ABSOLUTE", "E_LISTING_MEDICAL", "E_LISTING_BRAND"} <= codes

    image = guard.check("image_prompt", NEGATIVE["image_prompt"])["violations"]
    codes = {v["code"] for v in image}
    assert {"E_IMG_BEFORE_AFTER", "E_IMG_FAKE_SCENE", "E_IMG_PORTRAIT"} <= codes

    video = guard.check("video_script", NEGATIVE["video_script"])["violations"]
    codes = {v["code"] for v in video}
    assert {"E_VIDEO_NO_DISCLOSURE", "E_VIDEO_FAKE_SALES", "E_VIDEO_ABSOLUTE"} <= codes

    publish = guard.check("publish_payload", NEGATIVE["publish_payload"])["violations"]
    codes = {v["code"] for v in publish}
    assert {"E_PUB_NO_ACCOUNT", "E_PUB_UNREVIEWED", "E_PUB_QUOTA", "E_PUB_VARIANT", "E_PUB_DUPLICATE"} <= codes


def test_guard_blocks_unknown_kind_and_bad_payload():
    unknown = guard.check("brand_new_kind", {})
    assert unknown["pass"] is False
    assert unknown["violations"][0]["code"] == "E_GUARD_UNKNOWN_KIND"
    assert unknown["violations"][0]["fix"]

    bad = guard.check("product_attrs", "just a string")
    assert bad["pass"] is False
    assert bad["violations"][0]["code"] in {"E_GUARD_BAD_PAYLOAD", "E_ATTR_NO_DATA"}
    assert bad["violations"][0]["fix"]


def test_image_portrait_can_pass_with_consent():
    blocked = guard.check("image_prompt", {"prompt": "明星风格模特手持边桌，浅灰背景"})
    assert blocked["pass"] is False
    assert any(v["code"] == "E_IMG_PORTRAIT" for v in blocked["violations"])

    allowed = guard.check("image_prompt", {
        "prompt": "明星风格模特手持边桌，浅灰背景",
        "portrait_consent": True,
    })
    assert allowed["pass"] is True


# ---------------------------------------------------------------- 接口串联

def test_api_guard_check_and_llm_run(client):
    bad = client.post("/api/v1/m0/guard_check", json={"kind": "listing_text", "payload": NEGATIVE["listing_text"]})
    body = bad.get_json()
    assert body["ok"] is True
    assert body["data"]["pass"] is False
    assert len(body["data"]["violations"]) >= 4

    run = client.post("/api/v1/m0/llm_run", json={"task_type": "text.extract", "payload": {"text": "demo"}})
    data = run.get_json()["data"]
    assert data["model"] == "mock"
    assert data["latency_ms"] >= 0

    calls = client.get("/api/v1/m0/llm_calls?size=5").get_json()
    assert calls["meta"]["total"] == 1  # 每次调用都记账；本用例只调了一次
    assert calls["data"][0]["model"] == "mock"
