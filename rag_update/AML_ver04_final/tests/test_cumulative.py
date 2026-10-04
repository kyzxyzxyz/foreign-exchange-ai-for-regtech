"""처리 완료한 무증빙 송금이 같은 고객의 다음 조회에서 연간 누계에 더해지는지."""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

import render_api
from database.models import (
    CustomerProfile,
    RegisteredCustomerMaster,
    TransactionRequest,
    TransactionStatus,
)
from services.payment_procedure import SPLIT_REMITTANCE_NOTICE, evaluate_payment_procedure
from services.system_lookup import mock_service, processed
from services.system_lookup.mock_service import MockSystemLookupService
from tests.conftest import make_isolated_get_session

REGISTERED_ID = "800101-1000001"


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    get_session = make_isolated_get_session(tmp_path)
    for module in (render_api, processed, mock_service):
        monkeypatch.setattr(module, "get_session", get_session)
    with get_session() as session:
        session.add(
            RegisteredCustomerMaster(
                identification_no=REGISTERED_ID, name_ko="누계고객", account_number="111-222-333",
                customer_type="INDIVIDUAL", residence_status="RESIDENT", credit_rating=3,
                annual_remittance_limit_usd=Decimal("100000"), annual_accumulated_usd=Decimal("50000"),
                designated_bank_status="SELF", is_bank_designated=True, is_delinquent_borrower=False,
                registered_since=date(2021, 1, 1),
            )
        )
    return get_session


def _add_transaction(get_session, *, ident, account=None, usd=None, exception=None,
                     status=TransactionStatus.COMPLETED, updated_at=None):
    with get_session() as session:
        customer = CustomerProfile(customer_type="INDIVIDUAL", residence_status="RESIDENT",
                                   identification_no=ident, account_number=account)
        session.add(customer)
        session.flush()
        row = TransactionRequest(customer_id=customer.id, status=status, cumulative_usd=usd,
                                 small_amount_exception=exception)
        if updated_at is not None:
            row.updated_at = updated_at
        session.add(row)


# --- 지급절차 판정: 누계에 더할 금액과 5천불 예외 표시 ---------------------------------


def _evaluate(**overrides):
    kwargs = dict(designated_bank_status="SELF", is_capital_transaction=False, is_documented=False,
                  amount_usd=Decimal("30000"), accumulated_usd=Decimal("50000"), residence_status="RESIDENT")
    kwargs.update(overrides)
    return evaluate_payment_procedure(**kwargs)


def test_undocumented_within_limit_adds_amount_to_cumulative():
    result = _evaluate()
    assert result.cumulative_added_usd == Decimal("30000")
    assert not result.small_amount_exception


def test_documented_and_forced_results_do_not_add_to_cumulative():
    assert _evaluate(is_documented=True).cumulative_added_usd is None
    forced = _evaluate(accumulated_usd=Decimal("90000"))  # 12만불 > 10만불, 건당 3만불 > 5천불
    assert forced.forced_documented_reason and forced.cumulative_added_usd is None


def test_small_amount_exception_is_marked_and_counts_prior_uses():
    first = _evaluate(amount_usd=Decimal("4000"), accumulated_usd=Decimal("99000"))
    assert first.small_amount_exception and first.cumulative_added_usd == Decimal("4000")
    assert first.notice == SPLIT_REMITTANCE_NOTICE

    second = _evaluate(amount_usd=Decimal("4000"), accumulated_usd=Decimal("99000"), prior_small_exception_count=1)
    assert "이미 1회" in second.notice

    third = _evaluate(amount_usd=Decimal("4000"), accumulated_usd=Decimal("99000"), prior_small_exception_count=2)
    assert "이미 2회" in third.notice and "제재 대상" in third.notice


def test_non_resident_exception_is_marked():
    result = _evaluate(designated_bank_status="NONE", residence_status="NON_RESIDENT", amount_usd=Decimal("3000"))
    assert result.small_amount_exception and result.cumulative_added_usd == Decimal("3000")


# --- 조회: 당행 처리 완료분 합산 ----------------------------------------------------------


