"""필요서류 확인 기록(services/reason_code/document_record.py)과 배포 API 저장.

은행원은 서류마다 "받음" 체크 또는 사유를 남긴 "해당 없음"을 고른다.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import render_api
from database.models import TransactionRequest
from services.reason_code.document_record import (
    MAX_REASON_LENGTH,
    ai_suggestion_reason,
    cascaded_reason,
    documents_record,
    documents_summary,
    is_generic_evidence,
    is_not_applicable,
)
from tests.test_cumulative import _confirm, isolated_db  # noqa: F401  (pytest fixture)


def test_record_keeps_checks_and_stores_reason_for_not_applicable():
    record = documents_record(
        {"지급등의 사유와 금액을 입증하는 서류": True, "금전대차 계약서": False},
        {"대차계약신고서": "  원금 상환이라 신규 차입 신고 아님  "},
    )

    assert record == {
        "지급등의 사유와 금액을 입증하는 서류": True,
        "금전대차 계약서": False,
        "대차계약신고서": {"not_applicable": "원금 상환이라 신규 차입 신고 아님"},
    }
    assert is_not_applicable(record["대차계약신고서"])
    assert not is_not_applicable(record["금전대차 계약서"])


@pytest.mark.parametrize(
    ("checked", "not_applicable", "message"),
    [
        ({}, {"대차계약신고서": "   "}, "사유를 입력"),
        ({}, {"대차계약신고서": "가" * 201}, "200자"),
        ({"대차계약신고서": True}, {"대차계약신고서": "무관"}, "함께 선택할 수 없습니다"),
    ],
)
def test_record_rejects_invalid_not_applicable(checked, not_applicable, message):
    with pytest.raises(HTTPException) as error:
        documents_record(checked, not_applicable)
    assert error.value.status_code == 422
    assert message in error.value.detail


def test_summary_counts_not_applicable_separately_and_reads_old_records():
    assert documents_summary({"A": True, "B": False}) == "1/2"
    assert documents_summary({"A": True, "B": {"not_applicable": "무관"}}) == "1/2 · 해당 없음 1"
    assert documents_summary(None) == "0/0"


def test_generic_evidence_and_cascaded_reason():
    assert is_generic_evidence("지급등의 사유와 금액을  입증하는 서류")
    assert not is_generic_evidence("대차계약신고서")
    assert cascaded_reason("대차계약신고서", "무관") == "대차계약신고서 해당 없음에 따름 (무관)"


def test_api_saves_not_applicable_and_logs_show_count(isolated_db):  # noqa: F811
    client = TestClient(render_api.app)
    transaction_id = _confirm(client)["transaction_id"]
    url = f"/api/transactions/{transaction_id}/documents"

    missing_reason = client.put(url, json={"checked": {}, "not_applicable": {"대차계약신고서": ""}})
    assert missing_reason.status_code == 422

    body = {"checked": {"지급등의 사유와 금액을 입증하는 서류": True},
            "not_applicable": {"대차계약신고서": "원금 상환이라 신규 차입 신고 아님"}}
    response = client.put(url, json=body)
    assert response.status_code == 200, response.text
    with isolated_db() as session:
        assert session.get(TransactionRequest, transaction_id).required_documents_checked == {
            "지급등의 사유와 금액을 입증하는 서류": True,
            "대차계약신고서": {"not_applicable": "원금 상환이라 신규 차입 신고 아님"},
        }

    # 해당 없음 사유가 없는 예전 요청도 그대로 저장된다.
    assert client.put(url, json={"checked": {"A": True}}).status_code == 200

    client.put(url, json=body)
    assert client.post(f"/api/transactions/{transaction_id}/complete").status_code == 200
    log = next(item for item in client.get("/api/logs").json() if item["id"] == transaction_id)
    assert log["documents_summary"] == "1/2 · 해당 없음 1"


def test_ai_suggestion_reason_keeps_the_ai_reason_within_the_limit():
    """AI 제안을 확인해 해당 없음으로 처리하면 사유에 제안의 이유를 남기되, 저장 한도(200자)를 넘기지 않는다."""

    assert ai_suggestion_reason("해외유학생만 해당") == "AI 제안 확인: 해외유학생만 해당"
    assert ai_suggestion_reason(None) == ai_suggestion_reason("  ") == "AI 제안 확인"
    long = ai_suggestion_reason("가" * 500)
    assert len(long) == MAX_REASON_LENGTH and long.startswith("AI 제안 확인: ")
    # 이 사유는 그대로 저장할 수 있다.
    assert documents_record({}, {"재학증명서": long}) == {"재학증명서": {"not_applicable": long}}
