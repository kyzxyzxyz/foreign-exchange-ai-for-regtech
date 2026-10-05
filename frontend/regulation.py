"""화면 4 - 사유코드 확정 · 관련 법령 · 필요서류 (섹션 29, 15~18).

RAG 검색 결과는 은행원의 업무 참고 정보이며 법률적 최종 판단이 아니다.
필요서류는 RAG(사유코드 기준)가 안내하되, 실제 서류 확인은 은행원이
직접 수행하고 화면에서 체크한다. 증빙서류 자체는 OCR로 읽지 않는다.
"""

from __future__ import annotations

from decimal import Decimal
import hashlib
import re

import streamlit as st

from database.connection import get_session
from database.models import TransactionRequest as TransactionORM
from schemas.analysis import RequiredDocumentItem, RequiredDocumentsResult
from rag.retriever import RagRetriever
from rag.ver04_pipeline import PIPELINE_VERSION, search_required_documents_v4
from services.fx_rate import convert_to_usd
from services.payment_procedure import ACQUISITION_DOCUMENT, evaluate_payment_procedure
from services.reason_code.applicability import judge_required_documents
from services.reason_code.customer_scope import customer_scope_warning, stored_customer_scope
from services.reason_code.designation import judge_designation
from services.reason_code.document_record import (
    AI_SUGGESTION_REASON,
    MAX_REASON_LENGTH,
    NOT_APPLICABLE_REASONS,
    ai_suggestion_reason,
    cascaded_reason,
    documents_record,
    is_generic_evidence,
)
from services.reason_code.mapper import build_required_documents_result
from frontend import theme
from utils.labels import DESIGNATED_BANK_STATUS_LABELS, label
from utils.logging import get_logger

logger = get_logger(__name__)

PROCEDURE_DOCUMENT_NAMES = {ACQUISITION_DOCUMENT}
_DELETED_MARKER_RE = re.compile(r"<\s*삭\s*제\s*>")
_ORDERED_LIST_MARKER_RE = re.compile(r"^(\s*)(\d{1,3})\.(?=\s|$)")


def _format_law_text_for_display(value: str) -> str:
    """법령 번호와 삭제 표시를 Streamlit Markdown에서도 원문대로 보인다.

    Markdown은 조문 안에서 항마다 다시 시작하는 ``1.`` 목록을 하나의 연속된
    목록으로 바꿔 표시한다. 번호 뒤 점을 escape하고 source line에 hard break를
    주면 UI 구조를 바꾸지 않으면서 원래 호 번호를 그대로 표시할 수 있다.
    PDF 원문에 남아 있는 ``<삭 제>``도 HTML tag로 숨지 않도록 함께 정규화한다.
    """

    lines: list[str] = []
    for raw_line in str(value or "").splitlines():
        line = _DELETED_MARKER_RE.sub("삭제", raw_line)
        line = _ORDERED_LIST_MARKER_RE.sub(r"\1\2\.", line)
        lines.append(line)
    return "  \n".join(lines)


@st.cache_resource(show_spinner="법령 검색 엔진을 준비하는 중입니다...")
def _get_rag_retriever() -> RagRetriever:
    """RagRetriever(Chroma client + Ollama 임베딩 클라이언트 보유)를 프로세스당
    한 번만 만들어 재사용한다 - frontend/transaction_analysis.py의
    _get_reason_code_mapper()와 동일한 이유."""

    return RagRetriever()


def _can_mark_not_applicable(
    item: RequiredDocumentItem, reason_docs_required: bool, procedure_documents: list[str]
) -> bool:
    """체크해야 진행할 수 있는 사유코드 서류만 해당 없음으로 처리할 수 있다.

    제4-2조 지급 증빙서류와 지급 절차 판정이 붙인 서류는 이 거래에 필요하다고 이미 정해진
    서류라 제외한다.
    """

    return (
        reason_docs_required
        and not item.is_conditional
        and item.name not in procedure_documents
        and not is_generic_evidence(item.name)
    )


def ai_suggestion_text(item: RequiredDocumentItem) -> str:
    """AI 제안 문구(배포 화면과 같은 문구). 근거 구절을 원문에서 확인하지 못했으면 그렇다고 적는다."""

    verdict = "이 거래에 해당 없음" if item.ai_suggestion == "not_applicable" else "조건부"
    head = "AI 제안" if item.ai_verified else "AI 제안(근거 미확인)"
    return f"{head}: {verdict}" + (f" — {item.ai_reason}" if item.ai_reason else "")


