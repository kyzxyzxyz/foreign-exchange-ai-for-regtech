"""Cloudflare Workers AI(``@cf/baai/bge-m3``) 텍스트 임베딩 REST 클라이언트.

로컬 Ollama가 없는 배포 환경에서도 로컬과 "동일한" bge-m3 모델을 그대로
쓰기 위한 클라우드 백엔드다. 로컬에서 쓰는 것과 완전히 같은 모델을 그대로
호스팅하고 있어(하루 10,000 뉴런 무료), 벡터
공간이 로컬과 동일하다. Workers AI의 모든 모델이 공유하는 공통 REST
엔드포인트(``/accounts/{account_id}/ai/run/{model}``)로 호출한다.

.. note::
    Cloudflare Workers AI 응답 스키마(``{"success", "result": {"data": [...]}}``)는
    공식 문서에서 구조 자체는 확인했으나(2026-09 기준), 실제 호출은 사용자의
    Cloudflare 계정 자격증명이 있어야 검증 가능하다 - 응답 형식이 예상과
    다르면 ``CloudflareEmbedError``로 원인이 보이게 실패한다(조용히 잘못된
    벡터를 색인하지 않는다).
"""

from __future__ import annotations

import requests

from utils.logging import get_logger

logger = get_logger(__name__)

# Workers AI 요청 하나에 너무 많은 텍스트를 한 번에 보내면 타임아웃/크기 제한에
# 걸릴 수 있어, 호출부에서 이 크기 이하로 나눠 보낸다(공식 배치 한도가 명시돼
# 있지 않아 다른 임베딩 API들의 일반적인 한도에 맞춰 보수적으로 잡았다).
MAX_BATCH_SIZE = 20


class CloudflareEmbedError(RuntimeError):
    """Cloudflare Workers AI 임베딩 API 호출 실패."""


def embed_texts(
    texts: list[str],
    *,
    account_id: str,
    api_token: str,
    model: str,
    base_url: str,
    timeout: int = 30,
) -> list[list[float]]:
    """텍스트 목록을 Cloudflare Workers AI(bge-m3) 임베딩 벡터 목록으로 변환한다(입력 순서 보존).

    Raises:
        CloudflareEmbedError: 자격증명이 없거나 호출/응답 파싱에 실패한 경우.
    """

    if not account_id or not api_token:
        raise CloudflareEmbedError(
            "Cloudflare account ID 또는 API Token이 비어 있습니다."
        )
    if not texts:
        return []

    headers = {"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"}
    url = f"{base_url.rstrip('/')}/accounts/{account_id}/ai/run/{model}"
    vectors: list[list[float]] = []

    for start in range(0, len(texts), MAX_BATCH_SIZE):
        batch = texts[start : start + MAX_BATCH_SIZE]
        try:
            response = requests.post(url, headers=headers, json={"text": batch}, timeout=timeout)
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as exc:
            raise CloudflareEmbedError(f"Cloudflare Workers AI 호출에 실패했습니다: {exc}") from exc
        except ValueError as exc:
            raise CloudflareEmbedError(
                f"Cloudflare Workers AI 응답이 JSON 형식이 아닙니다: {exc}"
            ) from exc

        if not data.get("success", False):
            raise CloudflareEmbedError(f"Cloudflare Workers AI 오류 응답: {data.get('errors')}")

        try:
            batch_vectors = data["result"]["data"]
        except (KeyError, TypeError) as exc:
            raise CloudflareEmbedError(
                f"Cloudflare Workers AI 응답 형식이 예상과 다릅니다: {exc}"
            ) from exc

        if len(batch_vectors) != len(batch):
            raise CloudflareEmbedError(
                f"Cloudflare Workers AI가 {len(batch)}건 중 {len(batch_vectors)}건만 반환했습니다."
            )
        vectors.extend(batch_vectors)

    return vectors
