"""ver04 거래 구조 중심 RAG 선별 파이프라인.

기존 계층형 검색을 1차 후보 생성기로 유지하면서, 사유코드와 실제 거래
문맥을 목적·주체·대상·행위·자산/권리·법적 절차로 나누어 Parent 조문을
재검증한다. 고객이 은행/관계기관에 내는 서류와 은행이 감독기관에 보고하는
의무를 구분하고, 거래별 구체서류와 공통 지급증빙은 별도로 추출한 뒤 병합한다.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Sequence

from rag.retriever import RagRetriever, build_required_document_query
from rag.structured_selector import (
    RankedArticle,
    TransactionProfile,
    build_transaction_profile,
    merge_vector_scores,
    parent_candidates,
    rerank_candidates,
)
from schemas.analysis import RegulationMatch, RequiredDocumentsResult
from schemas.reason_code import ReasonCode
from services.reason_code.mapper import (
    build_required_documents_result,
    merge_required_documents_results,
)


PIPELINE_VERSION = "ver04_structured_multi_axis_v1"


@dataclass(frozen=True)
class Ver04SearchResult:
    matches: list[RegulationMatch]
    required_documents: RequiredDocumentsResult
    selection_decision: str

    @property
    def evidence_matches(self) -> list[RegulationMatch]:
        """화면·AI 적용 판단에 넘길 조문: 1순위 핵심 조문과 필요서류를 뽑은 조문만.

        ``matches``는 재선별 상위 후보라 거래와 약하게만 관련된 조문도 채워진다. 화면에는
        빈 칸 채우기식 조문을 보여 주지 않는다는 기존 원칙(rag/retriever.py)을 따른다.
        """

        cited = {
            _article_key(item.source_law_name, item.source_article)
            for item in self.required_documents.items
            if item.source_article
        }
        return [
            match
            for index, match in enumerate(self.matches)
            if index == 0 or _article_key(match.law_name, match.article) in cited
        ]


def _compact(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def _normalize_law(value: Any) -> str:
    compact = _compact(value)
    if "외국환거래규정" in compact:
        return "외국환거래규정"
    if "외국환거래법시행령" in compact:
        return "외국환거래법시행령"
    if "외국환거래법" in compact:
        return "외국환거래법"
    return str(value or "").strip()


def _normalize_article(value: Any) -> str:
    match = re.search(r"제\s*\d+(?:-\d+)?\s*조(?:의\s*\d+)?", str(value or ""))
    return re.sub(r"\s+", "", match.group(0)) if match else ""


def _article_key(law_name: Any, article: Any) -> tuple[str, str]:
    return _normalize_law(law_name), _normalize_article(article)


def _same_article(item: Any, law_name: Any, article: Any) -> bool:
    return _article_key(getattr(item, "law_name", ""), getattr(item, "article", "")) == (
        _article_key(law_name, article)
    )


def _append_unique_match(
    target: list[RegulationMatch],
    seen: set[tuple[str, str]],
    item: RankedArticle,
) -> None:
    key = _article_key(item.law_name, item.article)
    if not all(key) or key in seen:
        return
    seen.add(key)
    target.append(item.as_regulation_match())


def _document_candidate_groups(
    ranked_all: Sequence[RankedArticle],
    selected: RankedArticle | None,
    query_profile: TransactionProfile,
    *,
    max_specific: int = 16,
    max_general: int = 8,
) -> tuple[list[RegulationMatch], list[RegulationMatch]]:
    """거래별 조문과 공통 지급증빙 조문을 분리해 추출 후보를 만든다."""

    specific: list[RegulationMatch] = []
    general: list[RegulationMatch] = []
    seen_specific: set[tuple[str, str]] = set()
    seen_general: set[tuple[str, str]] = set()
    closing_actions = {"sell", "recover", "repay", "liquidate"}
    query_actions = set(query_profile.actions)
    query_procedures = set(query_profile.procedures)
    stage_sensitive = bool(query_actions & closing_actions) or (
        "post_management" in query_procedures
    )

    if stage_sensitive:
        ordered = sorted(
            ranked_all,
            key=lambda item: (
                getattr(item.breakdown, "legal_procedure", 0.0),
                getattr(item.breakdown, "action", 0.0),
                item.score,
            ),
            reverse=True,
        )
    else:
        ordered = ([selected] if selected is not None else []) + [
            item for item in ranked_all if item is not selected
        ]
    selected_key = (
        _article_key(selected.law_name, selected.article)
        if selected is not None
        else ("", "")
    )

    def stage_compatible(item: RankedArticle) -> bool:
        breakdown = item.breakdown
        if breakdown is None or breakdown.conflicts:
            return False
        if query_actions & closing_actions and breakdown.action <= 0:
            return False
        if "post_management" in query_procedures and breakdown.legal_procedure <= 0:
            return False
        return True

    for item in ordered:
        if item is None or item.role == "bank_reporting" or item.breakdown is None:
            continue
        key = _article_key(item.law_name, item.article)
        is_selected = key == selected_key and all(key)

        if item.role == "general_payment":
            if (
                item.breakdown.actor_recipient > 0
                and item.breakdown.document_evidence > 0
            ):
                _append_unique_match(general, seen_general, item)
            continue

        if is_selected and stage_compatible(item):
            _append_unique_match(specific, seen_specific, item)
            continue
        if not stage_compatible(item):
            continue
        if (
            query_profile.primary_domain != "unknown"
            and item.primary_domain
            not in {query_profile.primary_domain, "unknown"}
        ):
            continue
        if (
            item.breakdown.purpose >= 0.5
            and item.breakdown.actor_recipient > 0
            and item.breakdown.document_evidence > 0
            and item.role == "customer_document"
        ):
            _append_unique_match(specific, seen_specific, item)

        if len(specific) >= max_specific and len(general) >= max_general:
            break

    return specific[:max_specific], general[:max_general]


def _select_top_article(
    ranked_all: Sequence[RankedArticle],
    query_profile: TransactionProfile,
    legacy_law: str | None,
    legacy_article: str | None,
) -> tuple[RankedArticle | None, RankedArticle | None, bool, str]:
    structured_top = ranked_all[0] if ranked_all else None
    if query_profile.primary_domain != "unknown":
        primary_candidates = [
            item
            for item in ranked_all
            if item.primary_domain == query_profile.primary_domain
        ]
        action_compatible = [
            item
            for item in primary_candidates
            if item.breakdown is not None
            and not item.breakdown.conflicts
            and (not query_profile.actions or item.breakdown.action > 0)
            and (not query_profile.objects or item.breakdown.object_asset > 0)
        ]
        primary_match = next(iter(action_compatible or primary_candidates), None)
        if (
            primary_match is not None
            and structured_top is not None
            and primary_match.score >= structured_top.score - 0.18
        ):
            structured_top = primary_match

    legacy_candidate = next(
        (
            item
            for item in ranked_all
            if _same_article(item, legacy_law, legacy_article)
        ),
        None,
    )
    selected = legacy_candidate or structured_top
    decision = "legacy_preserved"
    if structured_top is not None and legacy_candidate is None:
        return structured_top, None, True, "structured_only"
    if structured_top is None or legacy_candidate is None:
        return selected, legacy_candidate, False, decision

    margin = structured_top.score - legacy_candidate.score
    hard_conflict = bool(
        legacy_candidate.breakdown and legacy_candidate.breakdown.conflicts
    )
    weak_action_match = bool(
        query_profile.actions
        and legacy_candidate.breakdown is not None
        and structured_top.breakdown is not None
        and not structured_top.breakdown.conflicts
        and legacy_candidate.breakdown.action < 0.50
        and structured_top.breakdown.action
        >= max(0.50, legacy_candidate.breakdown.action + 0.25)
    )
    specialized_domains = {
        "securities", "derivatives", "loan", "guarantee", "fdi", "branch"
    }
    query_is_specialized = query_profile.primary_domain in specialized_domains
    legacy_domain_mismatch = legacy_candidate.primary_domain not in {
        query_profile.primary_domain,
        "unknown",
    }
    if legacy_candidate.role == "bank_reporting":
        selected = structured_top
        decision = "institution_reporting_rejected"
    elif (
        query_profile.primary_domain in {"securities", "derivatives"}
        and (hard_conflict or weak_action_match)
        and structured_top.breakdown is not None
        and not structured_top.breakdown.conflicts
        and (not query_profile.actions or structured_top.breakdown.action > 0)
        and (not query_profile.objects or structured_top.breakdown.object_asset > 0)
        and margin >= 0.05
    ):
        selected = structured_top
        decision = "transaction_action_conflict_corrected"
    elif (
        query_is_specialized
        and structured_top.primary_domain == query_profile.primary_domain
        and legacy_domain_mismatch
        and structured_top.score >= 0.60
        and margin >= 0.08
    ):
        selected = structured_top
        decision = "primary_transaction_domain_corrected"
    elif (
        query_is_specialized
        and legacy_candidate.role == "general_payment"
        and structured_top.primary_domain == query_profile.primary_domain
        and structured_top.score >= 0.68
        and margin >= 0.16
    ):
        selected = structured_top
        decision = "high_confidence_structured_correction"

    return selected, legacy_candidate, decision != "legacy_preserved", decision


def search_required_documents_v4(
    retriever: RagRetriever,
    reason_code: ReasonCode,
    *,
    normalized_purpose: str = "",
    raw_purpose: str = "",
    transaction_action: str = "",
    top_k: int = 5,
) -> Ver04SearchResult:
    """ver04 Top-1 선별과 필요서류 추출을 한 번의 운영 호출로 수행한다."""

    query_text = build_required_document_query(
        reason_name=reason_code.name,
        reason_category=reason_code.category,
        reason_description=reason_code.description,
        reason_keywords=reason_code.keywords,
        normalized_purpose=normalized_purpose or None,
        raw_purpose=raw_purpose or None,
    )
    focus_terms = [
        reason_code.name,
        reason_code.category,
        reason_code.description,
        *(reason_code.keywords or []),
        normalized_purpose,
        raw_purpose,
    ]
    action_terms = [reason_code.name, transaction_action]
    legacy_matches = retriever.search(
        query_text,
        top_k=max(12, top_k),
        regulation_tags=reason_code.regulation_tags,
        search_intent="required_documents",
        focus_terms=focus_terms,
        action_terms=action_terms,
    )

    legacy_selection_required = build_required_documents_result(
        reason_code,
        regulation_matches=legacy_matches,
        strict_transaction_scope=False,
        include_report_lists=False,
    )
    legacy_required = build_required_documents_result(
        reason_code,
        regulation_matches=legacy_matches,
    )
    legacy_law: str | None = None
    legacy_article: str | None = None
    for item in legacy_selection_required.items:
        if item.source_article:
            legacy_law = item.source_law_name or (
                legacy_matches[0].law_name if legacy_matches else None
            )
            legacy_article = item.source_article
            break
    if legacy_article is None and legacy_matches:
        legacy_law = legacy_matches[0].law_name
        legacy_article = legacy_matches[0].article

    transaction_facts = " ".join(
        dict.fromkeys(
            value.strip()
            for value in (normalized_purpose, raw_purpose, transaction_action)
            if value and value.strip()
        )
    )
    query_profile = build_transaction_profile(
        reason_name=reason_code.name,
        category=reason_code.category,
        description=reason_code.description,
        keywords=reason_code.keywords,
        transaction_facts=transaction_facts,
        requester_intent="customer_documents",
    )
    vector_pool = retriever.semantic_parent_candidates(query_text, top_k=max(60, top_k))
    merged_pool = merge_vector_scores(
        parent_candidates(retriever.parent_records),
        vector_pool,
    )
    ranked_all = rerank_candidates(
        query_profile,
        merged_pool,
        top_k=len(merged_pool),
    )
    selected, legacy_candidate, legacy_conflicted, decision = _select_top_article(
        ranked_all,
        query_profile,
        legacy_law,
        legacy_article,
    )

    reranked: list[RankedArticle] = []
    if selected is not None:
        reranked.append(selected)
    reranked.extend(
        item
        for item in ranked_all
        if selected is None
        or not _same_article(item, selected.law_name, selected.article)
    )
    matches = [item.as_regulation_match() for item in reranked[:top_k]]
    if not matches:
        matches = legacy_matches[:top_k]

    specific_candidates, general_candidates = _document_candidate_groups(
        ranked_all,
        selected,
        query_profile,
    )
    specific_required = build_required_documents_result(
        reason_code,
        regulation_matches=specific_candidates,
    )
    general_required = build_required_documents_result(
        reason_code,
        regulation_matches=general_candidates,
    )
    legacy_document_compatible = bool(
        legacy_candidate is not None
        and legacy_candidate.breakdown is not None
        and not legacy_candidate.breakdown.conflicts
        and not (
            set(query_profile.actions) & {"sell", "recover", "repay", "liquidate"}
            and legacy_candidate.breakdown.action < 0.5
        )
        and not (
            "post_management" in set(query_profile.procedures)
            and legacy_candidate.breakdown.legal_procedure < 0.5
        )
    )
    if (
        specific_required.extraction_status != "COMPLETE"
        and legacy_required.extraction_status == "COMPLETE"
        and legacy_required.items
        and not legacy_conflicted
        and legacy_document_compatible
    ):
        specific_required = legacy_required

    required = merge_required_documents_results(
        specific_required,
        general_required,
    )
    # 필요서류를 뽑은 조문이 상위 목록 밖이면 뒤에 붙인다. 화면의 법령 근거와 AI 적용 판단이
    # 서류의 근거 조문을 함께 봐야 하기 때문이다.
    shown = {_article_key(item.law_name, item.article) for item in matches}
    for document in required.items:
        key = _article_key(document.source_law_name, document.source_article)
        if not all(key) or key in shown:
            continue
        source = next(
            (item.as_regulation_match() for item in ranked_all if _article_key(item.law_name, item.article) == key),
            None,
        ) or next((item for item in legacy_matches if _article_key(item.law_name, item.article) == key), None)
        if source is not None:
            matches.append(source)
            shown.add(key)
    return Ver04SearchResult(
        matches=matches,
        required_documents=required,
        selection_decision=decision,
    )