def _not_applicable_lock_reason(
    item: RequiredDocumentItem, reason_docs_required: bool, procedure_documents: list[str]
) -> str | None:
    """'해당 없음'으로 처리할 수 없는 서류에 그 이유를 적는다(배포 화면과 같은 문구)."""

    if item.name in procedure_documents:
        return "지급절차 판정 기준 서류 · 개별로 뺄 수 없음"
    if not reason_docs_required:
        return None
    if is_generic_evidence(item.name):
        return "제4-2조 공통 증빙 · 필요 없으면 위 지급절차 판정에서 '무증빙' 선택"
    if item.is_conditional:
        return "조건부 · 체크하지 않아도 진행"
    return None


def _not_applicable_reason(prefix: str, item: RequiredDocumentItem) -> str | None:
    """세션에 남은 해당 없음 토글·사유 위젯 값으로 확정된 사유를 돌려준다(없으면 None).

    AI 제안이 붙은 서류는 "AI 제안 확인"을 미리 골라 둔다(사유 위젯이 그려지기 전에도 같은 값).
    """

    name = item.name
    if not st.session_state.get(f"na_{prefix}_{name}"):
        return None
    default = AI_SUGGESTION_REASON if item.ai_suggestion else None
    choice = st.session_state.get(f"na_reason_{prefix}_{name}", default)
    if choice == AI_SUGGESTION_REASON:
        return ai_suggestion_reason(item.ai_reason)
    if choice == NOT_APPLICABLE_REASONS[-1]:
        choice = (st.session_state.get(f"na_text_{prefix}_{name}") or "").strip()
    return choice or None


def _not_applicable_form(prefix: str, item: RequiredDocumentItem) -> str | None:
    name = item.name
    options = ((AI_SUGGESTION_REASON,) if item.ai_suggestion else ()) + NOT_APPLICABLE_REASONS
    st.selectbox(
        "해당 없음 사유",
        options,
        index=0 if item.ai_suggestion else None,
        placeholder="사유 선택",
        key=f"na_reason_{prefix}_{name}",
        label_visibility="collapsed",
    )
    if st.session_state.get(f"na_reason_{prefix}_{name}") == NOT_APPLICABLE_REASONS[-1]:
        st.text_input(
            "해당 없음 사유 입력",
            max_chars=MAX_REASON_LENGTH,
            placeholder="사유 입력",
            key=f"na_text_{prefix}_{name}",
            label_visibility="collapsed",
        )
    reason = _not_applicable_reason(prefix, item)
    if not reason:
        st.caption("⚠️ 해당 없음 사유를 선택하거나 입력해야 다음 단계로 진행할 수 있습니다.")
    return reason


def _render_reason_switch(reason_code) -> None:
    """③ 후보를 바꿔 가며 비교한다. 바꾸면 그 후보 기준으로 다시 그린다(확정은 '다음')."""

    candidates = st.session_state.reason_code_candidates or []
    confirmed = st.session_state.confirmed_reason_code
    with st.container(border=True, key="fx_card_reason_switch"):
        badge = " ✓ 확정" if confirmed is not None and confirmed.code == reason_code.code else ""
        st.caption(f"비교 중인 사유코드{badge}")
        st.markdown(f"**{reason_code.code} · {reason_code.name}** ({reason_code.category})")
        if len(candidates) < 2:
            return
        views = st.session_state.regulation_views
        manual_codes = st.session_state.get("reason_code_manual_codes") or []
        labels = {
            c.reason_code.code: (
                "✓ "
                if c.reason_code.code != reason_code.code
                and any(key.startswith(f"{c.reason_code.code}|") for key in views)
                else ""
            )
            + f"{c.reason_code.code} · {c.reason_code.name}"
            + (" (직접 선택)" if c.reason_code.code in manual_codes else "")
            for c in candidates
        }
        picked = st.pills(
            "다른 후보로 바꿔 보기 · ✓는 이미 본 후보입니다. 아래 '다음'을 누르면 지금 보고 있는 사유코드로 확정됩니다.",
            list(labels),
            format_func=lambda code: labels[code],
            default=reason_code.code,
            key=f"fx_reason_switch_{reason_code.code}",
        )
        if picked and picked != reason_code.code:
            st.session_state.reason_code_viewing = next(
                c.reason_code for c in candidates if c.reason_code.code == picked
            )
            # 사유코드가 바뀌면 ④부터 다시 확인해야 하므로 ⑤·⑥의 완료 표시를 지운다(배포 화면과 같음).
            st.session_state.max_step_reached = min(st.session_state.max_step_reached, 4)
            st.rerun()


