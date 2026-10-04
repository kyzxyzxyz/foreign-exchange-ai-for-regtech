"""Cloudflare Workers AI(bge-m3) 임베딩 클라이언트 테스트(실제 네트워크 호출 없음).

``EmbeddingClient``의 2단계 폴백(Ollama -> Cloudflare Workers AI) 중
Cloudflare 단계를 담당하는 ``services/cloudflare_embed_client.py``의
배치 분할과 오류 처리만 검증한다. 실제 배포 환경 확인은 수동으로 했다
(fx-trade-assistant-ai_prompt.md 41.58 참고).
"""

from __future__ import annotations

import pytest

import services.cloudflare_embed_client as cf_embed_module
from services.cloudflare_embed_client import MAX_BATCH_SIZE, CloudflareEmbedError, embed_texts


class _FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self._payload


def _success_response(batch: list[str]) -> _FakeResponse:
    return _FakeResponse(
        {
            "success": True,
            "result": {"shape": [len(batch), 2], "data": [[float(len(t)), 0.0] for t in batch]},
            "errors": [],
        }
    )


def test_embed_texts_requires_credentials():
    with pytest.raises(CloudflareEmbedError, match="account ID"):
        embed_texts(
            ["hello"],
            account_id="",
            api_token="",
            model="@cf/baai/bge-m3",
            base_url="https://api.cloudflare.com/client/v4",
        )


def test_embed_texts_returns_empty_list_without_calling_api(monkeypatch):
    def _fail(*args, **kwargs):
        raise AssertionError("빈 입력이면 API를 호출하지 않아야 한다")

    monkeypatch.setattr(cf_embed_module.requests, "post", _fail)
    assert (
        embed_texts(
            [], account_id="acc", api_token="key", model="@cf/baai/bge-m3", base_url="https://x"
        )
        == []
    )


def test_embed_texts_calls_correct_url_and_splits_batches(monkeypatch):
    captured: list[dict] = []

    def _fake_post(url, *, headers, json, timeout):
        captured.append({"url": url, "headers": headers, "batch": json["text"]})
        return _success_response(json["text"])

    monkeypatch.setattr(cf_embed_module.requests, "post", _fake_post)

    texts = [f"t{i}" for i in range(MAX_BATCH_SIZE + 5)]
    vectors = embed_texts(
        texts,
        account_id="acc123",
        api_token="token456",
        model="@cf/baai/bge-m3",
        base_url="https://api.cloudflare.com/client/v4",
    )

    assert len(vectors) == len(texts)
    assert len(captured) == 2  # 20 + 5
    assert captured[0]["url"] == "https://api.cloudflare.com/client/v4/accounts/acc123/ai/run/@cf/baai/bge-m3"
    assert captured[0]["headers"]["Authorization"] == "Bearer token456"


def test_embed_texts_raises_when_success_is_false(monkeypatch):
    monkeypatch.setattr(
        cf_embed_module.requests,
        "post",
        lambda *a, **k: _FakeResponse({"success": False, "errors": ["bad model"]}),
    )
    with pytest.raises(CloudflareEmbedError, match="bad model"):
        embed_texts(
            ["hi"], account_id="acc", api_token="key", model="@cf/baai/bge-m3", base_url="https://x"
        )


def test_embed_texts_raises_on_result_count_mismatch(monkeypatch):
    monkeypatch.setattr(
        cf_embed_module.requests,
        "post",
        lambda *a, **k: _FakeResponse({"success": True, "result": {"data": [[0.0]]}}),
    )
    with pytest.raises(CloudflareEmbedError, match="건만 반환"):
        embed_texts(
            ["hi", "there"],
            account_id="acc",
            api_token="key",
            model="@cf/baai/bge-m3",
            base_url="https://x",
        )
