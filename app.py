"""FIXAR(ForeIgn eXchange AI for RegTech) - Streamlit 진입점 (섹션 25).

은행원 업무 화면을 Wizard 방식(① 업로드 → ② OCR 확인 → ③ 거래 문맥 분석 →
④ 법령/필요서류 → ⑤ SWIFT 조회 → ⑥ 최종 처리 요약)으로 구성하고,
⑦ 처리 로그 / ⑧ 고객 데이터 / ⑨ 사유코드 / ⑩ 지정목적코드에서 DB에 쌓인
이력과 각종 코드 마스터를 조회한다.

이 시스템은 은행원의 업무를 지원하는 도구이며, AI가 법률적 최종 판단이나
실제 송금 승인 여부를 자동으로 결정하지 않는다.
"""

from __future__ import annotations

import streamlit as st

from config.settings import get_settings
from database.connection import init_db
from services.embedding_client import EmbeddingClient
from frontend import (
    customer_data,
    ocr_result,
    processing_log,
    purpose_codes,
    reason_codes,
    regulation,
    summary,
    swift,
    theme,
    transaction_analysis,
    upload,
)
from utils.logging import get_logger

logger = get_logger(__name__)

STEPS: list[tuple[int, str]] = [
    (1, "신청서 업로드"),
    (2, "OCR 결과 확인"),
    (3, "거래 문맥 분석"),
    (4, "법령 · 필요서류"),
    (5, "SWIFT 조회"),
    (6, "최종 처리 요약"),
    (7, "처리 로그"),
    (8, "고객 데이터"),
    (9, "사유코드"),
    (10, "지정목적코드"),
]

_STEP_RENDERERS = {
    1: upload.render,
    2: ocr_result.render,
    3: transaction_analysis.render,
    4: regulation.render,
    5: swift.render,
    6: summary.render,
    7: processing_log.render,
    8: customer_data.render,
    9: reason_codes.render,
    10: purpose_codes.render,
}

_MODE_LABELS = {
    "mock": "Mock",
    "pdf": "PDF",
    "api": "국가법령정보 API",
}


def _model_mode_label(mode: str, model_name: str, backend_label: str = "Ollama") -> str:
    """LLM/OCR 모드 배지 라벨.

    ``live``/``vision``/``qwen_cloud``/``claude``면 실제 사용 중인 모델명을 함께
    보여준다(예: ``qwen2.5vl (Ollama)``, ``qwen2.5-omni-7b (Qwen Cloud)``) -
    그냥 "Live(Ollama)"라고만 나오면 어떤 모델을 쓰는지 화면만 봐서는 알 수
    없다는 점을 개선했다.
    """
    if mode in ("live", "vision", "qwen_cloud", "claude"):
        return f"{model_name} ({backend_label})"
    return _MODE_LABELS.get(mode, mode)


@st.cache_resource(ttl=30, show_spinner=False)
def _current_embedding_backend() -> tuple[str, str]:
    """실제로 연결에 성공한 임베딩 백엔드와 그 모델명을 반환한다.

    ``services/embedding_client.py``가 시도하는 순서(Ollama → Cloudflare
    Workers AI → Qwen Cloud → 해시)대로 실제 연결을 한 번 확인해야 정확히
    알 수 있어(설정만 보고는 Ollama Cloud처럼 설정상 "live"여도 실제로는
    임베딩을 지원하지 않아 런타임에 폴백되는 경우를 판단할 수 없다),
    ``EmbeddingClient()``를 직접 만들어 ``backend_name``을 읽는다. 매
    리런마다 다시 연결을 확인하면 느려지므로 짧게(30초) 캐싱한다.
    """
    settings = get_settings()
    backend = EmbeddingClient()
    if backend.backend_name == "ollama":
        return "ollama", settings.ollama_embed_model
    if backend.backend_name == "cloudflare":
        return "cloudflare", settings.cloudflare_embed_model
    if backend.backend_name == "qwen_cloud":
        return "qwen_cloud", settings.qwen_embed_model
    return "hash", "해시 임베딩"


