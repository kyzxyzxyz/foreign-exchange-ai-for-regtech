"""화면 4 - 관련 법령 및 필요서류 (섹션 29, 15~18).

RAG 검색 결과는 은행원의 업무 참고 정보이며 법률적 최종 판단이 아니다.
필요서류는 RAG(사유코드 기준)가 안내하되, 실제 서류 확인은 은행원이
직접 수행하고 화면에서 체크한다. 증빙서류 자체는 OCR로 읽지 않는다.
"""

from __future__ import annotations

import streamlit as st

from database.connection import get_session
from database.models import TransactionRequest as TransactionORM
from schemas.analysis import RequiredDocumentItem, RequiredDocumentsResult
from rag.retriever import RagRetriever
from services.reason_code.mapper import build_required_documents_result
from frontend import theme
from utils.logging import get_logger

logger = get_logger(__name__)


@st.cache_resource
def _get_rag_retriever() -> RagRetriever:
    """RagRetriever(Chroma client + Ollama 임베딩 클라이언트 보유)를 프로세스당
    한 번만 만들어 재사용한다 - ui/transaction_analysis.py의
    _get_reason_code_mapper()와 동일한 이유."""

    return RagRetriever()


def render() -> None:
    reason_code = st.session_state.confirmed_reason_code
    analysis = st.session_state.analysis
    transaction = st.session_state.transaction_request

    # 이 화면의 법령 검색/필요서류는 확정된 사유코드를 기준으로 만들어지므로,
    # 사유코드가 없으면(③단계를 건너뛰고 바로 온 경우) 검색 자체를 실행하지
    # 않고 아래에서 빈 상태로 안내만 표시한다.
    if reason_code is not None:
        # regulation_matches/required_documents는 확정된 사유코드 기준으로 만들어진다.
        # 캐시가 비어있는지만 볼 게 아니라, 마지막으로 만들어진 사유코드와 지금
        # 확정된 사유코드가 같은지도 확인해야 한다 - 사이드바로 되돌아가 사유코드를
        # 다른 걸로 다시 선택한 경우, 옛 사유코드 기준 결과가 그대로 남아있으면
        # 안 되기 때문이다.
        stale_cache = st.session_state.get("regulation_matches_for_code") != reason_code.code
        if not st.session_state.regulation_matches or stale_cache:
            query_text = " ".join(
                filter(
                    None,
                    [
                        reason_code.name,
                        reason_code.description,
                        analysis.normalized_purpose if analysis else None,
                        transaction.raw_transaction_purpose if transaction else None,
                    ],
                )
            )
            try:
                retriever = _get_rag_retriever()
                with st.spinner("관련 법령/규정을 검색하는 중입니다..."):
                    st.session_state.regulation_matches = retriever.search(
                        query_text, top_k=3, regulation_tags=reason_code.regulation_tags
                    )
                st.session_state.regulation_matches_for_code = reason_code.code
                st.session_state.regulation_embedding_backend = retriever.embedding_backend
            except Exception:
                logger.exception("법령 RAG 검색 중 예기치 못한 오류")
                st.error("법령/규정 검색 중 오류가 발생했습니다. 새로고침 후 다시 시도해주세요.")

        if st.session_state.required_documents is not None:
            if st.session_state.get("required_documents_for_code") != reason_code.code:
                st.session_state.required_documents = None

    with st.container(border=True, key="fx_card_regulation"):
        theme.section_title("④", "관련 법령 · 필요서류", "RAG 검색 근거와 필요서류를 확인하고, 실제 제출 서류는 직접 대조 후 체크하세요.")

        if reason_code is None:
            st.info("아직 확인된 사유코드가 없습니다. 아래는 빈 상태로 표시되며, ③단계에서 사유코드를 확인하면 관련 법령/필요서류가 채워집니다.")

        col_docs, col_law = st.columns([1.08, 0.92])

        required: RequiredDocumentsResult | None = None
        updated_items: list[RequiredDocumentItem] = []
        all_checked = True

        with col_docs:
            st.markdown("##### 📄 필요서류 (은행원 직접 확인)")

            if reason_code is None:
                st.caption("사유코드를 확인하면 이 사유코드에 필요한 서류 목록이 여기에 표시됩니다.")
            else:
                if st.session_state.required_documents is None:
                    st.session_state.required_documents = build_required_documents_result(reason_code)
                    st.session_state.required_documents_for_code = reason_code.code

                required = st.session_state.required_documents
                st.caption(required.source_note or "")

                for item in required.items:
                    checked = st.checkbox(item.name, value=item.checked, key=f"doc_{item.name}")
                    updated_items.append(RequiredDocumentItem(name=item.name, checked=checked))
                required.items = updated_items

                all_checked = all(item.checked for item in updated_items)
                if updated_items and not all_checked:
                    st.caption("※ 실제 제출된 서류를 은행원이 직접 확인한 후 체크하세요.")

        with col_law:
            st.markdown("##### 📚 관련 법령")
            if reason_code is None:
                st.caption("사유코드를 확인하면 관련 법령 검색 결과가 여기에 표시됩니다.")
            else:
                if st.session_state.get("regulation_embedding_backend") == "hash":
                    st.caption(
                        "⚠️ Ollama 임베딩 연결에 실패해 경량 해시 임베딩으로 검색했습니다 - "
                        "사이드바의 RAG 배지가 'bge-m3 + ChromaDB'로 표시되어도 이 검색 결과의 "
                        "정확도는 낮을 수 있습니다."
                    )
                matches = st.session_state.regulation_matches
                if not matches:
                    st.warning("관련 법령 또는 규정 정보를 찾지 못했습니다. 최신 내부 규정 확인이 필요합니다.")
                else:
                    for idx, m in enumerate(matches):
                        badge = " · 🧪 샘플 데이터" if m.is_sample else ""
                        with st.container(border=True, key=f"fx_card_reg_match_{idx}"):
                            st.markdown(f"**{m.law_name}** {m.article or ''}{badge}")
                            st.write(m.content)
                            page_info = f", p.{m.page_number}" if m.page_number else ""
                            st.caption(f"출처: {m.file_name}{page_info} (유사도 참고값 {m.score:.0%})")
                    if any(m.is_sample for m in matches):
                        st.caption(
                            "🧪 샘플 데이터로 표시된 항목은 실제 국가법령정보센터 PDF가 아닌 시연용 예시입니다. "
                            "실제 업무에는 최신 법령 원문을 확인하세요."
                        )

        st.divider()
        if reason_code is not None and not all_checked:
            st.caption("⚠️ 필요서류를 모두 체크해야 다음 단계로 진행할 수 있습니다.")

        foot_left, foot_right = st.columns([1.08, 0.92])
        with foot_left:
            back_clicked = st.button("이전", type="primary", key="fx_reg_prev")
        with foot_right:
            # 버튼 자체 크기는 그대로 두고(container_width로 늘리지 않고),
            # CSS로 이 버튼의 wrapper만 오른쪽 끝에 붙인다.
            next_clicked = st.button(
                "다음", type="primary", key="fx_reg_next",
                disabled=(reason_code is not None and not all_checked),
            )

    if next_clicked:
        if required is not None:
            st.session_state.required_documents = required
            if st.session_state.db_transaction_id:
                with get_session() as session:
                    row = session.get(TransactionORM, st.session_state.db_transaction_id)
                    if row is not None:
                        row.required_documents_checked = {i.name: i.checked for i in updated_items}
        st.session_state.step = 5
        st.session_state.max_step_reached = max(st.session_state.max_step_reached, 5)
        st.rerun()

    if back_clicked:
        st.session_state.step = 3
        st.rerun()
