"""화면 3 - 거래 문맥 분석 / 사유코드 (섹션 28, 11~14)."""

from __future__ import annotations

import streamlit as st

from database.connection import get_session
from database.models import TransactionRequest as TransactionORM
from schemas.analysis import TransactionAnalysisInput
from services.llm import get_llm_service
from services.llm.base import LLMServiceError
from services.reason_code.mapper import ReasonCodeMapper
from ui import theme
from utils.logging import get_logger

logger = get_logger(__name__)


def _run_analysis() -> None:
    transaction = st.session_state.transaction_request
    customer = st.session_state.customer_profile
    recipient = transaction.recipient_info

    llm_input = TransactionAnalysisInput(
        raw_transaction_purpose=transaction.raw_transaction_purpose or "",
        remittance_currency=transaction.remittance_currency,
        remittance_amount=str(transaction.remittance_amount) if transaction.remittance_amount else None,
        recipient_name=recipient.recipient_name,
        recipient_country=recipient.recipient_country,
        recipient_type=(recipient.recipient_type.value if recipient.recipient_type else None),
        beneficiary_bank_name=recipient.beneficiary_bank_name,
        customer_type=(customer.customer_type.value if customer.customer_type else None),
        residence_status=(customer.residence_status.value if customer.residence_status else None),
    )

    llm_service = get_llm_service()
    try:
        analysis = llm_service.analyze_transaction(llm_input)
    except LLMServiceError as exc:
        st.error(f"⚠️ {exc}")
        return

    st.session_state.analysis = analysis

    query_text = " ".join(
        filter(
            None,
            [analysis.normalized_purpose, transaction.raw_transaction_purpose, *analysis.important_facts],
        )
    )
    mapper = ReasonCodeMapper()
    st.session_state.reason_code_candidates = mapper.search(query_text, top_k=5)


def render() -> None:
    transaction = st.session_state.transaction_request
    system_lookup = st.session_state.system_lookup

    if transaction is None:
        st.warning("먼저 거래정보를 확정하세요.")
        st.session_state.step = 2
        st.rerun()
        return

    with st.container(border=True, key="fx_card_analysis"):
        theme.section_title("③", "거래 문맥 분석 / 사유코드", "AI가 송금 목적을 구조화하고, 사유코드 후보를 은행원이 확인합니다.")

        recipient = transaction.recipient_info
        c1, c2, c3 = st.columns(3)
        c1.metric("송금금액", f"{transaction.remittance_currency or ''} {transaction.remittance_amount or ''}")
        c2.metric("수취국가", recipient.recipient_country or "-")
        c3.metric("수취은행", recipient.beneficiary_bank_name or "-")
        st.text_area("송금 목적", value=transaction.raw_transaction_purpose or "", height=70, disabled=True)

        if system_lookup is not None:
            with st.expander("🔎 시스템 조회 정보 (참고)", expanded=system_lookup.is_delinquent_borrower):
                l1, l2, l3, l4 = st.columns(4)
                l1.metric("당해연도 누적 미제출 송금액(USD)", f"{system_lookup.annual_accumulated_usd:,.0f}")
                l2.metric("거래외국환은행 지정", "예" if system_lookup.is_bank_designated else "아니오")
                l3.metric("기존 지정 거래목적", system_lookup.designated_purpose or "-")
                l4.metric("신용불량/체납 여부", "⚠️ 해당" if system_lookup.is_delinquent_borrower else "해당없음")
                if system_lookup.is_delinquent_borrower:
                    st.warning("신용정보원 조회 결과 신용불량/체납 이력이 있습니다. 은행원 확인이 필요합니다.")

        st.divider()

        if st.button("🤖 AI 거래 문맥 분석 시작", type="primary"):
            with st.spinner("Ollama LLM으로 거래 목적을 분석하는 중입니다..."):
                _run_analysis()

        analysis = st.session_state.analysis
        if analysis is None:
            st.info("AI 분석을 실행하면 거래 유형과 사유코드 후보를 확인할 수 있습니다.")
            return

        st.markdown("##### 🤖 Ollama 분석 결과")
        a1, a2, a3, a4 = st.columns(4)
        a1.metric("거래 유형", analysis.transaction_category)
        a2.metric("거래 행위", analysis.transaction_action)
        a3.metric("거래 성격", analysis.transaction_nature)
        a4.metric("정규화 거래 목적", analysis.normalized_purpose)
        if analysis.important_facts:
            st.caption("핵심 키워드: " + ", ".join(analysis.important_facts))
        st.caption("※ 이 분석 결과는 참고 정보이며 법률적 최종 판단이 아닙니다.")

        st.markdown("##### 📋 추천 사유코드 (은행원 확인 필요)")
        candidates = st.session_state.reason_code_candidates
        if not candidates:
            st.warning("일치하는 사유코드 후보를 찾지 못했습니다. 사유코드 DB를 확인하세요.")
            return

        options = [f"{c.reason_code.code} · {c.reason_code.name} (유사도 {c.score:.0%})" for c in candidates]
        selected_idx = st.radio(
            "사유코드 후보 중 하나를 선택하세요", options=range(len(options)), format_func=lambda i: options[i]
        )
        selected = candidates[selected_idx]
        with st.container(border=True, key="fx_card_analysis_selected"):
            st.write(f"**{selected.reason_code.code} · {selected.reason_code.name}**  ({selected.reason_code.category})")
            st.caption(selected.reason_code.description)
            if selected.matched_keywords:
                st.caption("일치 키워드: " + " / ".join(selected.matched_keywords))

        confirm_clicked = st.button("✅ 사유코드 확인 → 다음", type="primary")

    if confirm_clicked:
        st.session_state.confirmed_reason_code = selected.reason_code
        if st.session_state.db_transaction_id:
            with get_session() as session:
                row = session.get(TransactionORM, st.session_state.db_transaction_id)
                if row is not None:
                    row.confirmed_reason_code = selected.reason_code.code
        st.session_state.step = 4
        st.rerun()
