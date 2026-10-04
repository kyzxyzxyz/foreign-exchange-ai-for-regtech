from __future__ import annotations

import config.settings as config_settings

from rag import retriever as retriever_module
from rag.retriever import RagRetriever
from rag.ver04_pipeline import search_required_documents_v4
from schemas.reason_code import ReasonCode
from services import embedding_client as embedding_client_module

from .conftest import make_isolated_get_session


def test_ver04_pipeline_selects_customer_transaction_article(monkeypatch, tmp_path):
    fake_settings = config_settings.Settings(
        chroma_persist_dir=str(tmp_path / "rag_chroma_ver04"),
        rag_mode="mock",
    )
    monkeypatch.setattr(retriever_module, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(embedding_client_module, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(
        retriever_module,
        "get_session",
        make_isolated_get_session(tmp_path),
    )

    result = search_required_documents_v4(
        RagRetriever(),
        ReasonCode(
            code="FX-REAL-ESTATE",
            name="해외부동산 취득",
            category="자본거래",
            description="거주자의 해외 주택 취득 대금 송금",
            keywords=["해외부동산", "취득", "주택"],
            regulation_tags=["REAL_ESTATE", "CAPITAL_TRANSACTION"],
        ),
        normalized_purpose="거주자가 해외 주택을 취득하기 위한 대금 송금",
        transaction_action="취득",
    )

    assert result.matches
    assert result.matches[0].article == "제9-39조"
    assert result.required_documents.items
    assert all("한국은행총재" not in item.name for item in result.required_documents.items)


def test_semantic_parent_candidates_are_deduplicated(monkeypatch, tmp_path):
    fake_settings = config_settings.Settings(
        chroma_persist_dir=str(tmp_path / "rag_chroma_parent_candidates"),
        rag_mode="mock",
    )
    monkeypatch.setattr(retriever_module, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(embedding_client_module, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(
        retriever_module,
        "get_session",
        make_isolated_get_session(tmp_path),
    )

    candidates = RagRetriever().semantic_parent_candidates("해외부동산 취득", top_k=20)
    parent_ids = [candidate["parent_id"] for candidate in candidates]

    assert candidates
    assert len(parent_ids) == len(set(parent_ids))


def test_evidence_matches_keep_top_and_cited_articles_only():
    from rag.ver04_pipeline import Ver04SearchResult
    from schemas.analysis import RegulationMatch, RequiredDocumentItem, RequiredDocumentsResult

    def match(article):
        return RegulationMatch(law_name="외국환거래규정", article=article, file_name="f", content="c")

    result = Ver04SearchResult(
        matches=[match("제9-39조"), match("제2-37조"), match("제7-46조"), match("제4-2조")],
        required_documents=RequiredDocumentsResult(items=[
            RequiredDocumentItem(name="지급등의 사유와 금액을 입증하는 서류", source_article="제4-2조",
                                 source_law_name="외국환거래규정"),
        ]),
        selection_decision="structured_only",
    )
    assert [m.article for m in result.evidence_matches] == ["제9-39조", "제4-2조"]
