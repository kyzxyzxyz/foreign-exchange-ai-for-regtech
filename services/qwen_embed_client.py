"""Qwen Cloud(Alibaba Cloud Model Studio/DashScope) 텍스트 임베딩 REST 클라이언트.

``services/embedding_client.py``가 로컬 Ollama(``OLLAMA_EMBED_*``)에 연결하지
못했을 때(배포 환경 등) 경량 해시 임베딩으로 폴백하기 전에 한 번 더 시도하는
클라우드 임베딩 백엔드다. ``services/ocr/qwen_ocr.py``와 마찬가지로 OpenAI
호환(``/compatible-mode/v1``) 엔드포인트를 그대로 쓰지만, 여기서는 이미지가
아니라 ``/embeddings``에 텍스트 배치를 보낸다(스트리밍이 필요 없는 일반
REST 호출).

DashScope의 배치 제한(``text-embedding-v3`` 기준 요청당 최대 10건, 공식 문서
참고)을 넘지 않도록 호출부에서 텍스트를 청크로 나눠 보낸다.
"""

from __future__ import annotations

import requests

from utils.logging import get_logger

logger = get_logger(__name__)

# DashScope 공식 문서 기준 text-embedding-v3/v4의 요청당 최대 배치 건수.
# 이 값을 넘기면 API가 오류를 반환하므로, 호출부에서 항상 이 크기 이하로 나눠 보낸다.
MAX_BATCH_SIZE = 10


class QwenEmbedError(RuntimeError):
    """Qwen Cloud 임베딩 API 호출 실패."""


def embed_texts(
    texts: list[str],
    *,
    api_key: str,
    base_url: str,
    model: str,
    timeout: int = 30,
) -> list[list[float]]:
    """텍스트 목록을 Qwen Cloud 임베딩 벡터 목록으로 변환한다(입력 순서 보존).

    Raises:
        QwenEmbedError: API Key가 없거나 호출/응답 파싱에 실패한 경우.
    """

    if not api_key:
        raise QwenEmbedError("Qwen Cloud 임베딩 API Key가 비어 있습니다.")
    if not texts:
        return []

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    results: list[list[float] | None] = [None] * len(texts)

    for start in range(0, len(texts), MAX_BATCH_SIZE):
        batch = texts[start : start + MAX_BATCH_SIZE]
        payload = {"model": model, "input": batch}
        try:
            response = requests.post(
                f"{base_url.rstrip('/')}/embeddings",
                headers=headers,
                json=payload,
                timeout=timeout,
            )
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as exc:
            raise QwenEmbedError(f"Qwen Cloud 임베딩 호출에 실패했습니다: {exc}") from exc
        except ValueError as exc:
            raise QwenEmbedError(f"Qwen Cloud 임베딩 응답이 JSON 형식이 아닙니다: {exc}") from exc

        try:
            items = data["data"]
            for item in items:
                # API가 응답 순서를 보장하지 않을 수 있어(공식 문서에 명시는 없으나
                # 안전하게) 각 항목의 index로 원래 위치에 되돌려 넣는다.
                results[start + item["index"]] = item["embedding"]
        except (KeyError, IndexError, TypeError) as exc:
            raise QwenEmbedError(f"Qwen Cloud 임베딩 응답 형식이 예상과 다릅니다: {exc}") from exc

    if any(vector is None for vector in results):
        raise QwenEmbedError("Qwen Cloud 임베딩 응답에서 일부 텍스트의 벡터를 받지 못했습니다.")
    return results  # type: ignore[return-value]
