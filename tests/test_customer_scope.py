"""사유코드의 적용 고객과 고객유형이 어긋나면 확인 문구를 보여 준다(services/reason_code/customer_scope.py, 41.133).

막지 않고 은행원이 사유코드를 다시 확인하게 한다. 적용 고객은 사유코드 마스터 값이며 AI를 쓰지 않는다.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

import render_api
from database import seed
from database.models import CustomerType
from database.models import ReasonCode as ReasonCodeORM
from services.reason_code import customer_scope as customer_scope_module
from services.reason_code.customer_scope import customer_scope_warning, stored_customer_scope
from tests.conftest import make_isolated_get_session


def test_warning_when_customer_type_does_not_match_the_reason_code():
    message = customer_scope_warning(code="FX-0088", name="개인간 소액송금", scope="INDIVIDUAL", customer_type="CORPORATE")

    assert message == (
        "고객유형은 법인인데, 선택한 사유코드(FX-0088 개인간 소액송금)는 개인 고객용입니다. "
        "송금 목적에 맞는 사유코드인지 확인하세요."
    )
    assert "개인인데" in customer_scope_warning(code="FX-0001", name="가", scope="CORPORATE", customer_type=CustomerType.INDIVIDUAL)


@pytest.mark.parametrize(
    ("scope", "customer_type"),
    [("INDIVIDUAL", "INDIVIDUAL"), ("ALL", "CORPORATE"), ("ALL", "INDIVIDUAL"), (None, "CORPORATE"), ("INDIVIDUAL", None)],
    ids=["맞음", "공통-법인", "공통-개인", "값 없음", "고객유형 모름"],
)
def test_no_warning_when_matching_common_or_unknown(scope, customer_type):
    assert customer_scope_warning(code="FX-0088", name="개인간 소액송금", scope=scope, customer_type=customer_type) is None


def test_csv_marks_only_clearly_personal_reason_codes():
    """개인만 하는 거래만 개인 고객용으로 둔다. 법인도 쓰는 출장비·기부금·벌금 등은 공통이다."""

    rows = {row["code"]: row for row in csv.DictReader(Path("data/reason_codes.csv").open(encoding="utf-8"))}
    individual = {code for code, row in rows.items() if row["customer_scope"] == "INDIVIDUAL"}

    assert {"FX-0088", "FX-0090", "FX-0084", "FX-0080", "FX-0021", "FX-0029"} <= individual
    assert not {"FX-0024", "FX-0032", "FX-0092", "FX-0095", "FX-0096", "FX-0030"} & individual
    assert {row["customer_scope"] for row in rows.values()} <= {"ALL", "INDIVIDUAL"}
    assert len(individual) == 17


def test_seed_fills_empty_scope_from_csv_and_keeps_admin_values(tmp_path, monkeypatch):
    """예전 DB에 새로 생긴 칸(비어 있음)만 CSV 값으로 채우고, 관리자가 정한 값은 그대로 둔다."""

    get_session = make_isolated_get_session(tmp_path)
    monkeypatch.setattr(seed, "get_session", get_session)
    with get_session() as session:
        for code in ("FX-0088", "FX-0001", "FX-0090", "FX-9999"):
            session.add(ReasonCodeORM(code=code, name=code, category="기타", description="-", keywords=[],
                                      required_documents=[], regulation_tags=[], is_active=True))
    with get_session() as session:
        # 예전 DB에 칸만 새로 생긴 상태(값 없음). FX-0090은 관리자가 "공통"으로 정해 둔 것으로 둔다.
        session.execute(update(ReasonCodeORM).where(ReasonCodeORM.code != "FX-0090").values(customer_scope=None))

    assert seed.fill_reason_customer_scope() == 3
    with get_session() as session:
        scopes = {row.code: row.customer_scope for row in session.query(ReasonCodeORM)}
    assert scopes == {"FX-0088": "INDIVIDUAL", "FX-0001": "ALL", "FX-0090": "ALL", "FX-9999": "ALL"}


def test_stored_scope_reads_the_master(tmp_path, monkeypatch):
    get_session = make_isolated_get_session(tmp_path)
    monkeypatch.setattr(customer_scope_module, "get_session", get_session)
    with get_session() as session:
        session.add(ReasonCodeORM(code="FX-0088", name="개인간 소액송금", category="기타", description="-", keywords=[],
                                  required_documents=[], regulation_tags=[], customer_scope="INDIVIDUAL", is_active=True))
    assert stored_customer_scope("FX-0088") == "INDIVIDUAL"
    assert stored_customer_scope("FX-0000") == "ALL"


def _regulation_request(customer_type, scope_sent="ALL"):
    reason_code = {"code": "FX-0088", "name": "개인간 소액송금", "category": "기타", "description": "개인간 소액송금 관련 외환거래",
                   "keywords": ["개인간", "소액송금"], "required_documents": [], "regulation_tags": ["PERSONAL", "OTHER"],
                   "customer_scope": scope_sent, "is_active": True}
    return {"reason_code": reason_code, "analysis": {"normalized_purpose": "개인간 소액 송금"},
            "transaction_request": {"raw_transaction_purpose": "개인간 소액 송금", "recipient_info": {}},
            "customer_type": customer_type}


def test_regulation_search_returns_the_warning_from_the_master_value():
    """화면이 보낸 값이 아니라 사유코드 마스터의 적용 고객으로 판단한다(예전 화면은 값을 보내지 않음)."""

    client = TestClient(render_api.app)

    corporate = client.post("/api/regulations/search", json=_regulation_request("CORPORATE"))
    assert corporate.status_code == 200, corporate.text
    assert "개인 고객용입니다" in corporate.json()["customer_scope_warning"]

    individual = client.post("/api/regulations/search", json=_regulation_request("INDIVIDUAL"))
    assert individual.json()["customer_scope_warning"] is None

    old_screen = _regulation_request(None)
    del old_screen["customer_type"]
    assert client.post("/api/regulations/search", json=old_screen).json()["customer_scope_warning"] is None


def test_reason_code_api_and_admin_payload_carry_the_scope():
    rows = TestClient(render_api.app).get("/api/reason-codes", params={"q": "FX-0088"}).json()
    assert rows and rows[0]["customer_scope"] == "INDIVIDUAL"

    payload = {"code": "FX-0101", "name": "가", "category": "기타", "description": "-", "customer_scope": "CORPORATE"}
    assert render_api.AdminReasonPayload(**payload).customer_scope == "CORPORATE"
    with pytest.raises(ValueError):
        render_api.AdminReasonPayload(**{**payload, "customer_scope": "SOMEONE"})
