"""③ 검색 후보에 없어 은행원이 직접 찾아 고른 사유코드는 "직접 선택"으로 저장·표시한다."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import render_api
from database.models import ReasonCode, TransactionRequest
from tests.test_cumulative import _confirm, isolated_db  # noqa: F401  (pytest fixture)


@pytest.mark.parametrize(("body", "manual"), [({"code": "FX-0021", "manual": True}, True), ({"code": "FX-0021"}, False)],
                         ids=["직접 선택", "검색 후보(예전 요청 형식)"])
def test_confirm_records_whether_reason_code_was_picked_directly(isolated_db, body, manual):  # noqa: F811
    with isolated_db() as session:
        session.add(ReasonCode(code="FX-0021", name="해외유학비(등록금)", category="경상거래",
                               description="해외유학 등록금", keywords=["등록금"], required_documents=[],
                               regulation_tags=[], is_active=True))
    client = TestClient(render_api.app)
    transaction_id = _confirm(client)["transaction_id"]

    response = client.put(f"/api/transactions/{transaction_id}/reason-code", json=body)
    assert response.status_code == 200, response.text
    with isolated_db() as session:
        assert session.get(TransactionRequest, transaction_id).reason_code_manual is manual

    assert client.post(f"/api/transactions/{transaction_id}/complete").status_code == 200
    log = next(item for item in client.get("/api/logs").json() if item["id"] == transaction_id)
    assert log["reason_code"] == "FX-0021" and log["reason_code_manual"] is manual


def test_reason_code_search_finds_codes_outside_candidates(isolated_db):  # noqa: F811
    """직접 찾기는 사유코드 마스터 검색(/api/reason-codes?q=)을 쓴다. 코드·이름·키워드로 찾는다."""

    with isolated_db() as session:
        session.add(ReasonCode(code="FX-0021", name="해외유학비(등록금)", category="경상거래",
                               description="해외유학 등록금", keywords=["등록금"], required_documents=[],
                               regulation_tags=[], is_active=True))
    client = TestClient(render_api.app)
    for query in ("fx-0021", "유학비", "등록금"):
        assert [row["code"] for row in client.get("/api/reason-codes", params={"q": query}).json()] == ["FX-0021"]
