"""EmbeddingClient의 4단계 폴백(Ollama -> Cloudflare Workers AI -> Qwen Cloud -> 해시) 테스트.

실제 네트워크 호출 없이 ``ollama.Client``/``services.cloudflare_embed_client``/
``services.qwen_embed_client``를 monkeypatch해서, 설정과 연결 성공/실패
조합에 따라 어느 backend_name이 선택되는지만 검증한다.
"""

from __future__ import annotations

import config.settings as config_settings
import services.embedding_client as embedding_client_module
from services.cloudflare_embed_client import CloudflareEmbedError
from services.embedding_client import EmbeddingClient
from services.qwen_embed_client import QwenEmbedError


def _fake_settings(**overrides) -> config_settings.Settings:
    # 로컬 .env에 실제 Cloudflare/Qwen 자격증명이 들어있어도(배포 확인용으로
    # 채워둔 값) 테스트가 그 값의 영향을 받지 않도록, 명시적으로 오버라이드하지
    # 않는 한 항상 빈 값으로 시작한다.
    overrides.setdefault("cloudflare_embed_account_id", None)
    overrides.setdefault("cloudflare_embed_api_token", None)
    overrides.setdefault("qwen_embed_api_key", None)
    overrides.setdefault("qwen_ocr_api_key", None)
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


def test_skips_cloudflare_without_credentials_and_uses_qwen_cloud(monkeypatch):
    """Cloudflare 자격증명이 없으면 시도 자체를 건너뛰고 바로 Qwen Cloud로 간다."""

    monkeypatch.setattr(
        embedding_client_module,
        "get_settings",
        lambda: _fake_settings(llm_mode="live", qwen_ocr_api_key="test-key"),
    )
    monkeypatch.setattr(embedding_client_module, "build_ollama_client", lambda *a, **k: _FailingOllamaClient())

    def _fail_cloudflare(*args, **kwargs):
        raise AssertionError("Cloudflare 자격증명이 없으면 호출하면 안 된다")

    monkeypatch.setattr(embedding_client_module, "cloudflare_embed_texts", _fail_cloudflare)

    calls: list[list[str]] = []

    def _fake_qwen_embed(texts, **kwargs):
        calls.append(list(texts))
        return [[1.0, 2.0] for _ in texts]

    monkeypatch.setattr(embedding_client_module, "qwen_embed_texts", _fake_qwen_embed)

    client = EmbeddingClient()
    assert client.backend_name == "qwen_cloud"
    assert calls == [["ping"]]

    result = client.embed(["첫번째", "두번째"])
    assert result == [[1.0, 2.0], [1.0, 2.0]]
    assert calls[-1] == ["첫번째", "두번째"]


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

    def _fail_qwen(*args, **kwargs):
        raise AssertionError("Cloudflare가 성공하면 Qwen Cloud는 시도하면 안 된다")

    monkeypatch.setattr(embedding_client_module, "cloudflare_embed_texts", _fake_cloudflare_embed)
    monkeypatch.setattr(embedding_client_module, "qwen_embed_texts", _fail_qwen)

    client = EmbeddingClient()
    assert client.backend_name == "cloudflare"
    assert calls == [["ping"]]

    result = client.embed(["첫번째"])
    assert result == [[9.0, 9.0]]


def test_falls_back_to_qwen_when_ollama_and_cloudflare_both_fail(monkeypatch):
    monkeypatch.setattr(
        embedding_client_module,
        "get_settings",
        lambda: _fake_settings(
            llm_mode="live",
            cloudflare_embed_account_id="acc",
            cloudflare_embed_api_token="token",
            qwen_ocr_api_key="test-key",
        ),
    )
    monkeypatch.setattr(embedding_client_module, "build_ollama_client", lambda *a, **k: _FailingOllamaClient())

    def _fail_cloudflare(*args, **kwargs):
        raise CloudflareEmbedError("Cloudflare도 실패")

    monkeypatch.setattr(embedding_client_module, "cloudflare_embed_texts", _fail_cloudflare)
    monkeypatch.setattr(embedding_client_module, "qwen_embed_texts", lambda texts, **k: [[1.0] for _ in texts])

    client = EmbeddingClient()
    assert client.backend_name == "qwen_cloud"


def test_falls_back_to_hash_when_everything_fails(monkeypatch):
    monkeypatch.setattr(
        embedding_client_module,
        "get_settings",
        lambda: _fake_settings(
            llm_mode="live",
            cloudflare_embed_account_id="acc",
            cloudflare_embed_api_token="token",
            qwen_ocr_api_key="test-key",
        ),
    )
    monkeypatch.setattr(embedding_client_module, "build_ollama_client", lambda *a, **k: _FailingOllamaClient())

    def _fail_cloudflare(*args, **kwargs):
        raise CloudflareEmbedError("Cloudflare 실패")

    def _fail_qwen(*args, **kwargs):
        raise QwenEmbedError("Qwen Cloud도 실패")

    monkeypatch.setattr(embedding_client_module, "cloudflare_embed_texts", _fail_cloudflare)
    monkeypatch.setattr(embedding_client_module, "qwen_embed_texts", _fail_qwen)

    client = EmbeddingClient()
    assert client.backend_name == "hash"
    vectors = client.embed(["아무 텍스트"])
    assert len(vectors) == 1
    assert len(vectors[0]) == 256  # 해시 임베딩 차원


def test_qwen_cloud_reuses_ocr_key_when_embed_key_is_empty(monkeypatch):
    """QWEN_EMBED_API_KEY가 비어 있으면 QWEN_OCR_API_KEY를 재사용한다."""

    monkeypatch.setattr(
        embedding_client_module,
        "get_settings",
        lambda: _fake_settings(llm_mode="live", qwen_embed_api_key="", qwen_ocr_api_key="ocr-key"),
    )
    monkeypatch.setattr(embedding_client_module, "build_ollama_client", lambda *a, **k: _FailingOllamaClient())

    captured_keys: list[str] = []

    def _fake_qwen_embed(texts, *, api_key, **kwargs):
        captured_keys.append(api_key)
        return [[0.0] for _ in texts]

    monkeypatch.setattr(embedding_client_module, "qwen_embed_texts", _fake_qwen_embed)

    EmbeddingClient()
    assert captured_keys == ["ocr-key"]