def test_processed_sums_only_completed_this_year(isolated_db):
    _add_transaction(isolated_db, ident=REGISTERED_ID, usd=Decimal("30000"))
    _add_transaction(isolated_db, ident=REGISTERED_ID, usd=Decimal("4000"), exception=True)
    _add_transaction(isolated_db, ident=REGISTERED_ID, usd=Decimal("7000"), status=TransactionStatus.DOCS_CHECKED)
    _add_transaction(isolated_db, ident=REGISTERED_ID, usd=Decimal("9000"),
                     updated_at=datetime(2020, 6, 1, tzinfo=timezone.utc))
    _add_transaction(isolated_db, ident="다른고객", usd=Decimal("1000"))

    summary = processed.processed_remittances(REGISTERED_ID, None)
    assert summary.cumulative_usd == Decimal("34000")
    assert summary.small_amount_exception_count == 1


def test_processed_falls_back_to_account_without_identification(isolated_db):
    _add_transaction(isolated_db, ident=None, account="999-888", usd=Decimal("2000"))
    assert processed.processed_remittances(None, "999-888").cumulative_usd == Decimal("2000")
    assert processed.processed_remittances(None, None).cumulative_usd == Decimal("0")


def test_lookup_adds_processed_amount_to_registered_customer(isolated_db):
    _add_transaction(isolated_db, ident=REGISTERED_ID, usd=Decimal("30000"))
    data = MockSystemLookupService().get_customer_data(REGISTERED_ID, None)
    assert data.is_registered_customer
    assert data.annual_accumulated_usd == Decimal("80000")
    assert data.processed_cumulative_usd == Decimal("30000")


def test_lookup_adds_processed_amount_to_unregistered_customer(isolated_db):
    base = MockSystemLookupService().get_customer_data("미등록-123", None).annual_accumulated_usd
    _add_transaction(isolated_db, ident="미등록-123", usd=Decimal("1500"), exception=True)
    data = MockSystemLookupService().get_customer_data("미등록-123", None)
    assert data.annual_accumulated_usd == base + Decimal("1500")
    assert data.small_amount_exception_count == 1


# --- 배포 API: 완료 → 다시 신청 ---------------------------------------------------------


def _confirm(client):
    body = {
        "customer_profile": {"customer_type": "INDIVIDUAL", "residence_status": "RESIDENT",
                             "name_ko": "누계고객", "identification_no": REGISTERED_ID},
        "transaction_request": {"raw_transaction_purpose": "해외 유학비", "remittance_currency": "USD",
                                "remittance_amount": "30000", "recipient_info": {"recipient_type": "INDIVIDUAL"}},
    }
    response = client.post("/api/transactions/confirm", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_api_second_application_sees_increased_cumulative(isolated_db):
    client = TestClient(render_api.app)
    first = _confirm(client)
    assert Decimal(first["system_lookup"]["annual_accumulated_usd"]) == Decimal("50000")

    response = client.post(f"/api/transactions/{first['transaction_id']}/complete",
                           json={"cumulative_added_usd": "30000", "small_amount_exception": False})
    assert response.status_code == 200, response.text

    second = _confirm(client)
    assert Decimal(second["system_lookup"]["annual_accumulated_usd"]) == Decimal("80000")
    assert Decimal(second["system_lookup"]["processed_cumulative_usd"]) == Decimal("30000")

    logs = client.get("/api/logs").json()
    assert Decimal(logs[0]["cumulative_usd"]) == Decimal("30000")
    customers = client.get("/api/customers", params={"q": "누계고객"}).json()
    assert Decimal(customers[0]["annual_accumulated_usd"]) == Decimal("80000")


def test_api_complete_without_body_adds_nothing(isolated_db):
    client = TestClient(render_api.app)
    first = _confirm(client)
    assert client.post(f"/api/transactions/{first['transaction_id']}/complete").status_code == 200
    second = _confirm(client)
    assert Decimal(second["system_lookup"]["annual_accumulated_usd"]) == Decimal("50000")


def test_api_procedure_passes_prior_exception_count(isolated_db):
    client = TestClient(render_api.app)
    body = {"designated_bank_status": "SELF", "is_capital_transaction": False, "is_documented": False,
            "amount_usd": "4000", "accumulated_usd": "99000", "residence_status": "RESIDENT",
            "prior_small_exception_count": 2}
    result = client.post("/api/payment-procedure", json=body).json()
    assert result["small_amount_exception"] is True
    assert Decimal(result["cumulative_added_usd"]) == Decimal("4000")
    assert "이미 2회" in result["notice"]
