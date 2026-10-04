"""처리 로그 표시 형식 - 한국 시간 변환, 금액 소수점."""

from datetime import datetime, timezone
from decimal import Decimal

from frontend.processing_log import _format_amount
from utils.kst import format_kst


def test_format_kst_converts_aware_utc_to_korea_time():
    # PostgreSQL은 시간대가 붙은 UTC 값을 돌려준다.
    assert format_kst(datetime(2026, 9, 30, 15, 30, tzinfo=timezone.utc)) == "2026-10-01 00:30"


def test_format_kst_treats_naive_value_as_utc():
    # SQLite는 시간대 없는 UTC 값을 돌려준다.
    assert format_kst(datetime(2026, 9, 30, 1, 5)) == "2026-09-30 10:05"


def test_format_kst_empty_value():
    assert format_kst(None) == "-"


def test_format_amount_keeps_meaningful_decimals_only():
    assert _format_amount(Decimal("30000.00")) == "30,000"
    assert _format_amount(Decimal("30000.50")) == "30,000.5"
    assert _format_amount(Decimal("1234.56")) == "1,234.56"
    assert _format_amount(Decimal("100")) == "100"
    assert _format_amount(None) == "-"
