"""1688 凭证向导验收：只写本机 .env、权限 600、不回显 Secret/Token。"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from modules.m1_sourcing import credentials as ali_credentials
from modules.m1_sourcing.openapi1688 import client as ali1688


def _env_text(root: Path) -> str:
    return (root / ".env").read_text(encoding="utf-8")


def test_credentials_write_env_atomic_and_masked(tmp_path):
    (tmp_path / ".env").write_text("KEEP_ME=1\nALI1688_APP_KEY=old\n", encoding="utf-8")
    status = ali_credentials.save_credentials(
        {
            "app_key": "12345678",
            "app_secret": "s" * 32,
            "access_token": "a" * 32,
            "refresh_token": "r" * 32,
            "search_api": "com.alibaba.fenxiao/product.keywords.search",
            "detail_api": "com.alibaba.fenxiao/alibaba.fenxiao.productInfo.get",
        },
        root=tmp_path,
    )
    text = _env_text(tmp_path)
    assert "KEEP_ME=1" in text
    assert "ALI1688_APP_KEY=12345678" in text
    assert text.count("ALI1688_APP_KEY=") == 1
    assert oct((tmp_path / ".env").stat().st_mode)[-3:] == "600"
    assert status["configured"] is True
    assert status["app_key"] == "12****"
    assert "12345678" not in json.dumps(status)
    dumped = json.dumps(status)
    assert "s" * 32 not in dumped
    assert "a" * 32 not in dumped


def test_credentials_blank_keeps_existing(tmp_path):
    (tmp_path / ".env").write_text(
        "ALI1688_APP_KEY=12345678\nALI1688_APP_SECRET=sec\nALI1688_ACCESS_TOKEN=tok\n",
        encoding="utf-8",
    )
    ali_credentials.save_credentials({"refresh_token": "refresh"}, root=tmp_path)
    text = _env_text(tmp_path)
    assert "ALI1688_APP_SECRET=sec" in text
    assert "ALI1688_ACCESS_TOKEN=tok" in text
    assert "ALI1688_REFRESH_TOKEN=refresh" in text


@pytest.mark.parametrize("value", ["bad\nvalue", "bad value", "bad#value", "bad;value"])
def test_credentials_reject_injection(tmp_path, value):
    with pytest.raises(ali_credentials.BadConfig):
        ali_credentials.save_credentials({"app_secret": value}, root=tmp_path)


def test_credentials_route_does_not_echo_secret(client, monkeypatch):
    from modules.m11_ops import api as m11_api

    captured = {}

    def fake_save(body):
        captured.update(body)
        return {"configured": True, "app_key": "1234****5678", "app_secret_present": True,
                "access_token_present": True, "refresh_token_present": False}

    monkeypatch.setattr(m11_api.ali_credentials, "save_credentials", fake_save)
    resp = client.post(
        "/api/v1/ops/ali1688_credentials",
        json={"app_key": "12345678", "app_secret": "SECRET-SHOULD-NOT-ECHO", "access_token": "TOKEN-SHOULD-NOT-ECHO"},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    assert captured["app_secret"] == "SECRET-SHOULD-NOT-ECHO"
    raw = json.dumps(body, ensure_ascii=False)
    assert "SECRET-SHOULD-NOT-ECHO" not in raw
    assert "TOKEN-SHOULD-NOT-ECHO" not in raw


def test_ali1688_test_route_returns_sample_without_echo(client, monkeypatch):
    from modules.m11_ops import api as m11_api

    monkeypatch.setattr(m11_api.ali1688, "app_key", "12345678")
    monkeypatch.setattr(m11_api.ali1688, "app_secret", "secret")
    monkeypatch.setattr(m11_api.ali1688, "access_token", "token")
    monkeypatch.setattr(
        m11_api.ali1688,
        "search_products",
        lambda keyword, page=1, page_size=3: {
            "keyword": keyword, "page": 1, "page_size": 3, "total": 3, "has_more": False,
            "items": [{"title": f"{keyword}-测试结果"}], "api": "com.alibaba.fenxiao/product.keywords.search",
            "fetched_at": "2026-11-24T18:00:00+08:00",
        },
    )
    resp = client.post("/api/v1/ops/ali1688_test", json={"keyword": "折叠椅"})
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    assert data["ok"] is True
    assert data["count"] == 1
    assert data["first_title"] == "折叠椅-测试结果"
    assert "token" not in json.dumps(data)
