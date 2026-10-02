"""화면의 "실행 환경" 표시.

배포 화면(``render_api.py`` ``/api/config``)과 Streamlit 사이드바(``app.py``)가 같은 내용을
보여 주도록 한곳에서 만든다. 기능마다 지금 쓸 수 있는 첫 순위와, 실패하면 넘어갈 대체
순위를 보여 준다(1순위 API → 2순위 로컬 Ollama → 3순위 Mock).
"""

from __future__ import annotations

from pathlib import Path

from config.settings import get_settings
from services import fallback
from rag.retriever import SOURCE_LABELS
from services.embedding_client import EmbeddingClient


def _chain_label(mode: str, tiers: list[fallback.Tier]) -> str:
    usable = [t for t in fallback.select_tiers(mode, tiers) if t.available()]
    if not usable:
        return "사용 불가"
    label = usable[0].label
    if usable[0].key == "mock":
        return f"{label} (API·로컬 Ollama 없음)"
    if len(usable) > 1:
        label += " · 대체: " + " → ".join(t.label for t in usable[1:])
    return label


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
    rag = f"{embedding_label()} + ChromaDB · {SOURCE_LABELS[expected_rag_source()]}"
    fx = "한국은행 ECOS 매매기준율" if s.bok_ecos_api_key else "미설정 (USD 환산액 직접 입력)"
    return [
        ("LLM", _chain_label(s.llm_mode, llm_tiers())),
        ("OCR", _chain_label(s.ocr_mode, ocr_tiers())),
        ("RAG", rag),
        ("환율", fx),
    ]
