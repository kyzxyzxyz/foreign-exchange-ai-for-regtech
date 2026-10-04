"""화면 3 - 거래 문맥 분석 / 사유코드 (섹션 28, 11~14)."""

from __future__ import annotations

import streamlit as st

from database.connection import get_session
from schemas.customer import CustomerProfile
from schemas.reason_code import ReasonCodeCandidate
from schemas.transaction import TransactionRequest
from schemas.analysis import TransactionAnalysisInput
from services.llm import get_llm_service
from services.llm.base import LLMServiceError
from services.reason_code.mapper import ReasonCodeMapper, _load_active_reason_codes, _to_schema
from frontend import theme
from utils.countries import country_label
from utils.logging import get_logger

logger = get_logger(__name__)


@st.cache_resource(show_spinner="사유코드 검색 엔진을 준비하는 중입니다...")
def _get_reason_code_mapper() -> ReasonCodeMapper:
    """ReasonCodeMapper(Chroma client + Ollama 임베딩 클라이언트 보유)를 프로세스당
    한 번만 만들어 재사용한다. 이게 없으면 "AI 거래 문맥 분석 시작"을 누를 때마다
    디스크의 Vector 인덱스를 다시 읽고 Ollama 연결까지 재확인해 불필요하게 느려진다."""

    return ReasonCodeMapper()


def _run_analysis() -> None:
    transaction = st.session_state.transaction_request or TransactionRequest()
    customer = st.session_state.customer_profile or CustomerProfile()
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
    # 후보가 새로 나오므로 ④에서 비교·확정하던 사유코드와 후보별 검색 결과를 비운다.
    st.session_state.reason_code_viewing = None
    st.session_state.confirmed_reason_code = None
    st.session_state.regulation_views = {}
    st.session_state.designation_views = {}
    st.session_state.reason_code_manual_codes = []

    query_text = " ".join(
        filter(
            None,
            [analysis.normalized_purpose, transaction.raw_transaction_purpose, *analysis.important_facts],
        )
    )
    try:
        mapper = _get_reason_code_mapper()
        st.session_state.reason_code_candidates = mapper.search(query_text, top_k=5)
        st.session_state.reason_code_embedding_backend = mapper.embedding_backend
    except Exception:
        logger.exception("사유코드 Vector Search 중 예기치 못한 오류")
        st.error("사유코드 검색 중 오류가 발생했습니다. 잠시 후 다시 시도해주세요.")
        return


def candidate_label(candidate: ReasonCodeCandidate) -> str:
    """후보 표시 이름. 유사도 숫자나 순위는 붙이지 않고, 직접 찾아 고른 사유코드에만 "(직접 선택)"을 붙인다."""

    label = f"{candidate.reason_code.code} · {candidate.reason_code.name}"
    if candidate.reason_code.code in (st.session_state.get("reason_code_manual_codes") or []):
        label += " (직접 선택)"
    return label


def _render_direct_search(candidates: list[ReasonCodeCandidate]) -> None:
    """③ 검색 후보(상위 5개)에 맞는 사유코드가 없으면 사유코드 마스터에서 직접 찾아 고른다.

    고른 사유코드는 후보 끝에 "직접 선택"으로 붙어 ④에서 같은 방식으로 비교·확정되고, 처리 로그에
    "직접 선택"으로 남는다(배포 화면과 같음).
    """

    with get_session() as session:
        reason_codes = sorted((_to_schema(rc) for rc in _load_active_reason_codes(session)), key=lambda rc: rc.code)
    by_code = {rc.code: rc for rc in reason_codes}
    picked = st.selectbox(
        "목록에 없는 사유코드 직접 찾기",
        list(by_code),
        index=None,
        format_func=lambda code: f"{code} · {by_code[code].name} ({by_code[code].category})",
        placeholder="코드나 이름을 입력해 찾으세요 (예: FX-0021, 유학)",
        key="fx_reason_direct_search",
    )
    if picked is None:
        return
    reason_code = by_code[picked]
    if not any(c.reason_code.code == picked for c in candidates):
        st.session_state.reason_code_candidates = [
            *candidates, ReasonCodeCandidate(reason_code=reason_code, score=0.0, matched_keywords=[])
        ]
        st.session_state.reason_code_manual_codes = [*(st.session_state.reason_code_manual_codes or []), picked]
    # 고르면 배포 화면처럼 바로 ④에서 그 사유코드의 법령·필요서류를 비교한다.
    st.session_state.reason_code_viewing = next(
        c.reason_code for c in st.session_state.reason_code_candidates if c.reason_code.code == picked
    )
    del st.session_state["fx_reason_direct_search"]
    st.session_state.step = 4
    st.session_state.max_step_reached = max(st.session_state.max_step_reached, 4)
    st.rerun()