def render() -> None:
    # ④에서 비교 중인 사유코드. 이 신청서의 사유코드는 '다음'을 누를 때 이것으로 확정한다.
    reason_code = st.session_state.reason_code_viewing
    analysis = st.session_state.analysis
    transaction = st.session_state.transaction_request
    system_lookup = st.session_state.system_lookup

    # 이 화면의 법령 검색/필요서류는 확정된 사유코드를 기준으로 만들어지므로,
    # 사유코드가 없으면(③단계를 건너뛰고 바로 온 경우) 검색 자체를 실행하지
    # 않고 아래에서 빈 상태로 안내만 표시한다.
    if reason_code is not None:
        retriever = _get_rag_retriever()
        rag_cache_key = "|".join(
            [
                reason_code.code,
                analysis.normalized_purpose if analysis else "",
                analysis.transaction_action if analysis else "",
                transaction.raw_transaction_purpose if transaction else "",
                retriever.index_version,
                PIPELINE_VERSION,
            ]
        )
        # regulation_matches/required_documents는 확정된 사유코드 기준으로 만들어진다.
        # 캐시가 비어있는지만 볼 게 아니라, 마지막으로 만들어진 사유코드와 지금
        # 확정된 사유코드가 같은지도 확인해야 한다 - 사이드바로 되돌아가 사유코드를
        # 다른 걸로 다시 선택한 경우, 옛 사유코드 기준 결과가 그대로 남아있으면
        # 안 되기 때문이다.
        stale_cache = st.session_state.get("regulation_matches_for_code") != rag_cache_key
        saved_view = st.session_state.regulation_views.get(rag_cache_key)
        if stale_cache and saved_view is not None:
            # 이미 본 후보로 돌아오면 다시 검색하지 않고 그때 결과를 그대로 쓴다(체크 상태는 위젯 키로 남음).
            st.session_state.regulation_matches = saved_view["matches"]
            st.session_state.regulation_embedding_backend = saved_view["backend"]
            st.session_state.required_documents = saved_view["required"]
            st.session_state.regulation_matches_for_code = rag_cache_key
            st.session_state.required_documents_for_code = rag_cache_key
            st.session_state.pop("payment_procedure_forced_reason", None)
            stale_cache = False
        if stale_cache:
            # 새 거래문맥 검색이 실패하더라도 이전 사유의 결과가 화면에 남지 않게
            # 먼저 stale 결과를 비운다.
            st.session_state.regulation_matches = []
            st.session_state.rag_required_documents = None
            st.session_state.required_documents = None
            st.session_state.pop("payment_procedure_forced_reason", None)
        if not st.session_state.regulation_matches or stale_cache:
            # ver04(rag/ver04_pipeline.py): 기존 계층형 검색을 1차 후보로 쓰고, 거래 목적·주체·
            # 대상·행위·법적 절차로 조문을 다시 고른 뒤 거래별 서류와 공통 지급증빙을 따로 추출한다.
            # 배포 API(render_api.py)와 같은 함수를 쓴다.
            try:
                with st.spinner("관련 법령/규정을 검색하는 중입니다..."):
                    rag_result = search_required_documents_v4(
                        retriever,
                        reason_code,
                        normalized_purpose=analysis.normalized_purpose if analysis else "",
                        raw_purpose=(transaction.raw_transaction_purpose if transaction else "") or "",
                        transaction_action=analysis.transaction_action if analysis else "",
                        top_k=5,
                    )
                # 1순위 핵심 조문과 필요서류를 뽑은 조문만 보여 준다(배포 화면과 같음).
                st.session_state.regulation_matches = rag_result.evidence_matches
                # 아래 AI 적용 판단에 넘길 추출 결과(ver04가 거래별 서류와 공통 증빙을 합친 것).
                st.session_state.rag_required_documents = rag_result.required_documents
                st.session_state.regulation_matches_for_code = rag_cache_key
                st.session_state.regulation_embedding_backend = retriever.embedding_backend
            except Exception:
                logger.exception("법령 RAG 검색 중 예기치 못한 오류")
                st.session_state.regulation_matches = []
                st.session_state.rag_required_documents = None
                st.session_state.required_documents = None
                st.session_state.regulation_matches_for_code = rag_cache_key
                st.error("법령/규정 검색 중 오류가 발생했습니다. 새로고침 후 다시 시도해주세요.")

        if st.session_state.required_documents is not None:
            if st.session_state.get("required_documents_for_code") != rag_cache_key:
                st.session_state.required_documents = None

    # 아래 "필요서류 체크 = 다음 버튼 게이팅" 조건에 쓰인다. 지급 절차
    # 사유코드 기준 필요서류를 체크해야 하는지는 지급절차 판정이 정한다
    # (reason_documents_required). 무증빙 처리 가능이면 참고용이다. 판정 전(사유코드 없음
    # 등)에는 체크를 요구한다.
    reason_docs_required = True
    # 지급절차 판정이 사유코드 필요서류와 별도로 요구하는 서류(예: 비거주자·외국인거주자가
    # 증빙으로 보낼 때의 취득경위 입증서류). 아래 체크리스트 끝에 붙인다.
    procedure_documents: list[str] = []
    # ⑥ 요약이 배포 화면처럼 "지급절차 판정 불가"를 확인 항목으로 잡도록 남기는 판정 문구.
    procedure_blocked_message: str | None = None
    # 처리 완료 때 거래에 남겨, 무증빙이면 같은 고객의 다음 조회부터 연간 누계에 더한다.
    cumulative_added_usd: Decimal | None = None
    small_amount_exception = False

    with st.container(border=True, key="fx_card_regulation"):
        theme.section_title(
            "④", "사유코드 확정 · 법령 · 필요서류",
            "후보를 바꿔 가며 법령·필요서류를 비교하고, '다음'을 누르면 보고 있는 사유코드로 확정합니다.",
        )
        scope_ok = True
        scope_warning = None
        if reason_code is not None:
            _render_reason_switch(reason_code)
            # 사유코드의 적용 고객(개인 고객용 등)과 고객유형이 어긋나면 안내하고 확인 체크를 받는다(막지 않음, 41.133).
            customer = st.session_state.get("customer_profile")
            scope_warning = customer_scope_warning(
                code=reason_code.code, name=reason_code.name, scope=stored_customer_scope(reason_code.code),
                customer_type=customer.customer_type if customer else None,
            )
            if scope_warning:
                st.warning(scope_warning)
                scope_ok = st.checkbox(
                    "위 사유코드 안내를 확인했으며, 사유코드는 은행원이 최종 판단합니다.",
                    key=f"fx_scope_ack_{reason_code.code}",
                )

        # ②단계 거래정보 확정 시 이미 조회해둔 system_lookup(당행 등록
        # 고객 마스터 또는 미등록 시 해시 Mock)을 그대로 재사용한다 - DB를
        # 다시 조회하지 않는다. 필요서류 판단 시 "이 고객이 이 목적으로
        # 이미 지정거래은행 등록이 돼 있는지" 참고하라는 의도.
        if system_lookup is not None:
            st.markdown("##### 🔎 시스템 조회 정보")
            with st.container(border=True, key="fx_card_reg_lookup"):
                st.caption(
                    "실제 금융결제원/신용정보원/은행 Core DB 연동이 아닌 프로토타입 시연용 "
                    "Mock 데이터입니다(당행 등록 고객 마스터 100건 또는 식별정보 해시 기반). "
                    "실제 신용/제재 조회 결과가 아니므로 업무 판단 근거로 사용하지 마세요."
                )

                # getattr로 읽는 이유는 transaction_analysis.py와 동일 -
                # 세션에 남은 옛 system_lookup 객체가 새 필드를 아직 갖고
                # 있지 않을 수 있어 방어적으로 접근한다.
                is_registered = getattr(system_lookup, "is_registered_customer", False)
                if is_registered:
                    st.caption("✅ 당행 등록 고객입니다.")
                else:
                    st.caption("🆕 당행 등록 고객 마스터에서 조회되지 않는 고객입니다(미등록/신규).")

                accumulated = system_lookup.annual_accumulated_usd
                limit = getattr(system_lookup, "annual_remittance_limit_usd", None)
                remaining = (limit - accumulated) if limit else None

                r1, r2, r3 = st.columns(3)
                r1.metric("연간한도(USD)", f"{limit:,.0f}" if limit else "-")
                processed_usd = getattr(system_lookup, "processed_cumulative_usd", Decimal("0"))
                r2.metric(
                    "연간누계액(USD)",
                    f"{accumulated:,.0f}",
                    help=f"당행에서 올해 무증빙으로 처리 완료한 {processed_usd:,.0f}달러 포함" if processed_usd else None,
                )
                r3.metric("잔여한도액(USD)", f"{remaining:,.0f}" if remaining is not None else "-")
                if remaining is not None and remaining < 0:
                    st.warning("Mock 데이터 기준 연간 송금 한도를 초과했습니다.")
                if processed_usd:
                    st.caption(f"연간누계액에는 당행에서 올해 무증빙으로 처리 완료한 {processed_usd:,.0f}달러가 포함되어 있습니다.")

                bank_status = getattr(system_lookup, "designated_bank_status", "NONE")

                c1, c2, c3, c4 = st.columns(4)
                c1.metric("지정거래은행", label(DESIGNATED_BANK_STATUS_LABELS, bank_status))
                c2.metric("기존지정목적", system_lookup.designated_purpose or "-")
                c3.metric("신용등급", getattr(system_lookup, "credit_rating", None) or "-")
                c4.metric("체납여부", "⚠️ 해당" if system_lookup.is_delinquent_borrower else "해당없음")
                if bank_status == "OTHER":
                    st.warning(
                        "⚠️ 타행이 지정거래은행입니다 - 사후관리 대상 거래(자본거래)나 "
                        "비거주자·외국인거주자의 서류 없는 지급(제4-4조제2항)을 당행에서 처리하려면 "
                        "지정거래외국환은행 변경 절차가 필요합니다."
                    )

        if reason_code is not None:
            st.markdown("##### 📐 지급 절차 판정 (증빙/무증빙)")
            with st.container(border=True, key="fx_card_payment_procedure"):
                st.caption(
                    "외국환거래규정 제4-2조~제4-4조(지급등의 절차 및 예외)와 제10-9조/"
                    "제10-11조(사후관리, 거래외국환은행 지정) 기준 참고 정보입니다. "
                    "최종 처리 가능 여부는 은행원이 확인하세요."
                )
                # 무증빙을 골랐는데 한도를 넘고 건당 5천불도 넘어 증빙 처리로 바뀐 경우,
                # 위젯 값은 그려진 뒤에는 바꿀 수 없어 이유를 남기고 다시 그리면서 증빙으로 바꾼다.
                if st.session_state.pop("payment_procedure_force_documented", False):
                    st.session_state["payment_procedure_is_documented"] = True
                is_documented = st.radio(
                    "이 송금에 대해 지급 사유를 입증하는 증빙서류를 제출/확인받습니까?",
                    options=[True, False],
                    format_func=lambda v: "예 (증빙)" if v else "아니오 (무증빙)",
                    horizontal=True,
                    key="payment_procedure_is_documented",
                )

                # 거래외국환은행 지정 대상일 수 있는지(근거 조문이 제10-11조제1항 어느 호의 조문인지) 원문 참조 관계로 찾는다.
                # 사유코드 구분("자본거래")으로 짐작하지 않는다(해외유학·체재 경비 같은 경상거래도 지정 대상).
                designation_views = st.session_state.setdefault("designation_views", {})
                designation = designation_views.get(rag_cache_key)
                if designation is None:
                    designation = judge_designation(
                        regulation_matches=st.session_state.regulation_matches,
                        article_lookup=_get_rag_retriever().article_text,
                    )
                    designation_views[rag_cache_key] = designation
                bank_status_pp = getattr(system_lookup, "designated_bank_status", "NONE") if system_lookup else "NONE"
                accumulated_usd = system_lookup.annual_accumulated_usd if system_lookup else Decimal("0")
                amount_usd = None
                if transaction is not None and not is_documented:
                    # 무증빙 한도는 미화 기준이라 USD가 아니면 한국은행 ECOS
                    # 매매기준율로 환산한다. 실패하면 은행원이 직접 입력한다.
                    conversion, fx_error = convert_to_usd(
                        transaction.remittance_currency, transaction.remittance_amount
                    )
                    if conversion is not None:
                        amount_usd = conversion.amount_usd
                        if conversion.currency != "USD":
                            st.caption(
                                f"※ {conversion.currency} {conversion.amount:,.2f} → USD {conversion.amount_usd:,.2f} "
                                f"({conversion.source}, {conversion.rate_date} 기준, 참고용)"
                            )
                    else:
                        st.warning(f"미화 자동 환산 실패: {fx_error}")
                    manual_usd = st.number_input(
                        "USD 환산액 직접 입력 (0이면 자동 환산액 사용)",
                        min_value=0.0,
                        step=100.0,
                        value=0.0,
                        key="payment_procedure_manual_usd",
                    )
                    if manual_usd > 0:
                        amount_usd = Decimal(str(manual_usd))

                customer = st.session_state.customer_profile
                residence = customer.residence_status if customer is not None else None
                result = evaluate_payment_procedure(
                    designated_bank_status=bank_status_pp,
                    designation_required=bool(designation.required),
                    designation_basis=designation.basis,
                    designation_notice=designation.notice,
                    is_documented=is_documented,
                    amount_usd=amount_usd,
                    accumulated_usd=accumulated_usd,
                    residence_status=getattr(residence, "value", residence),
                    prior_small_exception_count=getattr(system_lookup, "small_amount_exception_count", 0) if system_lookup else 0,
                )

                if result.forced_documented_reason and not is_documented:
                    st.session_state["payment_procedure_force_documented"] = True
                    st.session_state["payment_procedure_forced_reason"] = result.forced_documented_reason
                    st.rerun()
                forced_reason = st.session_state.get("payment_procedure_forced_reason")
                if forced_reason and is_documented:
                    st.warning(f"⚠️ {forced_reason}")
                if result.can_proceed_as_selected:
                    st.success(f"✅ {result.message}")
                else:
                    st.warning(f"⚠️ {result.message}")
                if result.notice:
                    st.warning(f"⚠️ {result.notice}")
                procedure_documents = list(result.additional_documents)
                reason_docs_required = result.reason_documents_required
                procedure_blocked_message = None if result.can_proceed_as_selected else result.message
                cumulative_added_usd = result.cumulative_added_usd
                small_amount_exception = result.small_amount_exception
                if cumulative_added_usd is not None:
                    st.caption(f"처리를 완료하면 이 송금액(USD {cumulative_added_usd:,.2f})이 연간 누계액에 더해집니다.")
                st.caption(f"근거: {result.citation}.")
                if designation.required:
                    st.caption(
                        f"거래외국환은행 지정 대상일 수 있음 · {designation.basis}"
                        + (f" — {designation.reason}" if designation.reason else "")
                    )

                with st.expander("📖 관련 조문 원문 확인 (RAG 검색)", expanded=False):
                    citation_key = "|".join(result.citation_articles)
                    if (
                        st.session_state.payment_procedure_citations is None
                        or st.session_state.get("payment_procedure_citations_for_articles")
                        != citation_key
                    ):
                        try:
                            retriever = _get_rag_retriever()
                            st.session_state.payment_procedure_citations = retriever.get_articles(
                                result.citation_articles
                            )
                            st.session_state.payment_procedure_citations_for_articles = citation_key
                        except Exception:
                            logger.exception("지급 절차 근거 조문 RAG 검색 중 예기치 못한 오류")
                            st.session_state.payment_procedure_citations = []
                            st.error("근거 조문 검색 중 오류가 발생했습니다.")

                    proc_matches = st.session_state.payment_procedure_citations
                    if not proc_matches:
                        rag_source = _get_rag_retriever().source
                        if rag_source == "sample":
                            message = (
                                "샘플 규정(Mock)에는 이 조문들이 포함되어 있지 않습니다. "
                                "법령 API나 PDF 원문으로 색인하면 확인할 수 있습니다."
                            )
                        elif rag_source == "api":
                            message = (
                                "API 원문 색인에서 해당 조문을 찾지 못했습니다. API 동기화 및 "
                                "조문 단위 색인 로그를 확인해주세요."
                            )
                        else:
                            message = "PDF 원문 색인에서 해당 조문을 찾지 못했습니다."
                        st.caption(f"관련 조문을 찾지 못했습니다. {message}")
                    else:
                        for m in proc_matches:
                            badge = " · 샘플 데이터" if m.is_sample else ""
                            st.markdown(f"**{m.law_name} {m.article or ''}{badge}**")
                            st.write(_format_law_text_for_display(m.content))
                            page_info = f", p.{m.page_number}" if m.page_number else ""
                            st.caption(f"출처: {m.file_name}{page_info}")
                            st.divider()

        if reason_code is None:
            st.info("아직 비교할 사유코드가 없습니다. ③에서 분석을 마치고 사유코드 후보를 고르면 관련 법령/필요서류가 채워집니다.")

        col_docs, col_law = st.columns([1.08, 0.92])

        required: RequiredDocumentsResult | None = None
        updated_items: list[RequiredDocumentItem] = []
        all_checked = True
        pending_docs: list[RequiredDocumentItem] = []

        with col_docs:
            st.markdown("##### 📄 필요서류 (은행원 직접 확인)")

            if reason_code is None:
                st.caption("③에서 사유코드 후보를 고르면 이 사유코드에 필요한 서류 목록이 여기에 표시됩니다.")
            else:
                if not reason_docs_required:
                    st.caption(
                        "ℹ️ 위 지급 절차 판정에서 무증빙으로 처리 가능한 거래입니다(제4-3조, "
                        "비거주자·외국인거주자는 제4-4조). 아래 체크는 참고용이며 전부 체크하지 "
                        "않아도 다음 단계로 진행할 수 있습니다."
                    )

                if st.session_state.required_documents is None:
                    # UI는 그대로 유지하되, 체크박스 데이터는 우선 RAG로 검색된
                    # 관련 법령 원문에서만 추출한다. 예시 정답 목록은 사용하지 않는다.
                    # 원문에서 찾은 서류 후보가 이 거래에 해당하는지 LLM이 후보 안에서만 판단한다.
                    extracted = st.session_state.get("rag_required_documents")
                    if extracted is None or st.session_state.get("regulation_matches_for_code") != rag_cache_key:
                        # 검색 실패 등으로 ver04 결과가 없으면 검색된 조문에서 바로 추출한다.
                        extracted = build_required_documents_result(
                            reason_code,
                            regulation_matches=st.session_state.regulation_matches,
                        )
                    st.session_state.required_documents = judge_required_documents(
                        extracted,
                        reason_code=reason_code,
                        regulation_matches=st.session_state.regulation_matches,
                        analysis=analysis.model_dump() if analysis else None,
                        article_lookup=_get_rag_retriever().article_text,
                    )
                    st.session_state.required_documents_for_code = rag_cache_key
                    st.session_state.regulation_views[rag_cache_key] = {
                        "matches": st.session_state.regulation_matches,
                        "backend": st.session_state.get("regulation_embedding_backend"),
                        "required": st.session_state.required_documents,
                    }

                required = st.session_state.required_documents
                st.caption(required.source_note or "")
                if required.judge_notice:
                    st.warning(required.judge_notice)
                elif required.judged_by:
                    st.caption(
                        f"적용 판단: {required.judged_by} · 법령 원문에서 찾은 서류를 모두 보여 주고, 해당 없음·조건부로 "
                        "보이는 서류에는 AI 제안을 붙였습니다. 제안과 근거를 확인해 '해당 없음'으로 처리하세요."
                    )

                # 체크박스 상태는 key로 세션에 남는다. 거래·사유코드·검색 조건이 바뀌면
                # 이전 체크가 그대로 보이지 않도록 key에 그 조합을 넣는다.
                doc_key_prefix = hashlib.sha1(
                    f"{st.session_state.db_transaction_id}|{rag_cache_key}".encode("utf-8")
                ).hexdigest()[:12]
                # 판정이 요구하는 서류는 판정에 따라 달라지므로, 저장된 목록에서 빼고 지금
                # 판정 기준으로 다시 붙인다.
                # '(요구 시)' 조건부 서류는 선택 사항이라 판정이 붙인 필수 서류보다도 뒤, 맨 끝에 둔다.
                base_items = [
                    item for item in required.items if item.name not in PROCEDURE_DOCUMENT_NAMES
                ]
                display_items = (
                    [item for item in base_items if not item.is_conditional]
                    + [
                        RequiredDocumentItem(
                            name=name, source_article="제4-4조", source_law_name="외국환거래규정"
                        )
                        for name in procedure_documents
                    ]
                    + [item for item in base_items if item.is_conditional]
                )
                # 첨부서류는 신고서의 해당 없음을 따르므로, 신고서 위젯이 아래에 그려지더라도
                # 그 값을 먼저 읽을 수 있게 처리한다.
                na_reasons = {
                    item.name: _not_applicable_reason(doc_key_prefix, item)
                    for item in display_items
                    if _can_mark_not_applicable(item, reason_docs_required, procedure_documents)
                }
                for item in display_items:
                    label_text = ("[신고 의무] " if item.item_type == "report_duty" else "") + item.name
                    parent_reason = na_reasons.get(item.attachment_of or "")
                    if parent_reason:
                        reason = cascaded_reason(item.attachment_of, parent_reason)
                        st.checkbox(f"~~{label_text}~~", value=False, disabled=True,
                                    key=f"doc_na_child_{doc_key_prefix}_{item.name}")
                        st.caption(f"⊘ 해당 없음: {reason}")
                        updated_items.append(
                            item.model_copy(update={"checked": False, "not_applicable_reason": reason})
                        )
                        continue
                    eligible = item.name in na_reasons
                    if eligible:
                        box_col, na_col = st.columns([0.74, 0.26], vertical_alignment="center")
                    else:
                        box_col, na_col = st.container(), None
                    na_on = na_col is not None and na_col.toggle("해당 없음", key=f"na_{doc_key_prefix}_{item.name}")
                    with box_col:
                        checked = st.checkbox(
                            f"~~{label_text}~~" if na_on else label_text,
                            value=item.checked,
                            key=f"doc_{doc_key_prefix}_{item.name}",
                            help=item.applicability_note,
                            disabled=na_on,
                        )
                    reason = None
                    lock_reason = (
                        None if eligible
                        else _not_applicable_lock_reason(item, reason_docs_required, procedure_documents)
                    )
                    if lock_reason:
                        st.caption(f"🔒 {lock_reason}")
                    if na_on:
                        reason = _not_applicable_form(doc_key_prefix, item)
                    elif item.ai_suggestion:
                        st.caption(f"🤖 {ai_suggestion_text(item)}")
                    updated_items.append(
                        item.model_copy(
                            update={"checked": checked and not na_on, "not_applicable_reason": reason}
                        )
                    )
                required.items = updated_items

                # '(요구 시)' 조건부 서류와 참고용 서류는 체크하지 않아도 다음 단계 진행을
                # 막지 않는다. 판정이 붙인 서류(취득경위 입증서류)는 항상 체크해야 한다.
                # 은행원이 사유를 남기고 해당 없음으로 처리한 서류도 진행을 막지 않는다.
                pending_docs = [
                    item
                    for item in updated_items
                    if not (
                        item.checked
                        or bool(item.not_applicable_reason)
                        or item.is_conditional
                        or not (reason_docs_required or item.name in PROCEDURE_DOCUMENT_NAMES)
                    )
                ]
                all_checked = not pending_docs
                if updated_items and not all_checked:
                    st.caption("※ 실제 제출된 서류를 은행원이 직접 확인한 후 체크하세요.")

        with col_law:
            st.markdown("##### 📚 관련 법령")
            if reason_code is None:
                st.caption("③에서 사유코드 후보를 고르면 관련 법령 검색 결과가 여기에 표시됩니다.")
            else:
                if st.session_state.get("regulation_embedding_backend") == "hash":
                    st.caption(
                        "⚠️ 임베딩(Cloudflare·로컬 Ollama)을 쓸 수 없어 경량 해시 임베딩(Mock)으로 "
                        "검색했습니다 - 이 검색 결과의 정확도는 낮을 수 있습니다."
                    )
                # 상단 expander는 송금 처리 판정 조문을 별도로 보여준다. 이 영역에는
                # 실제 필요서류 항목의 source_article로 채택된 조문만 표시해 두 근거가
                # 섞이지 않게 한다.
                source_citations = {
                    (
                        re.sub(r"\s+", "", item.source_law_name or ""),
                        re.sub(r"\s+", "", item.source_article or ""),
                    )
                    for item in (required.items if required is not None else [])
                    if item.source_article
                }
                matches = [
                    match
                    for match in st.session_state.regulation_matches
                    if (
                        re.sub(r"\s+", "", match.law_name or ""),
                        re.sub(r"\s+", "", match.article or ""),
                    ) in source_citations
                ]
                if not matches:
                    st.warning("필요서류 산출에 직접 사용된 법령 근거를 찾지 못했습니다. 최신 원문을 확인해주세요.")
                else:
                    for idx, m in enumerate(matches):
                        badge = " · 샘플 데이터" if m.is_sample else ""
                        with st.expander(f"{m.law_name} {m.article or ''}{badge}", expanded=False):
                            st.write(_format_law_text_for_display(m.content))
                            page_info = f", p.{m.page_number}" if m.page_number else ""
                            st.caption(f"출처: {m.file_name}{page_info}")
                    if any(m.is_sample for m in matches):
                        st.caption(
                            "샘플 데이터로 표시된 항목은 실제 국가법령정보센터 PDF가 아닌 시연용 예시입니다. "
                            "실제 업무에는 최신 법령 원문을 확인하세요."
                        )

        # 체크해야 할 서류가 무엇인지는 위 all_checked가 판정 결과 기준으로 계산한다.
        require_doc_check = reason_code is not None

        st.divider()
        if reason_code is None:
            st.caption("⚠️ ③에서 분석을 마치고 사유코드 후보를 고르세요.")
        elif not scope_ok:
            st.caption("⚠️ 사유코드 안내 확인 체크 후 진행할 수 있습니다.")
        elif require_doc_check and not all_checked:
            # 무엇을 해야 넘어갈 수 있는지 남은 건수와 함께 알려 준다(배포 화면과 같음).
            if any(
                _can_mark_not_applicable(item, reason_docs_required, procedure_documents)
                for item in pending_docs
            ):
                st.caption(f"⚠️ 필요서류 {len(pending_docs)}건을 체크하거나 해당 없음으로 처리하세요.")
            else:
                st.caption(f"⚠️ 필요서류 {len(pending_docs)}건을 확인해 체크하세요.")

        foot_left, foot_right = st.columns([1.08, 0.92])
        with foot_left:
            back_clicked = st.button("이전", type="primary", key="fx_reg_prev")
        with foot_right:
            # 버튼 자체 크기는 그대로 두고(container_width로 늘리지 않고),
            # CSS로 이 버튼의 wrapper만 오른쪽 끝에 붙인다.
            next_clicked = st.button(
                "다음", type="primary", key="fx_reg_next",
                disabled=reason_code is None or not all_checked or not scope_ok,
            )

    if next_clicked:
        # ⑥ 요약 화면이 ④와 같은 기준으로 판단하도록 사유코드 필요서류가 필수였는지
        # 남긴다(라디오 위젯 값은 화면을 벗어나면 지워진다).
        st.session_state.payment_reason_docs_required = reason_docs_required
        st.session_state.payment_procedure_blocked_message = procedure_blocked_message
        st.session_state.payment_cumulative_added_usd = cumulative_added_usd
        st.session_state.payment_small_amount_exception = small_amount_exception
        st.session_state.reason_scope_warning = scope_warning
        # 지금 보고 있는 사유코드를 이 신청서의 사유코드로 확정하고, 그 기준의 필요서류 확인 내역을 함께 저장한다.
        st.session_state.confirmed_reason_code = reason_code
        if st.session_state.db_transaction_id:
            with get_session() as session:
                row = session.get(TransactionORM, st.session_state.db_transaction_id)
                if row is not None:
                    row.confirmed_reason_code = reason_code.code
                    row.reason_code_manual = reason_code.code in (st.session_state.get("reason_code_manual_codes") or [])
                    if required is not None:
                        row.required_documents_checked = documents_record(
                            {i.name: i.checked for i in updated_items if not i.not_applicable_reason},
                            {i.name: i.not_applicable_reason for i in updated_items if i.not_applicable_reason},
                        )
        if required is not None:
            st.session_state.required_documents = required
        st.session_state.step = 5
        st.session_state.max_step_reached = max(st.session_state.max_step_reached, 5)
        st.rerun()

    if back_clicked:
        st.session_state.step = 3
        st.rerun()
