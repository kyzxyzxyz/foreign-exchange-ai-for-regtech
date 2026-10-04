"""Ollama Cloud 클라이언트 생성 헬퍼 (LLM 1순위).

``OLLAMA_BASE_URL``/``OLLAMA_API_KEY``로 Ollama Cloud에 접속한다. 로컬 Ollama(2순위)는
``services/local_ollama.py``가 따로 만든다.
"""

from __future__ import annotations

import ollama

from config.settings import Settings


def build_ollama_client(
    settings: Settings,
    *,
    host: str | None = None,
    api_key: str | None = None,
    timeout: int | None = None,
) -> ollama.Client:
    """Ollama 클라이언트를 만든다.

    ``host``/``api_key`` 를 명시하지 않으면 기본 Ollama 접속 정보
    (``settings.ollama_base_url`` / ``settings.ollama_api_key``)를 사용한다.
    """

    resolved_host = host if host is not None else settings.ollama_base_url
    resolved_key = api_key if api_key is not None else settings.ollama_api_key

    headers: dict[str, str] = {}
    if resolved_key:
        headers["authorization"] = f"Bearer {resolved_key}"

    return ollama.Client(
        host=resolved_host,
        timeout=timeout if timeout is not None else settings.ollama_timeout,
        headers=headers or None,
    )
