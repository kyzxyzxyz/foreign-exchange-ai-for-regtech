"""EmbeddingClient의 3단계 대체(Cloudflare → 로컬 Ollama → 해시) 테스트.

실제 네트워크 호출 없이 Cloudflare 호출과 로컬 Ollama(설치 여부·클라이언트)를
monkeypatch해서, 설정과 연결 성공/실패 조합에 따라 어느 backend_name이 선택되는지 검증한다.
"""

from __future__ import annotations

import pytest

import config.settings as config_settings
import services.embedding_client as embedding_client_module
from services.cloudflare_embed_client import CloudflareEmbedError
from services.embedding_client import EmbeddingClient


def _fake_settings(**overrides) -> config_settings.Settings:
    # 로컬 .env에 실제 키가 있어도 테스트가 영향을 받지 않도록 명시하지 않은 키는 비운다.
    overrides.setdefault("cloudflare_embed_account_id", None)
    overrides.setdefault("cloudflare_embed_api_token", None)
    overrides.setdefault("embed_mode", "auto")
    return config_settings.Settings(_env_file=None, **overrides)


_WITH_CLOUDFLARE = {"cloudflare_embed_account_id": "acc", "cloudflare_embed_api_token": "token"}


class _LocalOllama:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls: list[str] = []

    def embeddings(self, *, model, prompt):
        self.calls.append(prompt)
        if self.fail:
            raise RuntimeError("연결 실패")
        return {"embedding": [0.5, 0.5]}


@pytest.fixture
def local(monkeypatch):
    """로컬 Ollama: 기본은 설치되지 않음. ``local.install()``로 bge-m3를 받은 상태로 바꾼다."""

    state = {"installed": False, "client": _LocalOllama()}
    monkeypatch.setattr(embedding_client_module.local_ollama, "has_model", lambda model: state["installed"])
    monkeypatch.setattr(embedding_client_module.local_ollama, "client", lambda: state["client"])

    class _Ctl:
        @staticmethod
        def install(fail: bool = False):
            state["installed"] = True
            state["client"] = _LocalOllama(fail)
            return state["client"]

    return _Ctl


def _use(monkeypatch, **overrides):
    monkeypatch.setattr(embedding_client_module, "get_settings", lambda: _fake_settings(**overrides))


def _cloudflare(monkeypatch, behavior):
    calls: list[list[str]] = []

    def _embed(texts, **kwargs):
        calls.append(list(texts))
        return behavior(list(texts))

    monkeypatch.setattr(embedding_client_module, "cloudflare_embed_texts", _embed)
    return calls


def test_mock_mode_uses_hash(monkeypatch, local):
    local.install()
    _use(monkeypatch, embed_mode="mock", **_WITH_CLOUDFLARE)
    assert EmbeddingClient().backend_name == "hash"


def test_uses_cloudflare_first(monkeypatch, local):
    local.install()
    _use(monkeypatch, **_WITH_CLOUDFLARE)
    calls = _cloudflare(monkeypatch, lambda texts: [[9.0, 9.0] for _ in texts])

    client = EmbeddingClient()
    assert client.backend_name == "cloudflare"
    assert client.embed(["첫번째"]) == [[9.0, 9.0]]
    assert calls == [["ping"], ["첫번째"]]


def test_without_cloudflare_keys_uses_local_ollama(monkeypatch, local):
    ollama = local.install()
    _use(monkeypatch)
    _cloudflare(monkeypatch, lambda texts: pytest.fail("키가 없으면 Cloudflare를 부르면 안 된다"))

    client = EmbeddingClient()
    assert client.backend_name == "ollama"
    assert client.embed(["hello"]) == [[0.5, 0.5]]
    assert ollama.calls == ["ping", "hello"]


def test_cloudflare_probe_failure_falls_back_to_local(monkeypatch, local):
    local.install()
    _use(monkeypatch, **_WITH_CLOUDFLARE)

    def _fail(texts):
        raise CloudflareEmbedError("Cloudflare 실패")

    _cloudflare(monkeypatch, _fail)
    assert EmbeddingClient().backend_name == "ollama"


def test_without_cloudflare_and_local_uses_hash(monkeypatch, local):
    _use(monkeypatch)
    client = EmbeddingClient()
    assert client.backend_name == "hash"
    assert len(client.embed(["아무 텍스트"])[0]) == 256  # 해시 임베딩 차원


def test_cloudflare_call_failure_retries_with_local_same_model(monkeypatch, local):
    """연결 확인 뒤 Cloudflare 호출이 실패하면 같은 bge-m3인 로컬 Ollama로 다시 시도한다."""

    ollama = local.install()
    _use(monkeypatch, **_WITH_CLOUDFLARE)

    def _cloud(texts):
        if texts == ["ping"]:
            return [[0.0]]
        raise CloudflareEmbedError("일일 한도 초과")

    _cloudflare(monkeypatch, _cloud)
    client = EmbeddingClient()
    assert client.backend_name == "cloudflare"
    assert client.embed(["텍스트"]) == [[0.5, 0.5]]
    assert client.backend_name == "cloudflare"  # 같은 벡터 공간이라 색인은 그대로 쓴다
    assert ollama.calls == ["텍스트"]


def test_cloudflare_and_local_call_failure_falls_back_to_hash(monkeypatch, local):
    local.install(fail=True)
    _use(monkeypatch, **_WITH_CLOUDFLARE)

    def _cloud(texts):
        if texts == ["ping"]:
            return [[0.0]]
        raise CloudflareEmbedError("일시 오류")

    _cloudflare(monkeypatch, _cloud)
    client = EmbeddingClient()
    vectors = client.embed(["텍스트"])
    assert client.backend_name == "hash"
    assert len(vectors[0]) == 256


def test_probe_result_is_reused_until_a_call_fails(monkeypatch, local):
    """요청마다 새로 만들어도 연결 확인은 한 번만 하고, 호출이 실패하면 다시 확인한다."""

    _use(monkeypatch, **_WITH_CLOUDFLARE)
    fail = {"on": False}

    def _cloud(texts):
        if fail["on"]:
            raise CloudflareEmbedError("일시 오류")
        return [[1.0] for _ in texts]

    calls = _cloudflare(monkeypatch, _cloud)

    assert EmbeddingClient().backend_name == "cloudflare"
    assert EmbeddingClient().backend_name == "cloudflare"
    assert calls.count(["ping"]) == 1

    fail["on"] = True
    client = EmbeddingClient()
    client.embed(["텍스트"])
    assert client.backend_name == "hash"

    EmbeddingClient()
    assert calls.count(["ping"]) == 2
