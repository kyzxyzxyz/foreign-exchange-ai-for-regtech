"""공용 Embedding 클라이언트.

사유코드 검색(``services/reason_code/mapper.py``)과 RAG 임베딩(``rag/embedder.py``)이
같은 백엔드를 쓴다. ``EMBED_MODE``(기본 auto)에 따라 아래 순서로 연결을 확인해 첫 번째로
되는 것을 쓴다(``services/fallback.py``와 같은 규칙).

    1. Cloudflare Workers AI(``@cf/baai/bge-m3``) - 키(``CLOUDFLARE_EMBED_*``)가 있을 때
    2. 로컬 Ollama(``LOCAL_EMBED_MODEL``, 기본 ``bge-m3``) - 설치돼 있고 모델을 받았을 때
    3. 경량 해시 임베딩(Mock) - 최후 수단. 검색 정확도가 낮다.

1·2는 같은 bge-m3 모델이라 벡터 공간이 같다. 그래서 Cloudflare 호출이 실패하면 같은
색인을 그대로 쓰면서 로컬 Ollama로 다시 시도한다. 해시 임베딩은 벡터 차원과 의미 체계가
달라, 같은 이름의 Vector DB 컬렉션을 공유하지 않도록 백엔드별로 컬렉션 이름을 나눈다
(``backend_name``).

배포 API는 요청마다 ``EmbeddingClient``를 새로 만든다. 그때마다 연결 확인 호출을 보내면
응답이 느려지고 Cloudflare 무료 한도도 쓰므로, 어느 백엔드에 연결됐는지는
``_PROBE_TTL_SECONDS`` 동안 기억해 둔다. 실제 호출이 실패하면 기억한 값을 지운다.
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
import time
from typing import Sequence

from config.settings import get_settings
from services.cloudflare_embed_client import (
    CloudflareEmbedError,
    embed_texts as cloudflare_embed_texts,
)
from services import local_ollama
from utils.logging import get_logger

logger = get_logger(__name__)

_HASH_DIM = 256
_PROBE_TTL_SECONDS = 300

# (설정 조합) -> (연결에 성공한 backend_name, 확인한 시각)
_probe_cache: dict[tuple, tuple[str, float]] = {}
_probe_lock = threading.Lock()


def reset_backend_cache() -> None:
    """기억해 둔 연결 확인 결과를 지운다(설정을 바꾼 뒤나 테스트에서 사용)."""

    with _probe_lock:
        _probe_cache.clear()


def _probe_key(settings) -> tuple:
    return (
        settings.embed_mode,
        settings.local_ollama_base_url,
        settings.local_embed_model,
        settings.cloudflare_embed_account_id,
        settings.cloudflare_embed_model,
    )


def _has_cloudflare(settings) -> bool:
    return bool(settings.cloudflare_embed_account_id and settings.cloudflare_embed_api_token)


_TOKEN_RE = re.compile(r"[0-9A-Za-z가-힣]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _hash_embed(text: str) -> list[float]:
    """의존성 없는 경량 임베딩 (feature hashing).

    실제 의미 임베딩만큼 정교하지 않지만, 키워드가 겹치는 문서를 비슷한
    방향의 벡터로 보내주어 오프라인 데모에서도 Vector Search 흐름을 그대로
    시연할 수 있게 한다.
    """

    vec = [0.0] * _HASH_DIM
    for tok in _tokenize(text):
        digest = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
        idx = digest % _HASH_DIM
        sign = 1.0 if (digest // _HASH_DIM) % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class EmbeddingClient:
    def __init__(self) -> None:
        settings = get_settings()
        self._settings = settings
        self._local_client = None
        self._probe_key = _probe_key(settings)
        with _probe_lock:
            cached = _probe_cache.get(self._probe_key)
        if cached is not None and time.monotonic() - cached[1] < _PROBE_TTL_SECONDS:
            self.backend_name = cached[0]
        else:
            self.backend_name = self._probe()
            with _probe_lock:
                _probe_cache[self._probe_key] = (self.backend_name, time.monotonic())

    def _forget_probe(self) -> None:
        with _probe_lock:
            _probe_cache.pop(self._probe_key, None)

    def _wants(self, tier: str) -> bool:
        return self._settings.embed_mode in ("auto", tier)

    def _local(self):
        if self._local_client is None:
            self._local_client = local_ollama.client()
        return self._local_client

    def _cloudflare_embed(self, texts: list[str]) -> list[list[float]]:
        s = self._settings
        return cloudflare_embed_texts(
            texts,
            account_id=s.cloudflare_embed_account_id or "",
            api_token=s.cloudflare_embed_api_token or "",
            model=s.cloudflare_embed_model,
            base_url=s.cloudflare_embed_base_url,
            timeout=s.cloudflare_embed_timeout,
        )

    def _local_embed(self, texts: list[str]) -> list[list[float]]:
        model = self._settings.local_embed_model
        return [self._local().embeddings(model=model, prompt=t)["embedding"] for t in texts]

    def _local_available(self) -> bool:
        return self._wants("local") and local_ollama.has_model(self._settings.local_embed_model)

    def _probe(self) -> str:
        """Cloudflare → 로컬 Ollama 순서로 연결을 확인하고 성공한 backend_name을 반환한다.

        컬렉션 이름(backend_name)이 색인 도중 바뀌어 벡터 차원이 섞이지 않도록 만들 때 한 번 정한다.
        """

        settings = self._settings
        if self._wants("api"):
            if _has_cloudflare(settings):
                try:
                    self._cloudflare_embed(["ping"])
                    return "cloudflare"
                except CloudflareEmbedError:
                    logger.warning("Cloudflare 임베딩 연결 확인에 실패해 로컬 Ollama 임베딩을 시도합니다.", exc_info=True)
            else:
                logger.info("Cloudflare 임베딩 키가 없어 로컬 Ollama 임베딩을 시도합니다.")
        if self._local_available():
            try:
                self._local_embed(["ping"])
                return "ollama"
            except Exception:
                logger.warning("로컬 Ollama 임베딩 연결 확인에 실패했습니다.", exc_info=True)
        if self._wants("mock"):
            logger.warning("API·로컬 Ollama 임베딩을 쓸 수 없어 경량 해시 임베딩(Mock)으로 대체합니다.")
        return "hash"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        texts = list(texts)
        if self.backend_name == "cloudflare":
            try:
                return self._cloudflare_embed(texts)
            except CloudflareEmbedError:
                logger.warning("Cloudflare 임베딩 호출에 실패해 같은 bge-m3인 로컬 Ollama로 다시 시도합니다.", exc_info=True)
                self._forget_probe()
                if self._local_available():
                    try:
                        return self._local_embed(texts)
                    except Exception:
                        logger.warning("로컬 Ollama 임베딩 호출도 실패했습니다.", exc_info=True)
                self.backend_name = "hash"

        if self.backend_name == "ollama":
            try:
                return self._local_embed(texts)
            except Exception:
                logger.warning("로컬 Ollama 임베딩 호출에 실패해 경량 해시 임베딩으로 대체합니다.", exc_info=True)
                self._forget_probe()
                self.backend_name = "hash"

        return [_hash_embed(t) for t in texts]
