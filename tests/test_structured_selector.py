from __future__ import annotations

import unittest

from rag.structured_selector import (
    build_transaction_profile,
    rerank_candidates,
    score_article,
    build_article_profile,
)


def candidate(article: str, content: str, similarity: float = 0.7) -> dict:
    return {
        "law_name": "외국환거래규정",
        "article": article,
        "content": content,
        "file_name": "api.json",
        "source_role": "regulation_article",
        "semantic_similarity": similarity,
    }


class StructuredSelectorTest(unittest.TestCase):
    def test_acquisition_beats_issuance_without_article_mapping(self) -> None:
        query = build_transaction_profile(
            reason_name="해외상장증권 취득",
            category="자본거래",
            keywords=["해외증권", "주식", "취득"],
        )
        ranked = rerank_candidates(
            query,
            [
                candidate(
                    "발행조문",
                    "증권발행 신고. 비거주자가 증권을 발행하고 발행계획서를 제출한다.",
                    0.83,
                ),
                candidate(
                    "취득조문",
                    "거주자의 증권취득. 거주자가 비거주자로부터 외화증권을 취득하고 투자한다.",
                    0.70,
                ),
            ],
        )
        self.assertEqual(ranked[0].article, "취득조문")
        self.assertIn("issue", ranked[1].breakdown.conflicts)

    def test_customer_submission_beats_bank_reporting(self) -> None:
        query = build_transaction_profile(
            reason_name="해외부동산 취득",
            category="자본거래",
            keywords=["부동산", "취득"],
        )
        ranked = rerank_candidates(
            query,
            [
                candidate(
                    "은행보고",
                    "외국환은행의 장은 해외부동산 취득 보고서를 한국은행총재에게 제출하여야 한다.",
                    0.86,
                ),
                candidate(
                    "고객제출",
                    "거주자가 해외부동산을 취득하려는 경우 신고서와 계약서를 외국환은행의 장에게 제출하여야 한다.",
                    0.72,
                ),
            ],
        )
        self.assertEqual(ranked[0].article, "고객제출")
        self.assertEqual(ranked[0].role, "customer_document")
        self.assertEqual(ranked[1].role, "bank_reporting")
        self.assertGreater(ranked[1].breakdown.institution_penalty, 0)

    def test_missing_party_is_neutral(self) -> None:
        query = build_transaction_profile(
            reason_name="용역대금 지급",
            keywords=["용역", "지급"],
        )
        score = score_article(
            query,
            build_article_profile("거주자가 용역대금을 지급한다."),
            semantic_similarity=0.5,
            text="거주자가 용역대금을 지급한다.",
        )
        self.assertEqual(score.party, 0.0)
        self.assertEqual(score.conflict_penalty, 0.0)

    def test_core_selection_does_not_require_document_phrase(self) -> None:
        query = build_transaction_profile(
            reason_name="해외채권 취득",
            keywords=["채권", "증권", "취득"],
        )
        ranked = rerank_candidates(
            query,
            [
                candidate(
                    "핵심거래",
                    "거주자의 증권취득. 거주자가 비거주자로부터 외화채권을 취득한다.",
                    0.74,
                ),
                candidate(
                    "후선서류",
                    "비거주자가 증권을 발행할 때 발행신고서와 계획서를 제출하여야 한다.",
                    0.81,
                ),
            ],
        )
        self.assertEqual(ranked[0].article, "핵심거래")
        self.assertFalse(ranked[0].breakdown.document_evidence)

    def test_transaction_facts_resolve_borrower_direction(self) -> None:
        query = build_transaction_profile(
            reason_name="해외 신디케이트론 참여",
            keywords=["신디케이트론", "공동대출"],
            transaction_facts="거주자인 고객이 해외 금융기관들로부터 외화자금을 차입하는 차주이다.",
        )
        self.assertIn("borrow", query.actions)
        self.assertNotIn("lend", query.actions)

    def test_article_title_investment_is_not_forced_to_acquisition(self) -> None:
        article = build_article_profile(
            "제7-33조(투자대상 등) 거주자는 외화증권을 매매할 수 있다."
        )
        self.assertNotIn("acquire", article.primary_actions)

    def test_deposit_article_is_not_classified_as_securities_from_examples(self) -> None:
        article = build_article_profile(
            "제7-11조(거래절차 등) 거주자가 비거주자와 해외에서 외화예금 및 "
            "외화신탁거래를 한다. 증권투자 관련 자금도 예치할 수 있다."
        )
        self.assertEqual(article.primary_domain, "deposit_trust")


if __name__ == "__main__":
    unittest.main()



def test_merge_vector_scores_reads_retriever_similarity_key():
    """Retriever.semantic_parent_candidates가 주는 semantic_similarity를 그대로 반영한다."""

    from rag.structured_selector import merge_vector_scores

    parents = [{"parent_id": "p1", "law_name": "외국환거래규정", "article": "제4-2조", "content": "c"}]
    merged = merge_vector_scores(
        parents,
        [{"parent_id": "p1", "law_name": "외국환거래규정", "article": "제4-2조", "semantic_similarity": 0.73}],
    )
    assert merged[0]["semantic_similarity"] == 0.73
