"""화면 6 - 최종 처리 요약 (섹션 31).

AI 분석/검색 결과는 참고 정보로만 표시하며, 최종 처리 완료는 은행원의
확인을 거쳐 이루어진다.
"""

from __future__ import annotations

import streamlit as st

from database.connection import get_session
from database.models import TransactionRequest as TransactionORM
from database.models import TransactionStatus
from schemas.customer import CustomerProfile
from schemas.swift import SwiftLookupNotFound, SwiftLookupResult
from schemas.transaction import TransactionRequest
from frontend import theme
from frontend.regulation import PROCEDURE_DOCUMENT_NAMES
from services.swift.country_check import country_warnings
from utils.countries import country_label
from utils.labels import CUSTOMER_TYPE_LABELS, RESIDENCE_STATUS_LABELS, label
from utils.logging import get_logger

logger = get_logger(__name__)


def render() -> None:
    customer = st.session_state.customer_profile or CustomerProfile()
    transaction = st.session_state.transaction_request or TransactionRequest()
    analysis = st.session_state.analysis
    # ④ '다음'으로 확정한 사유코드. ④에서 다른 후보를 보고 있으면 아래에서 확인 항목으로 알린다.
    reason_code = st.session_state.confirmed_reason_code
    viewing = st.session_state.get("reason_code_viewing")
    swift_result = st.session_state.swift_result
    required = st.session_state.required_documents

    recipient = transaction.recipient_info
    # 국가 단위 제재·수취 국가와 수취은행 국가 불일치는 ⑤와 같은 기준으로 다시 잡는다.
    country_issues = (
        country_warnings(recipient.recipient_country, swift_result.country_code)
        if isinstance(swift_result, SwiftLookupResult)
        else []
    )

    with st.container(border=True, key="fx_card_summary"):
        theme.section_title("⑥", "외환거래 처리 요약", "전체 거래 정보를 확인한 뒤 최종 처리를 완료하세요.")

        if st.session_state.customer_profile is None or st.session_state.transaction_request is None:
            st.info("아직 확정된 거래정보가 없어 일부 항목이 비어있습니다. 필요하면 ②단계에서 먼저 입력/확정하세요.")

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
                cumulative_added = st.session_state.get("payment_cumulative_added_usd")
                if cumulative_added is not None:
                    st.caption(f"무증빙 · 처리 완료 시 연간 누계 +USD {cumulative_added:,.2f}")

            with st.container(border=True, key="fx_card_sum_recipient"):
                st.markdown("**[수취인]**")
                st.write(recipient.recipient_name or "-")
                st.caption(country_label(recipient.recipient_country))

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
                    st.caption("확정된 사유코드 없음")

            with st.container(border=True, key="fx_card_sum_swift"):
                st.markdown("**[SWIFT]**")
                if isinstance(swift_result, SwiftLookupResult):
                    st.write("제재 데이터 " + ("⚠️ 등재" if swift_result.is_sanctioned else "정상"))
                    if country_issues:
                        st.write("⚠️ 수취 국가 확인 필요")
                    st.caption(f"예상 소요시간 {swift_result.estimated_days or '-'}")
                else:
                    st.caption("SWIFT 조회 결과 없음")

            with st.container(border=True, key="fx_card_sum_docs"):
                st.markdown("**[필요서류]**")
                if required and required.items:
                    for item in required.items:
                        if item.not_applicable_reason:
                            st.write(f"⊘ ~~{item.name}~~")
                            st.caption(f"해당 없음: {item.not_applicable_reason}")
                            continue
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
        swift_not_queried = swift_result is None
        # 등록되지 않은 SWIFT BIC는 확인 체크로도 넘길 수 없다(⑤에서 다시 조회해야 함).
        swift_not_found = isinstance(swift_result, SwiftLookupNotFound)
        # ④의 다음 버튼 조건과 같게 판단한다 - 판정상 참고용인 사유코드 필요서류,
        # '(요구 시)' 조건부 서류, 은행원이 해당 없음으로 처리한 서류는 빼고,
        # 판정이 붙인 취득경위 입증서류는 항상 본다.
        reason_docs_required = st.session_state.get("payment_reason_docs_required", True)
        docs_incomplete = bool(
            required
            and any(
                not item.checked
                and not item.not_applicable_reason
                and not item.is_conditional
                and (reason_docs_required or item.name in PROCEDURE_DOCUMENT_NAMES)
                for item in required.items
            )
        )
        reason_missing = reason_code is None
        reason_changed = reason_code is not None and viewing is not None and viewing.code != reason_code.code
        procedure_blocked = st.session_state.get("payment_procedure_blocked_message")
        needs_ack = (
            sanction_flag or swift_not_queried or swift_not_found or docs_incomplete or reason_missing
            or reason_changed or bool(procedure_blocked) or bool(country_issues)
        )

        ack = True
        if needs_ack:
            unresolved = []
            if sanction_flag:
                unresolved.append("SWIFT 조회 결과 **제재 데이터 등재 은행**입니다.")
            unresolved.extend(country_issues)
            if procedure_blocked:
                unresolved.append(f"**지급절차 판정**: {procedure_blocked}")
            if swift_not_found:
                unresolved.append("**등록되지 않은 SWIFT BIC**입니다. ⑤에서 등록된 BIC로 다시 조회해야 처리를 완료할 수 있습니다.")
            if swift_not_queried:
                unresolved.append("**SWIFT 조회**를 하지 않았습니다.")
            if reason_missing:
                unresolved.append("**사유코드**를 확정하지 않았습니다. ④에서 '다음'을 누르면 보고 있는 사유코드로 확정됩니다.")
            if reason_changed:
                unresolved.append(
                    f"④에서 {viewing.code}를 보고 있지만 **확정된 사유코드는 {reason_code.code}**입니다. "
                    "바꾸려면 ④에서 '다음'을 눌러 다시 확정하세요."
                )
            if docs_incomplete:
                unresolved.append("**필요서류 체크리스트**가 모두 확인되지 않았습니다.")
            st.warning("⚠️ 확인이 필요한 항목이 있습니다.\n\n" + "\n\n".join(f"- {w}" for w in unresolved))
            ack = st.checkbox("위 사항을 확인했으며, 은행원으로서 처리 완료 여부를 최종 판단합니다.")

        # ②단계에서 거래정보를 확정한 적이 없으면 db_transaction_id가 없어
        # DB에 저장할 실제 거래 레코드 자체가 없다 - 이 상태로 "처리 완료"를
        # 눌러봐야 아무것도 저장되지 않으므로(예전엔 이 경우에도 무조건
        # "완료되었습니다" 메시지가 떠서 실제로는 아무 일도 안 일어났는데
        # 완료된 것처럼 보이는 문제가 있었다), 아예 막고 이유를 안내한다.
        no_confirmed_transaction = not st.session_state.db_transaction_id
        if no_confirmed_transaction:
            st.caption("⚠️ 확정된 거래정보가 없어 처리를 완료할 수 없습니다. ②단계에서 거래정보를 먼저 확정하세요.")

        c_complete, c_reset = st.columns(2)
        with c_complete:
            complete_clicked = st.button(
                "✅ 처리 완료",
                type="primary",
                width="stretch",
                disabled=no_confirmed_transaction or swift_not_found or (needs_ack and not ack),
            )
        with c_reset:
            reset_clicked = st.button("🔄 새 거래 시작", width="stretch")

    if complete_clicked:
        saved = False
        if st.session_state.db_transaction_id:
            with get_session() as session:
                row = session.get(TransactionORM, st.session_state.db_transaction_id)
                if row is not None:
                    row.status = TransactionStatus.COMPLETED
                    # 무증빙이면 이번 송금액이 같은 고객의 다음 조회부터 연간 누계에 더해진다.
                    row.cumulative_usd = st.session_state.get("payment_cumulative_added_usd")
                    row.small_amount_exception = bool(st.session_state.get("payment_small_amount_exception"))
                    saved = True
        if saved:
            st.session_state.max_step_reached = max(st.session_state.max_step_reached, 7)
            st.success("거래 처리가 완료 처리되었습니다. 처리 로그에서 확인할 수 있습니다.")
        else:
            st.error("거래정보를 찾지 못해 완료 처리하지 못했습니다. ②단계에서 거래정보를 다시 확정해주세요.")

    if reset_clicked:
        for key in list(st.session_state.keys()):
            del st.session_state[key]
        st.rerun()
