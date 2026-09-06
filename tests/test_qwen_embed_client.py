"""Qwen Cloud 임베딩 클라이언트 테스트(실제 네트워크 호출 없음, requests.post monkeypatch).

``EmbeddingClient``의 3단계 폴백(Ollama → Qwen Cloud → 해시) 중 Qwen
Cloud 단계를 담당하는 ``services/qwen_embed_client.py``의 배치 분할과
오류 처리만 검증한다. 실제 배포 환경 확인은 수동으로 했다(fx-trade-
assistant-ai_prompt.md 41.58 참고).
"""

from __future__ import annotations

import pytest

import services.qwen_embed_client as qwen_embed_module
from services.qwen_embed_client import MAX_BATCH_SIZE, QwenEmbedError, embed_texts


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


def _echo_response(batch: list[str]) -> _FakeResponse:
    # DashScope 응답 형식: data 배열 각 항목에 index/embedding.
    return _FakeResponse(
        {"data": [{"index": i, "embedding": [float(len(t)), float(i)]} for i, t in enumerate(batch)]}
    )


def test_embed_texts_requires_api_key():
    with pytest.raises(QwenEmbedError, match="API Key"):
        embed_texts(["hello"], api_key="", base_url="https://example.com", model="text-embedding-v3")


def test_embed_texts_returns_empty_list_without_calling_api(monkeypatch):
    def _fail(*args, **kwargs):
        raise AssertionError("빈 입력이면 API를 호출하지 않아야 한다")

    monkeypatch.setattr(qwen_embed_module.requests, "post", _fail)
    assert embed_texts([], api_key="key", base_url="https://example.com", model="text-embedding-v3") == []


def test_embed_texts_splits_into_batches_and_preserves_order(monkeypatch):
    captured_batches: list[list[str]] = []

    def _fake_post(url, *, headers, json, timeout):
        batch = json["input"]
        captured_batches.append(batch)
        return _echo_response(batch)

    monkeypatch.setattr(qwen_embed_module.requests, "post", _fake_post)

    texts = [f"text-{i}" for i in range(MAX_BATCH_SIZE * 2 + 3)]
    vectors = embed_texts(texts, api_key="key", base_url="https://example.com/v1", model="text-embedding-v3")

    assert len(vectors) == len(texts)
    assert len(captured_batches) == 3  # 10 + 10 + 3
    assert all(len(batch) <= MAX_BATCH_SIZE for batch in captured_batches)
    # 각 벡터의 첫 원소는 해당 텍스트 길이로 만들었으니 순서가 보존됐는지 확인 가능.
    assert vectors[0][0] == float(len(texts[0]))
    assert vectors[-1][0] == float(len(texts[-1]))


def test_embed_texts_raises_on_http_error(monkeypatch):
    monkeypatch.setattr(
        qwen_embed_module.requests, "post", lambda *a, **k: _FakeResponse({}, status_code=403)
    )
    with pytest.raises(QwenEmbedError):
        embed_texts(["hi"], api_key="key", base_url="https://example.com", model="text-embedding-v3")


def test_embed_texts_raises_when_response_missing_data(monkeypatch):
    monkeypatch.setattr(qwen_embed_module.requests, "post", lambda *a, **k: _FakeResponse({}))
    with pytest.raises(QwenEmbedError):
        embed_texts(["hi"], api_key="key", base_url="https://example.com", model="text-embedding-v3")
