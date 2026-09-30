"""지급 절차 판정(services/payment_procedure.py) 테스트 (섹션 41.x).

외국환거래규정 제4-2조~제4-4조 + 제10-9조/제10-11조 기준 규칙을 검증한다
(2026-01-01 시행 개정: 거주자 무증빙 지정거래은행 폐지, 누계 초과 후 건당 5천불 예외).
"""

from __future__ import annotations

from decimal import Decimal

from services.payment_procedure import (
    ACQUISITION_DOCUMENT,
    SPLIT_REMITTANCE_NOTICE,
    evaluate_payment_procedure,
)


def test_capital_transaction_blocked_when_other_bank_designated():
    result = evaluate_payment_procedure(
        designated_bank_status="OTHER",
        is_capital_transaction=True,
        is_documented=True,
        amount_usd=Decimal("1000"),
        accumulated_usd=Decimal("0"),
    )
    assert result.can_proceed_as_selected is False
    assert "변경" in result.message


def test_capital_transaction_blocked_when_no_bank_designated():
    result = evaluate_payment_procedure(
        designated_bank_status="NONE",
        is_capital_transaction=True,
        is_documented=False,
        amount_usd=Decimal("1000"),
        accumulated_usd=Decimal("0"),
    )
    assert result.can_proceed_as_selected is False
    assert "신규" in result.message


def test_capital_transaction_allowed_when_self_designated():
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=True,
        is_documented=True,
        amount_usd=Decimal("50000"),
        accumulated_usd=Decimal("0"),
    )
    assert result.can_proceed_as_selected is True


def test_documented_never_counts_toward_cumulative_regardless_of_amount():
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=True,
        amount_usd=Decimal("999999"),
        accumulated_usd=Decimal("50000"),
    )
    assert result.can_proceed_as_selected is True
    assert result.counts_toward_cumulative is False
    assert result.requires_documents is True


def test_self_undocumented_within_cumulative_limit_ok():
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("30000"),
        accumulated_usd=Decimal("50000"),
    )
    assert result.can_proceed_as_selected is True
    assert result.counts_toward_cumulative is True
    assert result.projected_cumulative_usd == Decimal("80000")


def test_self_undocumented_exceeding_cumulative_limit_needs_documents():
    """사용자가 직접 든 예시: 누계 7만불 + 3.5만불 송금 = 10.5만불 > 10만불."""
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("35000"),
        accumulated_usd=Decimal("70000"),
    )
    assert result.can_proceed_as_selected is False
    assert result.requires_documents is True
    assert result.projected_cumulative_usd == Decimal("105000")


def test_self_undocumented_exactly_at_limit_ok():
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("30000"),
        accumulated_usd=Decimal("70000"),
    )
    assert result.can_proceed_as_selected is True
    assert result.projected_cumulative_usd == Decimal("100000")


def test_resident_undocumented_ignores_designated_bank():
    """지정거래은행 제도 폐지(2026-01-01) - 거주자 무증빙은 지정은행과 관계없이 전 기관 합산 10만불."""
    for status in ("OTHER", "NONE"):
        result = evaluate_payment_procedure(
            designated_bank_status=status,
            is_capital_transaction=False,
            is_documented=False,
            amount_usd=Decimal("30000"),
            accumulated_usd=Decimal("50000"),
        )
        assert result.can_proceed_as_selected is True
        assert result.projected_cumulative_usd == Decimal("80000")
        assert result.notice is None


def test_resident_small_amount_over_cumulative_limit_ok_with_split_notice():
    """제4-3조제1항제2호가목 - 누계 10만불을 넘어도 건당 5천불 이내면 무증빙 가능."""
    result = evaluate_payment_procedure(
        designated_bank_status="NONE",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("5000"),
        accumulated_usd=Decimal("98000"),
    )
    assert result.can_proceed_as_selected is True
    assert result.requires_documents is False
    assert result.projected_cumulative_usd == Decimal("103000")
    assert "2호가목" in result.citation
    assert result.notice == SPLIT_REMITTANCE_NOTICE
    assert "2~3회" in result.notice and "국세청" in result.notice and "관세청" in result.notice


def test_resident_over_cumulative_limit_and_over_5000_needs_documents():
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("5001"),
        accumulated_usd=Decimal("98000"),
    )
    assert result.can_proceed_as_selected is False
    assert result.requires_documents is True


def test_resident_small_amount_within_limit_shows_split_notice():
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("3000"),
        accumulated_usd=Decimal("0"),
    )
    assert result.can_proceed_as_selected is True
    assert result.notice == SPLIT_REMITTANCE_NOTICE


def test_non_resident_undocumented_needs_self_designation():
    """제4-4조제2항 - 취득경위 입증서류 없는 지급은 지정거래외국환은행을 통해서만."""
    for residence in ("NON_RESIDENT", "FOREIGN_RESIDENT"):
        result = evaluate_payment_procedure(
            designated_bank_status="NONE",
            is_capital_transaction=False,
            is_documented=False,
            amount_usd=Decimal("1000"),
            accumulated_usd=Decimal("0"),
            residence_status=residence,
        )
        assert result.can_proceed_as_selected is False
        assert result.requires_documents is True
        assert "제4-4조" in result.citation


def test_non_resident_undocumented_within_50000_via_self_ok():
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("20000"),
        accumulated_usd=Decimal("30000"),
        residence_status="FOREIGN_RESIDENT",
    )
    assert result.can_proceed_as_selected is True
    assert result.counts_toward_cumulative is True
    assert result.projected_cumulative_usd == Decimal("50000")
    assert result.citation == "외국환거래규정 제4-4조제2항"


def test_non_resident_over_50000_needs_acquisition_documents():
    """비거주자에게는 거주자 10만불·건당 5천불 예외가 적용되지 않는다."""
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("3000"),
        accumulated_usd=Decimal("49000"),
        residence_status="NON_RESIDENT",
    )
    assert result.can_proceed_as_selected is False
    assert result.requires_documents is True


def test_non_resident_documented_cites_acquisition_documents():
    result = evaluate_payment_procedure(
        designated_bank_status="NONE",
        is_capital_transaction=False,
        is_documented=True,
        amount_usd=Decimal("80000"),
        accumulated_usd=Decimal("0"),
        residence_status="NON_RESIDENT",
    )
    assert result.can_proceed_as_selected is True
    assert "취득경위" in result.message
    assert result.citation == "외국환거래규정 제4-4조제1항"
    assert result.additional_documents == (ACQUISITION_DOCUMENT,)


def test_resident_documented_has_no_additional_documents():
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=True,
        amount_usd=Decimal("80000"),
        accumulated_usd=Decimal("0"),
    )
    assert result.additional_documents == ()


def test_amount_unknown_cannot_be_evaluated():
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=None,
        accumulated_usd=Decimal("0"),
    )
    assert result.can_proceed_as_selected is False
    assert result.projected_cumulative_usd is None
