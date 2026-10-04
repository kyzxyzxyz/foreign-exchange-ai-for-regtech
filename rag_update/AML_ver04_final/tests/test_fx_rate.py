"""한국은행 ECOS 미화 환산(services/fx_rate.py) 테스트.

실제 ECOS를 호출하지 않고 requests.get을 가짜 응답으로 바꿔 검증한다.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import requests

from services import fx_rate
from services.fx_rate import BokEcosRateService, FxRateError, normalize_currency

KEY = "TESTKEY123"

ITEM_LIST = {
    "StatisticItemList": {
        "list_total_count": 5,
        "row": [
            {"STAT_CODE": "731Y001", "ITEM_CODE": "0000001", "ITEM_NAME": "원/미국달러(매매기준율)", "CYCLE": "D"},
            {"STAT_CODE": "731Y001", "ITEM_CODE": "0000002", "ITEM_NAME": "원/일본엔(100엔)", "CYCLE": "D"},
            {"STAT_CODE": "731Y001", "ITEM_CODE": "0000003", "ITEM_NAME": "원/유로", "CYCLE": "D"},
            {"STAT_CODE": "731Y001", "ITEM_CODE": "0000053", "ITEM_NAME": "원/위안(매매기준율)", "CYCLE": "D"},
            {"STAT_CODE": "731Y001", "ITEM_CODE": "0000003", "ITEM_NAME": "원/유로", "CYCLE": "M"},
        ],
    }
}

RATES = {
    "0000001": [("20260925", "1380.00"), ("20260926", "1400.00")],
    "0000002": [("20260926", "950.00")],
    "0000003": [("20260924", "1500.00"), ("20260926", "1610.00")],
}


class FakeResponse:
    def __init__(self, body):
        self._body = body

    def raise_for_status(self):
        return None

    def json(self):
        return self._body


@pytest.fixture
def calls(monkeypatch):
    seen: list[str] = []

    def fake_get(url, timeout):
        seen.append(url)
        parts = url.split("/")
        if "StatisticItemList" in parts:
            return FakeResponse(ITEM_LIST)
        code = parts[-1]
        if code not in RATES:
            return FakeResponse({"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}})
        rows = [{"TIME": t, "DATA_VALUE": v, "ITEM_CODE1": code} for t, v in RATES[code]]
        return FakeResponse({"StatisticSearch": {"list_total_count": len(rows), "row": rows}})

    monkeypatch.setattr(fx_rate.requests, "get", fake_get)
    return seen


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("EUR", "EUR"), ("유로", "EUR"), (" eur ", "EUR"), ("USD $", "USD"), ("달러", "USD"), ("엔화", "JPY"), ("위안", "CNY"), ("???", None), ("", None)],
)
def test_normalize_currency(raw, expected):
    assert normalize_currency(raw) == expected


def test_eur_is_converted_with_latest_rate(calls):
    service = BokEcosRateService(KEY)
    result = service.to_usd("유로", Decimal("10000"), today=date(2026, 9, 29))
    # 10,000 EUR × 1,610원 ÷ 1,400원 = 11,500 USD
    assert result.currency == "EUR"
    assert result.amount_usd == Decimal("11500.00")
    assert result.krw_per_usd == Decimal("1400.00")
    assert result.rate_date == date(2026, 9, 26)
    assert any("/731Y001/D/20260915/20260929/0000003" in url for url in calls)


def test_hundred_unit_currency_is_divided(calls):
    service = BokEcosRateService(KEY)
    result = service.to_usd("JPY", Decimal("1000000"), today=date(2026, 9, 29))
    # 1,000,000엔 × (950원 ÷ 100) ÷ 1,400원 = 6,785.71 USD
    assert result.amount_usd == Decimal("6785.71")


def test_usd_needs_no_api_call(calls):
    result = BokEcosRateService(KEY).to_usd("USD", Decimal("3000"))
    assert result.amount_usd == Decimal("3000")
    assert calls == []


def test_rates_and_items_are_cached(calls):
    service = BokEcosRateService(KEY)
    service.to_usd("EUR", Decimal("1"), today=date(2026, 9, 29))
    first = len(calls)
    service.to_usd("EUR", Decimal("2"), today=date(2026, 9, 29))
    assert len(calls) == first


def test_unknown_or_missing_currency_raises(calls):
    service = BokEcosRateService(KEY)
    with pytest.raises(FxRateError):
        service.to_usd("???", Decimal("1"))
    with pytest.raises(FxRateError, match="GBP"):
        service.to_usd("GBP", Decimal("1"), today=date(2026, 9, 29))


def test_ecos_error_message_is_passed_through(monkeypatch):
    monkeypatch.setattr(
        fx_rate.requests,
        "get",
        lambda url, timeout: FakeResponse({"RESULT": {"CODE": "INFO-100", "MESSAGE": "인증키가 유효하지 않습니다."}}),
    )
    with pytest.raises(FxRateError, match="INFO-100"):
        BokEcosRateService(KEY).to_usd("EUR", Decimal("1"))


def test_connection_error_hides_api_key(monkeypatch):
    def boom(url, timeout):
        raise requests.ConnectionError(f"failed: {url}")

    monkeypatch.setattr(fx_rate.requests, "get", boom)
    with pytest.raises(FxRateError) as excinfo:
        BokEcosRateService(KEY).to_usd("EUR", Decimal("1"))
    assert KEY not in str(excinfo.value)


def test_convert_to_usd_without_key_reports_reason(monkeypatch):
    monkeypatch.setattr(fx_rate, "get_fx_rate_service", lambda: None)
    conversion, error = fx_rate.convert_to_usd("EUR", Decimal("100"))
    assert conversion is None
    assert "직접 입력" in error or "설정" in error
    conversion, error = fx_rate.convert_to_usd("USD", Decimal("100"))
    assert conversion.amount_usd == Decimal("100") and error is None
