"""한국은행 ECOS 환율로 송금액을 미화(USD)로 환산한다.

④ 지급절차 판정의 무증빙 한도(건당 미화 5천불, 연간 누계 미화 10만불)는
미화 기준이라, 송금 통화가 USD가 아니면 먼저 미화로 환산해야 한다. 이 모듈은
한국은행 경제통계시스템(ECOS) Open API의 "주요국 통화의 대원화환율"(통계표
731Y001, 일별 매매기준율/재정된 매매기준율)을 받아 교차 환산한다.

    USD 환산액 = 송금액 × (원/해당통화 ÷ 표시 단위) ÷ 원/미국달러

- 인증키는 ``BOK_ECOS_API_KEY`` 환경변수로만 받는다. ECOS는 키를 URL 경로에
  넣으므로, 오류 메시지와 로그에 URL이 그대로 남지 않도록 키를 가린다.
- 통계표의 항목코드는 하드코딩하지 않고 항목 목록(StatisticItemList)을 받아
  항목명("원/유로", "원/일본엔(100엔)" 등)으로 찾는다.
- 주말·공휴일에는 값이 없으므로 최근 14일 범위에서 가장 최근 값을 쓴다.
- 환율은 기준일 단위로 프로세스 메모리에 캐시한다.

결과는 참고용이다. 실제 창구에서는 은행 고시 환율로 은행원이 최종 확인한다.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zoneinfo import ZoneInfo

import requests

from utils.logging import get_logger

logger = get_logger(__name__)

STAT_CODE = "731Y001"
"""ECOS 통계표 - 주요국 통화의 대원화환율(일별)."""

SOURCE_LABEL = "한국은행 ECOS 매매기준율"
LOOKBACK_DAYS = 14
KST = ZoneInfo("Asia/Seoul")

# 송금 통화 원문(OCR 결과나 은행원 입력) → ISO 코드.
CURRENCY_ALIASES: dict[str, str] = {
    "USD": "USD", "US$": "USD", "$": "USD", "달러": "USD", "미국달러": "USD", "미달러": "USD", "미화": "USD", "USDOLLAR": "USD",
    "EUR": "EUR", "€": "EUR", "유로": "EUR", "유로화": "EUR",
    "JPY": "JPY", "¥": "JPY", "엔": "JPY", "엔화": "JPY", "일본엔": "JPY",
    "CNY": "CNY", "CNH": "CNY", "RMB": "CNY", "위안": "CNY", "위안화": "CNY", "중국위안": "CNY",
    "GBP": "GBP", "£": "GBP", "파운드": "GBP", "영국파운드": "GBP",
    "CAD": "CAD", "캐나다달러": "CAD",
    "AUD": "AUD", "호주달러": "AUD",
    "NZD": "NZD", "뉴질랜드달러": "NZD",
    "CHF": "CHF", "스위스프랑": "CHF", "프랑": "CHF",
    "HKD": "HKD", "홍콩달러": "HKD",
    "SGD": "SGD", "싱가포르달러": "SGD",
    "SEK": "SEK", "스웨덴크로나": "SEK",
    "DKK": "DKK", "덴마크크로네": "DKK",
    "NOK": "NOK", "노르웨이크로네": "NOK",
    "THB": "THB", "바트": "THB", "태국바트": "THB",
    "MYR": "MYR", "링깃": "MYR", "링기트": "MYR",
    "IDR": "IDR", "루피아": "IDR",
    "PHP": "PHP", "페소": "PHP", "필리핀페소": "PHP",
    "INR": "INR", "인도루피": "INR",
    "VND": "VND", "동": "VND", "베트남동": "VND",
    "TWD": "TWD", "대만달러": "TWD",
    "AED": "AED", "디르함": "AED",
    "SAR": "SAR", "리얄": "SAR", "사우디리얄": "SAR",
    "KRW": "KRW", "원": "KRW", "원화": "KRW",
}

# ISO 코드 → ECOS 항목명에서 찾을 키워드(앞의 것부터 시도). "달러"처럼 여러
# 통화에 겹치는 말은 쓰지 않는다.
ECOS_NAME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "USD": ("미국달러",),
    "EUR": ("유로",),
    "JPY": ("일본엔", "엔"),
    "CNY": ("위안",),
    "GBP": ("파운드",),
    "CAD": ("캐나다달러",),
    "AUD": ("호주달러",),
    "NZD": ("뉴질랜드달러",),
    "CHF": ("스위스프랑",),
    "HKD": ("홍콩달러",),
    "SGD": ("싱가포르달러",),
    "SEK": ("스웨덴크로나",),
    "DKK": ("덴마크크로네",),
    "NOK": ("노르웨이크로네",),
    "THB": ("태국바트", "바트"),
    "MYR": ("링기트", "링깃"),
    "IDR": ("루피아",),
    "PHP": ("필리핀페소",),
    "INR": ("인도루피",),
    "VND": ("베트남동",),
    "TWD": ("대만달러",),
    "AED": ("디르함",),
    "SAR": ("사우디리얄", "리얄"),
}


class FxRateError(RuntimeError):
    """환율을 조회하거나 환산하지 못한 경우(메시지는 화면에 그대로 보여줌)."""


@dataclass(frozen=True)
class UsdConversion:
    currency: str
    amount: Decimal
    amount_usd: Decimal
    rate_to_usd: Decimal
    """해당 통화 1단위의 미화 환산율."""
    krw_per_unit: Decimal | None
    krw_per_usd: Decimal | None
    rate_date: date | None
    source: str


def normalize_currency(raw: str | None) -> str | None:
    """"유로", "eur", "USD $" 같은 원문을 ISO 3자리 코드로 바꾼다. 모르면 None."""

    if not raw:
        return None
    text = re.sub(r"[\s.,]", "", str(raw)).upper()
    if text in CURRENCY_ALIASES:
        return CURRENCY_ALIASES[text]
    for token in re.findall(r"[A-Z]{3}", text):
        if token in CURRENCY_ALIASES:
            return CURRENCY_ALIASES[token]
    letters = re.sub(r"[^A-Z가-힣]", "", text)
    return CURRENCY_ALIASES.get(letters)


def _item_unit(name: str) -> Decimal:
    """"원/일본엔(100엔)"처럼 100단위로 고시하는 항목의 단위를 읽는다."""

    match = re.search(r"\((\d+)", name)
    return Decimal(match.group(1)) if match else Decimal("1")


def _quantize(value: Decimal, places: str) -> Decimal:
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


class BokEcosRateService:
    """ECOS 대원화환율로 미화 환산을 하는 클라이언트."""

    def __init__(self, api_key: str, *, base_url: str = "https://ecos.bok.or.kr/api", timeout: int = 10) -> None:
        if not api_key:
            raise FxRateError("한국은행 ECOS 인증키(BOK_ECOS_API_KEY)가 설정되지 않았습니다.")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._items: dict[str, tuple[str, Decimal]] | None = None
        self._rates: dict[tuple[str, date], tuple[Decimal, date]] = {}
        self._lock = threading.Lock()

    # ---- ECOS 호출 ----
    def _get(self, path: str) -> dict:
        url = f"{self._base_url}/{path}"
        try:
            response = requests.get(url, timeout=self._timeout)
            response.raise_for_status()
            body = response.json()
        except requests.RequestException as exc:
            # 예외 메시지에 인증키가 든 URL이 들어갈 수 있어 가린다.
            detail = str(exc).replace(self._api_key, "***")
            logger.warning("ECOS 호출 실패: %s", detail)
            raise FxRateError("한국은행 ECOS 환율 서버에 연결하지 못했습니다.") from None
        except ValueError:
            raise FxRateError("한국은행 ECOS 응답을 해석하지 못했습니다.") from None
        if isinstance(body, dict) and "RESULT" in body:
            result = body["RESULT"] or {}
            raise FxRateError(f"한국은행 ECOS 오류({result.get('CODE', '-')}): {result.get('MESSAGE', '')}".strip())
        return body

    def _item_codes(self) -> dict[str, tuple[str, Decimal]]:
        if self._items is not None:
            return self._items
        body = self._get(f"StatisticItemList/{self._api_key}/json/kr/1/300/{STAT_CODE}")
        rows = (body.get("StatisticItemList") or {}).get("row") or []
        daily = [r for r in rows if (r.get("CYCLE") or "D") == "D"] or rows
        items: dict[str, tuple[str, Decimal]] = {}
        for currency, keywords in ECOS_NAME_KEYWORDS.items():
            for keyword in keywords:
                matches = [r for r in daily if keyword in re.sub(r"\s", "", r.get("ITEM_NAME") or "")]
                if matches:
                    # 같은 통화가 여러 항목이면 매매기준율 항목을 우선한다.
                    best = next((r for r in matches if "매매기준율" in (r.get("ITEM_NAME") or "")), matches[0])
                    items[currency] = (best["ITEM_CODE"], _item_unit(best.get("ITEM_NAME") or ""))
                    break
        if "USD" not in items:
            raise FxRateError("한국은행 ECOS 통계표에서 원/미국달러 항목을 찾지 못했습니다.")
        self._items = items
        return items

    def _latest_rate(self, item_code: str, today: date) -> tuple[Decimal, date]:
        key = (item_code, today)
        if key in self._rates:
            return self._rates[key]
        start = (today - timedelta(days=LOOKBACK_DAYS)).strftime("%Y%m%d")
        end = today.strftime("%Y%m%d")
        body = self._get(f"StatisticSearch/{self._api_key}/json/kr/1/100/{STAT_CODE}/D/{start}/{end}/{item_code}")
        rows = (body.get("StatisticSearch") or {}).get("row") or []
        latest: tuple[Decimal, date] | None = None
        for row in rows:
            try:
                value = Decimal(str(row.get("DATA_VALUE", "")).replace(",", ""))
                when = datetime.strptime(str(row.get("TIME")), "%Y%m%d").date()
            except (InvalidOperation, ValueError):
                continue
            if value > 0 and (latest is None or when > latest[1]):
                latest = (value, when)
        if latest is None:
            raise FxRateError("한국은행 ECOS에서 최근 환율 값을 받지 못했습니다.")
        self._rates[key] = latest
        return latest

    # ---- 공개 API ----
    def to_usd(self, currency_raw: str | None, amount: Decimal, *, today: date | None = None) -> UsdConversion:
        currency = normalize_currency(currency_raw)
        if currency is None:
            raise FxRateError(f"송금 통화 '{currency_raw or ''}'를 알 수 없어 미화로 환산하지 못했습니다.")
        if currency == "USD":
            return UsdConversion(currency, amount, amount, Decimal("1"), None, None, None, "USD")
        today = today or datetime.now(KST).date()
        with self._lock:
            items = self._item_codes()
            usd_code, _ = items["USD"]
            krw_per_usd, usd_date = self._latest_rate(usd_code, today)
            if currency == "KRW":
                krw_per_unit, rate_date = Decimal("1"), usd_date
            else:
                if currency not in items:
                    raise FxRateError(f"한국은행 ECOS 통계표에 {currency} 환율이 없습니다.")
                code, unit = items[currency]
                value, rate_date = self._latest_rate(code, today)
                krw_per_unit = value / unit
        rate_to_usd = krw_per_unit / krw_per_usd
        return UsdConversion(
            currency=currency,
            amount=amount,
            amount_usd=_quantize(amount * rate_to_usd, "0.01"),
            rate_to_usd=_quantize(rate_to_usd, "0.000001"),
            krw_per_unit=_quantize(krw_per_unit, "0.0001"),
            krw_per_usd=krw_per_usd,
            rate_date=min(rate_date, usd_date),
            source=SOURCE_LABEL,
        )


_service: BokEcosRateService | None = None
_service_lock = threading.Lock()


def get_fx_rate_service() -> BokEcosRateService | None:
    """설정에 ECOS 키가 있으면 공용 인스턴스를, 없으면 None을 반환한다."""

    global _service
    from config.settings import get_settings

    settings = get_settings()
    if not settings.bok_ecos_api_key:
        return None
    with _service_lock:
        if _service is None:
            _service = BokEcosRateService(
                settings.bok_ecos_api_key,
                base_url=settings.bok_ecos_base_url,
                timeout=settings.bok_ecos_timeout,
            )
    return _service


def convert_to_usd(currency_raw: str | None, amount: Decimal | None) -> tuple[UsdConversion | None, str | None]:
    """화면용 헬퍼. (환산 결과, 실패 사유) 중 하나를 채워 돌려준다."""

    if amount is None:
        return None, "송금액이 없습니다."
    currency = normalize_currency(currency_raw)
    if currency == "USD":
        return UsdConversion("USD", amount, amount, Decimal("1"), None, None, None, "USD"), None
    service = get_fx_rate_service()
    if service is None:
        return None, "환율 API가 설정되지 않아 자동 환산을 하지 않았습니다."
    try:
        return service.to_usd(currency_raw, amount), None
    except FxRateError as exc:
        return None, str(exc)
