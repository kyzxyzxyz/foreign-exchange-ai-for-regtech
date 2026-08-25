"""OCR 텍스트 줄 → 신청서 필드 규칙 기반 매퍼.

PaddleOCR 같은 범용 텍스트 인식 엔진은 이미지에서 텍스트 "줄"만 인식할 뿐,
그 줄이 신청서의 어떤 필드(고객명/금액/SWIFT 등)인지는 알려주지 않는다.
이 모듈은 신청서에 흔히 쓰이는 라벨 근처에서 값을 찾거나, 형식이 뚜렷한
값(주민등록번호, SWIFT BIC, 통화 등)은 패턴 매칭으로 찾아 초안을 구성한다.

완벽한 정확도를 목표로 하지 않는다. OCR 결과는 항상 은행원이 원본과
대조하여 확인/수정하는 것을 전제로 한 초안이다(섹션 3).

PaddleOCR 등 외부 엔진에 대한 의존 없이 이 매핑 로직만 단위 테스트할 수
있도록 별도 모듈로 분리했다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from schemas.customer import CustomerProfile
from schemas.transaction import RecipientInfo, TransactionRequest


@dataclass
class OcrLine:
    text: str
    confidence: float


_SWIFT_RE = re.compile(r"\b[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?\b")
_CURRENCY_RE = re.compile(r"\b(USD|EUR|JPY|KRW|CNY|GBP|VND|THB|HKD|SGD|AED|CHF|CAD|AUD)\b")
_AMOUNT_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{4,}(?:\.\d+)?")
_RRN_RE = re.compile(r"\b\d{6}-\d{7}\b")  # 주민등록번호
_BIZ_RE = re.compile(r"\b\d{3}-\d{2}-\d{5}\b")  # 사업자등록번호
_ACCOUNT_RE = re.compile(r"\b\d[\d-]{9,}\d\b")  # 계좌번호(하이픈 포함 10자리 이상)
_COUNTRY_CODE_RE = re.compile(r"\b[A-Z]{2}\b")
_CORPORATE_RE = re.compile(r"CORPORAT|법인|사업자|주식회사|유한회사|\(주\)|\(유\)|㈜")

_NAME_KO_LABELS = ["성명", "고객명", "신청인", "예금주"]
_NAME_EN_LABELS = ["NAME", "APPLICANT"]
_PURPOSE_LABELS = ["송금목적", "목적", "PURPOSE", "적요", "DETAILS OF PAYMENT", "DETAILS"]
_RECIPIENT_LABELS = ["수취인", "BENEFICIARY", "RECEIVER"]
_BANK_LABELS = ["수취은행", "BANK NAME", "BENEFICIARY BANK", "은행명"]
_SWIFT_LABELS = ["SWIFT", "BIC"]
_COUNTRY_LABELS = ["국가", "COUNTRY"]
_ACCOUNT_LABELS = ["계좌번호", "출금계좌", "ACCOUNT"]

_ALL_LABELS = (
    _NAME_KO_LABELS
    + _NAME_EN_LABELS
    + _PURPOSE_LABELS
    + _RECIPIENT_LABELS
    + _BANK_LABELS
    + _SWIFT_LABELS
    + _COUNTRY_LABELS
    + _ACCOUNT_LABELS
)


def _find_after_label(lines: list[str], labels: list[str]) -> str | None:
    """"라벨: 값" 또는 표 레이아웃(라벨 다음 줄이 값)에서 값을 찾는다."""

    for i, line in enumerate(lines):
        upper = line.upper()
        for label in labels:
            label_upper = label.upper()
            if label_upper not in upper:
                continue
            idx = upper.find(label_upper)
            rest = line[idx + len(label) :].strip(" :\t·-")
            if rest and not any(other.upper() in rest.upper() for other in _ALL_LABELS):
                return rest
            if i + 1 < len(lines):
                nxt = lines[i + 1].strip()
                if nxt and not any(other.upper() in nxt.upper() for other in _ALL_LABELS):
                    return nxt
    return None


def _find_pattern(text: str, pattern: re.Pattern) -> str | None:
    match = pattern.search(text)
    return match.group(0) if match else None


def _find_currency_amount(full_text: str) -> tuple[str | None, str | None]:
    currency = _find_pattern(full_text, _CURRENCY_RE)
    amount = None
    if currency:
        idx = full_text.find(currency)
        window = full_text[idx + len(currency) : idx + len(currency) + 40]
        match = _AMOUNT_RE.search(window)
        if match:
            amount = match.group(0)
    if amount is None:
        candidates = _AMOUNT_RE.findall(full_text)
        if candidates:
            amount = max(candidates, key=lambda c: float(c.replace(",", "")))
    return currency, amount


def _confidence_for(value: str, ocr_lines: list[OcrLine]) -> float:
    for line in ocr_lines:
        if value in line.text:
            return round(line.confidence, 2)
    return 0.5


def map_lines_to_ocr_fields(
    ocr_lines: list[OcrLine],
) -> tuple[CustomerProfile, TransactionRequest, dict[str, float], list[str]]:
    """OCR로 인식된 텍스트 줄 목록을 신청서 데이터 구조 초안으로 변환한다."""

    lines = [ln.text for ln in ocr_lines if ln.text.strip()]
    full_text = "\n".join(lines)

    name_ko = _find_after_label(lines, _NAME_KO_LABELS)
    name_eng = _find_after_label(lines, _NAME_EN_LABELS)
    identification_no = _find_pattern(full_text, _RRN_RE) or _find_pattern(full_text, _BIZ_RE)
    account_number = _find_after_label(lines, _ACCOUNT_LABELS) or _find_pattern(full_text, _ACCOUNT_RE)

    customer_type = "CORPORATE" if _CORPORATE_RE.search(full_text.upper()) else "INDIVIDUAL"
    residence_status = "NON_RESIDENT" if re.search(r"비거주자|NON-RESIDENT", full_text.upper()) else "RESIDENT"

    customer = CustomerProfile(
        customer_type=customer_type,
        residence_status=residence_status,
        name_ko=name_ko,
        name_eng=name_eng,
        identification_no=identification_no,
        account_number=account_number,
    )

    purpose = _find_after_label(lines, _PURPOSE_LABELS)
    currency, amount = _find_currency_amount(full_text)
    recipient_name = _find_after_label(lines, _RECIPIENT_LABELS)
    bank_name = _find_after_label(lines, _BANK_LABELS)

    swift_raw = _find_after_label(lines, _SWIFT_LABELS) or _find_pattern(full_text, _SWIFT_RE)
    swift = None
    if swift_raw:
        match = _SWIFT_RE.search(swift_raw.strip().upper())
        swift = match.group(0) if match else None

    country_raw = _find_after_label(lines, _COUNTRY_LABELS)
    country = None
    if country_raw:
        match = _COUNTRY_CODE_RE.search(country_raw.upper())
        country = match.group(0) if match else country_raw.strip()[:2].upper() or None

    transaction = TransactionRequest(
        raw_transaction_purpose=purpose,
        remittance_currency=currency,
        remittance_amount=amount.replace(",", "") if amount else None,
        recipient_info=RecipientInfo(
            recipient_type="CORPORATE",
            recipient_name=recipient_name,
            recipient_country=country,
            beneficiary_bank_name=bank_name,
            swift_bic=swift,
        ),
    )

    field_confidence: dict[str, float] = {}
    warnings: list[str] = []
    for field_name, value in [
        ("name_ko", name_ko),
        ("identification_no", identification_no),
        ("raw_transaction_purpose", purpose),
        ("remittance_amount", amount),
        ("beneficiary_bank_name", bank_name),
        ("swift_bic", swift),
    ]:
        if value:
            field_confidence[field_name] = _confidence_for(str(value), ocr_lines)
        else:
            warnings.append(f"'{field_name}' 항목을 자동으로 찾지 못했습니다. 원본을 보고 직접 입력해주세요.")

    return customer, transaction, field_confidence, warnings
