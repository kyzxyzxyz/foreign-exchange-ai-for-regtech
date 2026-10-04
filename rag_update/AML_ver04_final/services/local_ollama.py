"""로컬 Ollama(2순위 대체) 연결 확인과 클라이언트.

LLM·Vision OCR·임베딩의 2순위는 이 PC에 설치한 Ollama다. 설치되지 않았거나 모델을
받지 않았으면 그 순위를 건너뛰어야 하므로, 설치된 모델 목록(``/api/tags``)을 짧게
확인하고 몇 분간 기억해 둔다(요청마다 확인하면 느려진다). 호출이 실패하면 기억한
값을 지워 다음에 다시 확인한다.
"""

from __future__ import annotations

import threading
import time

import ollama
import requests

from config.settings import get_settings
from utils.logging import get_logger

logger = get_logger(__name__)

_CHECK_TIMEOUT_SECONDS = 2
_CACHE_TTL_SECONDS = 120

_cache: dict[str, tuple[frozenset[str], float]] = {}
_lock = threading.Lock()


def reset_cache() -> None:
    with _lock:
        _cache.clear()


def installed_models() -> frozenset[str]:
    """로컬 Ollama에 받아 둔 모델 이름들. 연결할 수 없으면 빈 집합."""

    base_url = get_settings().local_ollama_base_url.rstrip("/")
    with _lock:
        cached = _cache.get(base_url)
    if cached is not None and time.monotonic() - cached[1] < _CACHE_TTL_SECONDS:
        return cached[0]

    try:
        response = requests.get(f"{base_url}/api/tags", timeout=_CHECK_TIMEOUT_SECONDS)
        response.raise_for_status()
        names = frozenset(m.get("name", "") for m in response.json().get("models", []))
    except (requests.RequestException, ValueError):
        names = frozenset()
    with _lock:
        _cache[base_url] = (names, time.monotonic())
    return names


def has_model(model: str) -> bool:
    """``qwen2.5``처럼 태그 없이 적어도 ``qwen2.5:latest``를 찾는다."""

    wanted = model.strip()
    if not wanted:
        return False
    for name in installed_models():
        if name == wanted or name == f"{wanted}:latest" or (":" not in wanted and name.startswith(f"{wanted}:")):
            return True
    return False


def client() -> ollama.Client:
    settings = get_settings()
    return ollama.Client(host=settings.local_ollama_base_url, timeout=settings.local_ollama_timeout)
