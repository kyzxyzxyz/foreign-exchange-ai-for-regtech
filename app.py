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

from database.connection import init_db
from services.runtime_status import mode_badges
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
    (4, "사유코드 · 필요서류"),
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

@st.cache_resource(ttl=30, show_spinner=False)
def _mode_badges() -> list[tuple[str, str]]:
    """사이드바 실행 환경 표시(배포 화면 /api/config와 같은 내용).

    기능마다 지금 쓰고 있는 순위(API → 로컬 Ollama → Mock 중 하나)만 보여 준다.
    로컬 Ollama·임베딩 연결을 확인하므로 리런마다 다시 하지 않도록 30초 기억한다.
    """
    return mode_badges()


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
        # ③ 검색 후보에 없어 은행원이 직접 찾아 고른 사유코드(처리 로그에 "직접 선택"으로 남는다).
        "reason_code_manual_codes": [],
        "reason_code_embedding_backend": None,
        # ④에서 법령·필요서류를 비교 중인 사유코드와, ④ '다음'으로 확정한 사유코드.
        "reason_code_viewing": None,
        "confirmed_reason_code": None,
        # 후보별 법령·필요서류 검색 결과(④에서 후보를 바꿨다가 돌아와도 다시 검색하지 않음).
        "regulation_views": {},
        # 사유코드·검색 조건별 거래외국환은행 지정 대상 판단(제10-11조제1항, AI). 배포 화면은 법령 검색 응답에 함께 온다.
        "designation_views": {},
        "regulation_matches": [],
        "regulation_matches_for_code": None,
        "regulation_embedding_backend": None,
        "payment_procedure_citations": None,
        "payment_procedure_citations_for_articles": None,
        "required_documents": None,
        "required_documents_for_code": None,
        "payment_reason_docs_required": True,
        "payment_procedure_blocked_message": None,
        "payment_cumulative_added_usd": None,
        "payment_small_amount_exception": False,
        "reason_scope_warning": None,
        "swift_result": None,
        "swift_queried_code": None,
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

    theme.render_sidebar(STEPS, st.session_state.step, st.session_state.max_step_reached, _mode_badges())

    theme.render_page_header(st.session_state.step)
    theme.render_notice()

    renderer = _STEP_RENDERERS.get(st.session_state.step, upload.render)
    renderer()


if __name__ == "__main__":
    main()
