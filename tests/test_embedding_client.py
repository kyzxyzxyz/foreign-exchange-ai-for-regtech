"""EmbeddingClient의 3단계 폴백(Ollama -> Cloudflare Workers AI -> 해시) 테스트.

실제 네트워크 호출 없이 ``ollama.Client``/``services.cloudflare_embed_client``를
monkeypatch해서, 설정과 연결 성공/실패 조합에 따라 어느 backend_name이
선택되는지만 검증한다.
"""

from __future__ import annotations

import config.settings as config_settings
import services.embedding_client as embedding_client_module
from services.cloudflare_embed_client import CloudflareEmbedError
from services.embedding_client import EmbeddingClient


def _fake_settings(**overrides) -> config_settings.Settings:
    # 로컬 .env에 실제 Cloudflare 자격증명이 들어있어도(배포 확인용으로 채워둔 값)
    # 테스트가 그 값의 영향을 받지 않도록, 명시적으로 오버라이드하지 않는 한 항상
    # 빈 값으로 시작한다.
    overrides.setdefault("cloudflare_embed_account_id", None)
    overrides.setdefault("cloudflare_embed_api_token", None)
    return config_settings.Settings(**overrides)


class _FailingOllamaClient:
    def embeddings(self, *, model, prompt):
        raise RuntimeError("연결 실패")


def test_falls_back_to_hash_when_llm_mode_is_mock(monkeypatch):
    monkeypatch.setattr(embedding_client_module, "get_settings", lambda: _fake_settings(llm_mode="mock"))
    client = EmbeddingClient()
    assert client.backend_name == "hash"


def test_uses_ollama_when_connection_succeeds(monkeypatch):
    monkeypatch.setattr(
        embedding_client_module, "get_settings", lambda: _fake_settings(llm_mode="live")
    )

    class _FakeOllamaClient:
        def embeddings(self, *, model, prompt):
            return {"embedding": [0.1, 0.2]}

    monkeypatch.setattr(embedding_client_module, "build_ollama_client", lambda *a, **k: _FakeOllamaClient())

    client = EmbeddingClient()
    assert client.backend_name == "ollama"
    assert client.embed(["hello"]) == [[0.1, 0.2]]


def test_skips_cloudflare_without_credentials_and_uses_hash(monkeypatch):
    """Cloudflare 자격증명이 없으면 시도 자체를 건너뛰고 해시 임베딩을 쓴다."""

    monkeypatch.setattr(
        embedding_client_module, "get_settings", lambda: _fake_settings(llm_mode="live")
    )
    monkeypatch.setattr(embedding_client_module, "build_ollama_client", lambda *a, **k: _FailingOllamaClient())

    def _fail_cloudflare(*args, **kwargs):
        raise AssertionError("Cloudflare 자격증명이 없으면 호출하면 안 된다")

    monkeypatch.setattr(embedding_client_module, "cloudflare_embed_texts", _fail_cloudflare)

    client = EmbeddingClient()
    assert client.backend_name == "hash"


def test_uses_cloudflare_when_ollama_fails_and_cloudflare_succeeds(monkeypatch):
    monkeypatch.setattr(
        embedding_client_module,
        "get_settings",
        lambda: _fake_settings(
            llm_mode="live",
            cloudflare_embed_account_id="acc",
            cloudflare_embed_api_token="token",
        ),
    )
    monkeypatch.setattr(embedding_client_module, "build_ollama_client", lambda *a, **k: _FailingOllamaClient())

    calls: list[list[str]] = []

    def _fake_cloudflare_embed(texts, **kwargs):
        calls.append(list(texts))
        return [[9.0, 9.0] for _ in texts]

    monkeypatch.setattr(embedding_client_module, "cloudflare_embed_texts", _fake_cloudflare_embed)

    client = EmbeddingClient()
    assert client.backend_name == "cloudflare"
    assert calls == [["ping"]]

    result = client.embed(["첫번째"])
    assert result == [[9.0, 9.0]]


def test_falls_back_to_hash_when_ollama_and_cloudflare_both_fail(monkeypatch):
    monkeypatch.setattr(
        embedding_client_module,
        "get_settings",
        lambda: _fake_settings(
            llm_mode="live",
            cloudflare_embed_account_id="acc",
            cloudflare_embed_api_token="token",
        ),
    )
    monkeypatch.setattr(embedding_client_module, "build_ollama_client", lambda *a, **k: _FailingOllamaClient())

    def _fail_cloudflare(*args, **kwargs):
        raise CloudflareEmbedError("Cloudflare 실패")

    monkeypatch.setattr(embedding_client_module, "cloudflare_embed_texts", _fail_cloudflare)

    client = EmbeddingClient()
    assert client.backend_name == "hash"
    vectors = client.embed(["아무 텍스트"])
    assert len(vectors) == 1
    assert len(vectors[0]) == 256  # 해시 임베딩 차원


def test_cloudflare_call_failure_falls_back_to_hash(monkeypatch):
    """연결 확인 뒤 실제 임베딩 호출이 실패해도 해시 임베딩으로 이어서 동작한다."""

    monkeypatch.setattr(
        embedding_client_module,
        "get_settings",
        lambda: _fake_settings(
            llm_mode="live",
            cloudflare_embed_account_id="acc",
            cloudflare_embed_api_token="token",
        ),
    )
    monkeypatch.setattr(embedding_client_module, "build_ollama_client", lambda *a, **k: _FailingOllamaClient())

    def _cloudflare(texts, **kwargs):
        if texts == ["ping"]:
            return [[0.0]]
        raise CloudflareEmbedError("일일 한도 초과")

    monkeypatch.setattr(embedding_client_module, "cloudflare_embed_texts", _cloudflare)

    client = EmbeddingClient()
    assert client.backend_name == "cloudflare"
    vectors = client.embed(["텍스트"])
    assert client.backend_name == "hash"
    assert len(vectors[0]) == 256


def test_probe_result_is_reused_until_a_call_fails(monkeypatch):
    """요청마다 새로 만들어도 연결 확인은 한 번만 하고, 호출이 실패하면 다시 확인한다."""

    monkeypatch.setattr(
        embedding_client_module,
        "get_settings",
        lambda: _fake_settings(
            llm_mode="live",
            cloudflare_embed_account_id="acc",
            cloudflare_embed_api_token="token",
        ),
    )
    monkeypatch.setattr(embedding_client_module, "build_ollama_client", lambda *a, **k: _FailingOllamaClient())

    calls: list[list[str]] = []
    fail = {"on": False}

    def _cloudflare(texts, **kwargs):
        calls.append(list(texts))
        if fail["on"]:
            raise CloudflareEmbedError("일시 오류")
        return [[1.0] for _ in texts]

    monkeypatch.setattr(embedding_client_module, "cloudflare_embed_texts", _cloudflare)

    assert EmbeddingClient().backend_name == "cloudflare"
    assert EmbeddingClient().backend_name == "cloudflare"
    assert calls.count(["ping"]) == 1

    fail["on"] = True
    client = EmbeddingClient()
    client.embed(["텍스트"])
    assert client.backend_name == "hash"

    EmbeddingClient()
    assert calls.count(["ping"]) == 2