def render() -> None:
    transaction = st.session_state.transaction_request or TransactionRequest()

    with st.container(border=True, key="fx_card_analysis"):
        theme.section_title("③", "거래 문맥 분석 / 사유코드 후보", "AI가 송금 목적을 구조화하고 사유코드 후보를 보여 줍니다. 사유코드는 ④에서 비교한 뒤 확정합니다.")

        # 분석할 송금 목적이 있어야 '분석 시작'을 켠다(배포 화면과 같음).
        if st.session_state.transaction_request is None:
            analyze_blocked = "②에서 거래정보를 확정해야 분석할 수 있습니다."
        elif not (transaction.raw_transaction_purpose or "").strip():
            analyze_blocked = "송금 목적이 비어 있습니다. ②에서 송금 목적을 입력하세요."
        else:
            analyze_blocked = None

        recipient = transaction.recipient_info
        amount_display = (
            f"{transaction.remittance_currency or ''} {transaction.remittance_amount or ''}".strip()
            if transaction.remittance_currency or transaction.remittance_amount
            else "-"
        )
        c1, c2, c3 = st.columns(3)
        c1.metric("송금금액", amount_display)
        c2.metric("수취국가", country_label(recipient.recipient_country))
        c3.metric("수취은행", recipient.beneficiary_bank_name or "-")
        st.text_area("송금 목적", value=transaction.raw_transaction_purpose or "", height=70, disabled=True)

        # 시스템 조회 정보(신용등급/한도 등)는 ④ 법령·필요서류 화면에서만
        # 보여준다 - 같은 내용을 두 화면에 중복 표시하지 않는다.

        st.divider()

        if analyze_blocked:
            st.caption(f"⚠️ {analyze_blocked}")
        if st.button("분석 시작", type="primary", disabled=bool(analyze_blocked)):
            with st.spinner("AI가 거래 목적을 분석하는 중입니다..."):
                _run_analysis()

        analysis = st.session_state.analysis
        if analysis is None:
            st.info("AI 분석을 실행하면 거래 유형과 사유코드 후보를 확인할 수 있습니다.")
            return

        st.markdown(f"##### 🤖 {analysis.engine or 'AI'} 분석 결과")
        if analysis.fallback_notice:
            st.warning(analysis.fallback_notice.removeprefix("⚠️ "), icon="⚠️")
        a1, a2, a3, a4 = st.columns(4)
        a1.metric("거래 유형", analysis.transaction_category)
        a2.metric("거래 행위", analysis.transaction_action)
        a3.metric("거래 성격", analysis.transaction_nature)
        a4.metric("정규화 거래 목적", analysis.normalized_purpose)
        if analysis.important_facts:
            st.caption("핵심 키워드: " + ", ".join(analysis.important_facts))
        st.caption("※ 이 분석 결과는 참고 정보이며 법률적 최종 판단이 아닙니다.")

        st.markdown("##### 📋 추천 사유코드 (은행원 확인 필요)")
        if st.session_state.get("reason_code_embedding_backend") == "hash":
            st.caption(
                "⚠️ 임베딩(Cloudflare·로컬 Ollama)을 쓸 수 없어 경량 해시 임베딩(Mock)으로 "
                "검색했습니다 - 이 검색 결과의 정확도는 낮을 수 있습니다."
            )
        candidates = st.session_state.reason_code_candidates
        if not candidates:
            st.warning("일치하는 사유코드 후보를 찾지 못했습니다. 아래 '직접 찾기'에서 사유코드를 고르세요.")
            _render_direct_search(candidates)
            return

        # 유사도 숫자나 순위는 보여 주지 않는다(코사인 유사도는 정답 확률이 아니라 0.6~0.8에 몰려 오해를 산다).
        options = [candidate_label(c) for c in candidates]
        # ③은 후보를 보여 주기만 한다. 사유코드는 ④에서 법령·필요서류를 비교한 뒤 '다음'으로 확정한다.
        viewing = st.session_state.get("reason_code_viewing")
        codes = [c.reason_code.code for c in candidates]
        selected_idx = st.radio(
            "④에서 먼저 볼 사유코드 후보 (④에서 다른 후보로 바꿔 비교할 수 있습니다)",
            options=range(len(options)),
            format_func=lambda i: options[i],
            index=codes.index(viewing.code) if viewing is not None and viewing.code in codes else 0,
        )
        selected = candidates[selected_idx]
        with st.container(border=True, key="fx_card_analysis_selected"):
            st.write(f"**{selected.reason_code.code} · {selected.reason_code.name}**  ({selected.reason_code.category})")
            st.caption(selected.reason_code.description)
            if selected.reason_code.code in (st.session_state.get("reason_code_manual_codes") or []):
                st.caption("검색 후보에 없어 직접 찾아 고른 사유코드입니다.")
            elif selected.matched_keywords:
                st.caption("일치 키워드: " + " / ".join(selected.matched_keywords))

        _render_direct_search(candidates)

        st.caption("사유코드는 ④에서 법령·필요서류를 비교한 뒤 '다음'을 누르면 확정됩니다.")
        next_clicked = st.button("다음", type="primary")

    if next_clicked:
        st.session_state.reason_code_viewing = selected.reason_code
        st.session_state.step = 4
        st.session_state.max_step_reached = max(st.session_state.max_step_reached, 4)
        st.rerun()
