"""화면 6 - 최종 처리 요약 (섹션 31).

AI 분석/검색 결과는 참고 정보로만 표시하며, 최종 처리 완료는 은행원의
확인을 거쳐 이루어진다.
"""

from __future__ import annotations

import streamlit as st

from database.connection import get_session
from database.models import TransactionRequest as TransactionORM
from database.models import TransactionStatus
from schemas.swift import SwiftLookupResult
from frontend import theme
from utils.labels import CUSTOMER_TYPE_LABELS, RESIDENCE_STATUS_LABELS, label
from utils.logging import get_logger

logger = get_logger(__name__)


def render() -> None:
    customer = st.session_state.customer_profile
    transaction = st.session_state.transaction_request
    analysis = st.session_state.analysis
    reason_code = st.session_state.confirmed_reason_code
    swift_result = st.session_state.swift_result
    required = st.session_state.required_documents

    if customer is None or transaction is None:
        st.warning("먼저 거래정보를 확정하세요.")
        st.session_state.step = 1
        st.rerun()
        return

    recipient = transaction.recipient_info

    with st.container(border=True, key="fx_card_summary"):
        theme.section_title("⑥", "외환거래 처리 요약", "전체 거래 정보를 확인한 뒤 최종 처리를 완료하세요.")

        col1, col2 = st.columns(2)
        with col1:
            with st.container(border=True, key="fx_card_sum_customer"):
                st.markdown("**[고객]**")
                st.write(customer.name_ko or customer.name_eng or "-")
                st.caption(
                    f"{label(CUSTOMER_TYPE_LABELS, customer.customer_type)} / "
                    f"{label(RESIDENCE_STATUS_LABELS, customer.residence_status)}"
                )

            with st.container(border=True, key="fx_card_sum_remit"):
                st.markdown("**[송금]**")
                st.write(f"{transaction.remittance_currency or ''} {transaction.remittance_amount or ''}")

            with st.container(border=True, key="fx_card_sum_recipient"):
                st.markdown("**[수취인]**")
                st.write(recipient.recipient_name or "-")
                st.caption(recipient.recipient_country or "-")

            with st.container(border=True, key="fx_card_sum_bank"):
                st.markdown("**[수취은행]**")
                st.write(recipient.beneficiary_bank_name or "-")
                st.caption(recipient.swift_bic or "-")

        with col2:
            with st.container(border=True, key="fx_card_sum_analysis"):
                st.markdown("**[거래 분석]**  (참고 정보)")
                if analysis:
                    st.write(analysis.normalized_purpose)
                    st.caption(analysis.transaction_nature)
                else:
                    st.caption("분석 결과 없음")

            with st.container(border=True, key="fx_card_sum_reason"):
                st.markdown("**[사유코드]**")
                if reason_code:
                    st.write(f"{reason_code.code} · {reason_code.name}")
                else:
                    st.caption("확인된 사유코드 없음")

            with st.container(border=True, key="fx_card_sum_swift"):
                st.markdown("**[SWIFT]**")
                if isinstance(swift_result, SwiftLookupResult):
                    st.write("제재 데이터 " + ("⚠️ 등재" if swift_result.is_sanctioned else "정상"))
                    st.caption(f"예상 소요시간 {swift_result.estimated_days or '-'}")
                else:
                    st.caption("SWIFT 조회 결과 없음")

            with st.container(border=True, key="fx_card_sum_docs"):
                st.markdown("**[필요서류]**")
                if required and required.items:
                    for item in required.items:
                        mark = "☑" if item.checked else "☐"
                        st.write(f"{mark} {item.name}")
                else:
                    st.caption("필요서류 정보 없음")

        st.divider()
        st.caption(
            "이 요약은 AI 분석/검색 결과를 포함한 업무 참고 정보입니다. "
            "실제 송금 처리 여부에 대한 최종 판단과 승인은 은행원이 직접 수행합니다."
        )

        sanction_flag = isinstance(swift_result, SwiftLookupResult) and swift_result.is_sanctioned
        docs_incomplete = bool(required and required.items and not all(item.checked for item in required.items))
        needs_ack = sanction_flag or docs_incomplete

        ack = True
        if needs_ack:
            unresolved = []
            if sanction_flag:
                unresolved.append("SWIFT 조회 결과 **제재 데이터 등재 은행**입니다.")
            if docs_incomplete:
                unresolved.append("**필요서류 체크리스트**가 모두 확인되지 않았습니다.")
            st.warning("⚠️ 확인이 필요한 항목이 있습니다.\n\n" + "\n\n".join(f"- {w}" for w in unresolved))
            ack = st.checkbox("위 사항을 확인했으며, 은행원으로서 처리 완료 여부를 최종 판단합니다.")

        c_complete, c_reset = st.columns(2)
        with c_complete:
            complete_clicked = st.button(
                "✅ 처리 완료",
                type="primary",
                use_container_width=True,
                disabled=needs_ack and not ack,
            )
        with c_reset:
            reset_clicked = st.button("🔄 새 거래 시작", use_container_width=True)

    if complete_clicked:
        if st.session_state.db_transaction_id:
            with get_session() as session:
                row = session.get(TransactionORM, st.session_state.db_transaction_id)
                if row is not None:
                    row.status = TransactionStatus.COMPLETED
        st.success("거래 처리가 완료 처리되었습니다.")

    if reset_clicked:
        for key in list(st.session_state.keys()):
            del st.session_state[key]
        st.rerun()
