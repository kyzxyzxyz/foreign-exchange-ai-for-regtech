"""FIXAR(ForeIgn eXchange AI for RegTech) - Streamlit 진입점 (섹션 25).

은행원 업무 화면을 Wizard 방식(① 업로드 → ② OCR 확인 → ③ 거래 문맥 분석 →
④ 법령/필요서류 → ⑤ SWIFT 조회 → ⑥ 최종 처리 요약)으로 구성한다.

이 시스템은 은행원의 업무를 지원하는 도구이며, AI가 법률적 최종 판단이나
실제 송금 승인 여부를 자동으로 결정하지 않는다.
"""

from __future__ import annotations

import streamlit as st

from config.settings import get_settings
from database.connection import init_db
from frontend import ocr_result, regulation, summary, swift, theme, transaction_analysis, upload
from utils.logging import get_logger

logger = get_logger(__name__)

STEPS: list[tuple[int, str]] = [
    (1, "신청서 업로드"),
    (2, "OCR 결과 확인"),
    (3, "거래 문맥 분석"),
    (4, "법령 · 필요서류"),
    (5, "SWIFT 조회"),
    (6, "최종 처리 요약"),
]

_STEP_RENDERERS = {
    1: upload.render,
    2: ocr_result.render,
    3: transaction_analysis.render,
    4: regulation.render,
    5: swift.render,
    6: summary.render,
}

_MODE_LABELS = {
    "mock": "Mock", "live": "Live(Ollama)", "vision": "Vision(Ollama)",
    "paddle": "PaddleOCR", "pdf": "PDF",
}


def _init_state() -> None:
    defaults = {
        "step": 1,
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
    mode_badges = [
        ("LLM", _MODE_LABELS[settings.llm_mode]),
        ("OCR", _MODE_LABELS[settings.ocr_mode]),
        ("RAG", _MODE_LABELS[settings.rag_mode]),
    ]
    theme.render_sidebar(STEPS, st.session_state.step, mode_badges)

    theme.render_page_header(st.session_state.step)
    theme.render_notice()

    renderer = _STEP_RENDERERS.get(st.session_state.step, upload.render)
    renderer()


if __name__ == "__main__":
    main()