def _rag_mode_label(rag_mode: str, llm_mode: str) -> str:
    """RAG 모드 배지 라벨.

    RAG_MODE(mock/pdf/api)는 색인하는 원문이 샘플 텍스트/PDF/API냐만
    결정할 뿐, 검색 자체는 어느 쪽이든 항상 같은 두 구성요소가 담당한다
    (rag/retriever.py): 임베딩(텍스트→벡터 변환)과 ChromaDB
    (``chromadb.PersistentClient``, 벡터 저장/검색)다.

    임베딩은 ``LLM_MODE=live``일 때만 시도하며(``RAG_MODE``와는 무관),
    로컬 Ollama(``bge-m3``) → Cloudflare Workers AI(``@cf/baai/bge-m3``,
    로컬과 동일한 모델을 그대로 쓰는 배포 환경용) → Qwen Cloud
    (``text-embedding-v3``, 근사 대체 2차 폴백) → 경량 해시 순서로 폴백한다
    (``services/embedding_client.py``). 배지도 실제로 어느 백엔드에
    연결됐는지(``_current_embedding_backend``) 그대로 보여준다 - 예전에는
    ``llm_mode=="live"``면 무조건 ``bge-m3``라고만 표시해서, Ollama Cloud처럼
    설정상 live여도 실제로는 임베딩을 지원하지 않아 해시로 폴백된 경우까지
    "bge-m3"로 잘못 표시되는 문제가 있었다.
    """
    if llm_mode != "live":
        embedding = "해시 임베딩 + ChromaDB"
    else:
        backend_name, model_name = _current_embedding_backend()
        backend_label = {"ollama": "Ollama", "cloudflare": "Cloudflare", "qwen_cloud": "Qwen Cloud"}.get(
            backend_name
        )
        embedding = f"{model_name} + ChromaDB" if backend_label is None else f"{model_name} ({backend_label}) + ChromaDB"
    return f"{embedding} ({_MODE_LABELS.get(rag_mode, rag_mode)})"


def _init_state() -> None:
    defaults = {
        "step": 1,
        # 사이드바에서 실제로 완료(제출/확정)한 가장 마지막 단계 번호. 사이드바
        # 목차를 눌러 자유롭게 이동해도 이 값은 안 바뀌고, 각 화면의 "다음"류
        # 액션이 실제로 성공했을 때만 갱신된다 - "✅ 완료" 표시가 단순히
        # 지금 보고 있는 단계보다 번호가 작다는 이유만으로 뜨지 않게 하기 위함.
        "max_step_reached": 1,
        "uploaded_file_path": None,
        "ocr_result": None,
        "customer_profile": None,
        "transaction_request": None,
        "system_lookup": None,
        "analysis": None,
        "reason_code_candidates": [],
        "reason_code_embedding_backend": None,
        "confirmed_reason_code": None,
        "regulation_matches": [],
        "regulation_matches_for_code": None,
        "regulation_embedding_backend": None,
        "payment_procedure_citations": None,
        "payment_procedure_citations_for_articles": None,
        "required_documents": None,
        "required_documents_for_code": None,
        "swift_result": None,
        "swift_queried_code": None,
        "db_customer_id": None,
        "db_transaction_id": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def main() -> None:
    st.set_page_config(
        page_title="FIXAR",
        page_icon="🏦",
        layout="wide",
    )
    theme.inject_theme()

    init_db()
    _init_state()

    settings = get_settings()
    ocr_model_name, ocr_backend_label = {
        "qwen_cloud": (settings.qwen_ocr_model, "Qwen Cloud"),
        "claude": (settings.claude_ocr_model, "Claude"),
    }.get(settings.ocr_mode, (settings.ollama_vision_model, "Ollama"))
    mode_badges = [
        ("LLM", _model_mode_label(settings.llm_mode, settings.ollama_model)),
        ("OCR", _model_mode_label(settings.ocr_mode, ocr_model_name, ocr_backend_label)),
        ("RAG", _rag_mode_label(settings.rag_mode, settings.llm_mode)),
    ]
    theme.render_sidebar(STEPS, st.session_state.step, st.session_state.max_step_reached, mode_badges)

    theme.render_page_header(st.session_state.step)
    theme.render_notice()

    renderer = _STEP_RENDERERS.get(st.session_state.step, upload.render)
    renderer()


if __name__ == "__main__":
    main()
