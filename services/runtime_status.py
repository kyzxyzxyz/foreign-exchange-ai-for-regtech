"""화면의 "실행 환경" 표시.

배포 화면(``render_api.py`` ``/api/config``)과 Streamlit 사이드바(``app.py``)가 같은 내용을
보여 주도록 한곳에서 만든다. 기능마다 지금 쓰고 있는 순위 하나만 보여 준다
(1순위 API → 2순위 로컬 Ollama → 3순위 Mock 중 쓸 수 있는 첫 순위).

키가 설정돼 있어도 만료·잔액 부족 등으로 호출이 실패할 수 있다. 그래서 가장 최근 호출에서 앞 순위가 실패해
대체됐으면 실제로 쓴 순위와 실패한 순위를 함께 보여 준다(``fallback.recent``). 다음 호출이 1순위로 성공하면
원래 표시로 돌아온다. 요청이 아직 없을 때도 만료를 알 수 있게, 과금되지 않는 요청으로 1순위 키를 확인해
인증이 거부되면 다음 순위를 보여 준다(``key_check``, 10분마다).
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from config.settings import get_settings
from services import fallback, key_check
from rag.retriever import SOURCE_LABELS
from services.embedding_client import EmbeddingClient


# 실행 환경의 LLM 항목은 같은 LLM을 쓰는 기능들의 최근 호출을 함께 본다.
_LLM_USES = ("거래 문맥 분석", "필요서류 적용 판단", "신고서 서식 선택")
_OCR_USES = ("OCR",)


KeyCheck = tuple[bool | None, float]


def _current_label(
    mode: str, tiers: list[fallback.Tier], uses: tuple[str, ...] = (), key: KeyCheck | None = None
) -> str:
    tier = fallback.first_available(mode, tiers)
    last = fallback.recent(uses)
    if tier is not None and tier.key == "api" and key is not None:
        valid, checked_at = key
        # 키 확인 뒤에 1순위 호출이 성공했으면 그쪽이 더 새로운 정보다.
        succeeded_later = last is not None and last.tier is not None and last.tier.key == "api" and last.at > checked_at
        if valid is False and not succeeded_later:
            rest = fallback.first_available(mode, [t for t in tiers if t.key != "api"])
            used = rest.label if rest is not None else "사용 불가"
            return f"{used} · {tier.label} 키 인증 실패(만료 확인 필요)"
    if last is not None and last.failed:
        failed = ", ".join(last.failed)
        if last.tier is None:
            return f"사용 불가 · 최근 요청에서 {failed} 호출 실패"
        return f"{last.tier.label} · 최근 요청에서 {failed} 호출 실패로 대체"
    if tier is None:
        return "사용 불가"
    if tier.key == "mock":
        return f"{tier.label} (API·로컬 Ollama 없음)"
    return tier.label


def expected_rag_source() -> str:
    """색인할 법령 원문의 예상 출처(API 키·PDF 유무 기준). 실제 출처는 색인 때 정해진다."""

    s = get_settings()
    if s.rag_mode == "api" or (s.rag_mode == "auto" and s.law_api_key):
        return "api"
    if s.rag_mode in ("auto", "local") and any(Path(s.regulation_pdf_dir).glob("*.pdf")):
        return "pdf"
    return "sample"


def embedding_label() -> str:
    s = get_settings()
    backend = EmbeddingClient().backend_name
    if backend == "cloudflare":
        return f"{s.cloudflare_embed_model} (Cloudflare)"
    if backend == "ollama":
        return f"로컬 {s.local_embed_model} (Ollama)"
    return "해시 임베딩(Mock)"


def mode_badges() -> list[tuple[str, str]]:
    from services.llm import llm_tiers
    from services.ocr import ocr_tiers

    s = get_settings()
    # 두 키 확인을 함께 돌려 화면이 기다리는 시간을 줄인다(결과는 10분간 기억).
    checks: dict[str, Callable[[], KeyCheck]] = {"LLM": key_check.ollama_cloud_key, "OCR": key_check.claude_key}
    with ThreadPoolExecutor(max_workers=len(checks)) as pool:
        futures = {name: pool.submit(check) for name, check in checks.items()}
        keys = {name: future.result() for name, future in futures.items()}
    rag = f"{embedding_label()} + ChromaDB · {SOURCE_LABELS[expected_rag_source()]}"
    fx = "한국은행 ECOS 매매기준율" if s.bok_ecos_api_key else "미설정 (USD 환산액 직접 입력)"
    return [
        ("LLM", _current_label(s.llm_mode, llm_tiers(), _LLM_USES, keys["LLM"])),
        ("OCR", _current_label(s.ocr_mode, ocr_tiers(), _OCR_USES, keys["OCR"])),
        ("RAG", rag),
        ("환율", fx),
    ]
