"""PaddleOCR 연동 테스트.

실제 PaddleOCR 엔진(무거운 모델 다운로드/추론)에 의존하지 않고, 텍스트→필드
매핑 로직(``text_field_mapper``)과 지원하지 않는 파일 형식 처리만 검증한다.
PaddleOCR 엔진 자체의 실제 인식 동작은 수동으로 확인했다(코드 주석 참고).
"""

from __future__ import annotations

import pytest

from services.ocr.base import OCRError
from services.ocr.paddle_ocr import PaddleOCRService
from services.ocr.text_field_mapper import OcrLine, map_lines_to_ocr_fields


def test_map_lines_extracts_name_and_swift_and_amount():
    lines = [
        OcrLine(text="성명: 홍길동", confidence=0.99),
        OcrLine(text="SWIFT: BKTRUS33XXX", confidence=0.98),
        OcrLine(text="USD 150,000", confidence=0.97),
    ]
    customer, transaction, field_confidence, warnings = map_lines_to_ocr_fields(lines)

    assert customer.name_ko == "홍길동"
    assert transaction.recipient_info.swift_bic == "BKTRUS33XXX"
    assert transaction.remittance_currency == "USD"
    assert transaction.remittance_amount == 150000
    assert field_confidence["name_ko"] == 0.99
    assert field_confidence["swift_bic"] == 0.98


def test_map_lines_flags_missing_fields_with_warnings():
    lines = [OcrLine(text="아무 관련 없는 텍스트", confidence=0.9)]
    _customer, _transaction, _field_confidence, warnings = map_lines_to_ocr_fields(lines)

    assert any("swift_bic" in w for w in warnings)
    assert any("remittance_amount" in w for w in warnings)


def test_map_lines_detects_corporate_customer():
    lines = [OcrLine(text="신청인: (주)ABC상사", confidence=0.95)]
    customer, _transaction, _fc, _warnings = map_lines_to_ocr_fields(lines)
    assert customer.customer_type.value == "CORPORATE"


def test_map_lines_detects_resident_registration_number():
    lines = [OcrLine(text="850101-1234567", confidence=0.9)]
    customer, _transaction, _fc, _warnings = map_lines_to_ocr_fields(lines)
    assert customer.identification_no == "850101-1234567"


def test_paddle_ocr_service_rejects_unsupported_file_type():
    with pytest.raises(OCRError):
        PaddleOCRService().extract("application.pdf")
