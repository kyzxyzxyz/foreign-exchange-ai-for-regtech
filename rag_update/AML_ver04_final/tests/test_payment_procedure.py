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
    assert "1~2회" in result.notice and "국세청" in result.notice and "관세청" in result.notice


def test_resident_small_amount_within_limit_has_no_notice():
    """한도 안의 송금에는 반복 송금 제재 안내를 붙이지 않는다."""
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("3000"),
        accumulated_usd=Decimal("0"),
    )
    assert result.can_proceed_as_selected is True
    assert result.notice is None
    assert result.reason_documents_required is False


def test_non_resident_small_amount_without_designation_ok_with_notice():
    """비지정 은행이라도 건당 5천불 이하는 1~2회까지 가능(반복 시 제재 안내)."""
    for residence in ("NON_RESIDENT", "FOREIGN_RESIDENT"):
        result = evaluate_payment_procedure(
            designated_bank_status="NONE",
            is_capital_transaction=False,
            is_documented=False,
            amount_usd=Decimal("5000"),
            accumulated_usd=Decimal("0"),
            residence_status=residence,
        )
        assert result.can_proceed_as_selected is True
        assert result.notice == SPLIT_REMITTANCE_NOTICE
        assert "1~2회" in result.notice and "국세청" in result.notice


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
    assert result.notice is None


def test_non_resident_over_50000_small_amount_ok_with_notice():
    """지정은행에서 5만불을 넘어도 건당 5천불 이하는 1~2회까지 가능."""
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("3000"),
        accumulated_usd=Decimal("49000"),
        residence_status="NON_RESIDENT",
    )
    assert result.can_proceed_as_selected is True
    assert result.notice == SPLIT_REMITTANCE_NOTICE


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


def test_resident_over_limit_and_over_5000_is_forced_to_documented():
    """사용자가 직접 든 예시: 누계 7만불 + 3.5만불 = 10.5만불 > 10만불, 건당 5천불 초과 → 증빙 처리."""
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("35000"),
        accumulated_usd=Decimal("70000"),
    )
    assert result.forced_documented_reason is not None
    assert "105,000" in result.forced_documented_reason
    assert result.can_proceed_as_selected is True
    assert result.requires_documents is True
    assert result.reason_documents_required is True
    assert result.counts_toward_cumulative is False
    assert result.citation == "외국환거래규정 제4-3조제1항제1호·제2호, 제4-2조제1항"


def test_resident_over_limit_5001_is_forced_to_documented():
    result = evaluate_payment_procedure(
        designated_bank_status="NONE",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("5001"),
        accumulated_usd=Decimal("98000"),
    )
    assert result.forced_documented_reason is not None
    assert result.requires_documents is True


def test_non_resident_without_designation_over_5000_is_forced_to_acquisition_documents():
    result = evaluate_payment_procedure(
        designated_bank_status="OTHER",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("5001"),
        accumulated_usd=Decimal("0"),
        residence_status="NON_RESIDENT",
    )
    assert result.forced_documented_reason is not None
    assert "취득경위" in result.forced_documented_reason
    assert result.can_proceed_as_selected is True
    assert result.additional_documents == (ACQUISITION_DOCUMENT,)
    assert result.reason_documents_required is True


def test_non_resident_over_50000_and_over_5000_is_forced_to_documented():
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=False,
        amount_usd=Decimal("20000"),
        accumulated_usd=Decimal("40000"),
        residence_status="FOREIGN_RESIDENT",
    )
    assert result.forced_documented_reason is not None
    assert result.additional_documents == (ACQUISITION_DOCUMENT,)


def test_documented_selection_is_never_marked_forced():
    result = evaluate_payment_procedure(
        designated_bank_status="SELF",
        is_capital_transaction=False,
        is_documented=True,
        amount_usd=Decimal("35000"),
        accumulated_usd=Decimal("70000"),
    )
    assert result.forced_documented_reason is None


def test_capital_block_is_not_forced():
    """사후관리 대상 거래의 지정은행 요건은 증빙으로 바꿔도 해결되지 않으므로 불가 판정 그대로."""
    result = evaluate_payment_procedure(
        designated_bank_status="OTHER",
        is_capital_transaction=True,
        is_documented=False,
        amount_usd=Decimal("35000"),
        accumulated_usd=Decimal("70000"),
    )
    assert result.can_proceed_as_selected is False
    assert result.forced_documented_reason is None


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


def test_forced_reason_wording_reads_naturally():
    """증빙 전환 이유는 '…넘지만 …넘어'처럼 앞뒤가 어긋난 문장이 되지 않아야 한다."""
    cases = [
        dict(designated_bank_status="SELF", accumulated_usd=Decimal("50000"), residence_status="NON_RESIDENT"),
        dict(designated_bank_status="OTHER", accumulated_usd=Decimal("0"), residence_status="NON_RESIDENT"),
        dict(designated_bank_status="NONE", accumulated_usd=Decimal("0"), residence_status="FOREIGN_RESIDENT"),
        dict(designated_bank_status="SELF", accumulated_usd=Decimal("90000")),
    ]
    for case in cases:
        reason = evaluate_payment_procedure(
            is_capital_transaction=False, is_documented=False, amount_usd=Decimal("30000"), **case
        ).forced_documented_reason
        assert reason is not None
        assert "지만" not in reason
        assert "미지정이" not in reason
