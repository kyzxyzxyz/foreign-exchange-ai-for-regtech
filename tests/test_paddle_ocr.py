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
        PaddleOCRService().extract("application.gif")


def test_paddle_ocr_supports_pdf_suffix():
    """PDF는 paddlex의 PDFReader(pypdfium2 기반)가 페이지별로 처리할 수 있어
    지원 대상에 포함되어야 한다(실제 엔진 호출 없이 확장자 검사만 확인)."""

    from services.ocr.paddle_ocr import _SUPPORTED_SUFFIXES

    assert ".pdf" in _SUPPORTED_SUFFIXES


def test_map_lines_detects_individual_recipient_by_default():
    """수취인란에 법인 표시가 없으면 recipient_type이 하드코딩된 CORPORATE가
    아니라 INDIVIDUAL로 잡혀야 한다 (실사용 중 발견된 회귀 - 개인 수취인이
    전부 법인으로 잘못 표시되던 문제)."""

    lines = [
        OcrLine(text="수취인: JOHN SMITH", confidence=0.95),
        OcrLine(text="수취은행: CHASE BANK N.A.", confidence=0.95),
    ]
    _customer, transaction, _fc, _warnings = map_lines_to_ocr_fields(lines)
    assert transaction.recipient_info.recipient_type.value == "INDIVIDUAL"


def test_map_lines_detects_corporate_recipient():
    lines = [OcrLine(text="수취인: (주)ABC상사", confidence=0.95)]
    _customer, transaction, _fc, _warnings = map_lines_to_ocr_fields(lines)
    assert transaction.recipient_info.recipient_type.value == "CORPORATE"


def test_map_lines_account_number_fallback_does_not_capture_rrn():
    """'계좌번호' 라벨을 인식하지 못했을 때, 주민등록번호가 계좌번호 필드로
    잘못 들어가면 안 된다(개인정보가 엉뚱한 필드에 채워지는 문제)."""

    lines = [
        OcrLine(text="성명: 홍길동", confidence=0.99),
        OcrLine(text="850101-1234567", confidence=0.9),
    ]
    customer, _transaction, _fc, _warnings = map_lines_to_ocr_fields(lines)
    assert customer.identification_no == "850101-1234567"
    assert customer.account_number is None


def test_map_lines_account_number_fallback_still_works_for_real_account():
    lines = [
        OcrLine(text="성명: 홍길동", confidence=0.99),
        OcrLine(text="1002-345-678901", confidence=0.9),
    ]
    customer, _transaction, _fc, _warnings = map_lines_to_ocr_fields(lines)
    assert customer.account_number == "1002-345-678901"


def test_map_lines_swift_skips_reimbursing_bank_field():
    """하나은행 실제 서식(외화송금신청서, 3-09-0131)에는 SWIFT/은행코드
    라벨이 두 번 나온다: ①결제은행(송금인이 지정 안 하면 은행이 임의로
    정하는 중계은행) ②받으실분 거래은행(실제 수취은행). ①이 문서 앞쪽에
    먼저 나와서, 문맥 구분 없이 라벨만 보면 엉뚱한 중계은행 코드가 수취은행
    SWIFT로 잘못 채워진다."""

    lines = [
        OcrLine(text="결제은행", confidence=0.95),
        OcrLine(text="은행코드(SWIFT BIC)", confidence=0.9),
        OcrLine(text="DEUTDEFFXXX", confidence=0.85),  # 결제은행 코드 - 잡히면 안 됨
        OcrLine(text="받으실분 거래은행", confidence=0.95),
        OcrLine(text="은행코드(BANK CODE)", confidence=0.9),
        OcrLine(text="BKTRUS33XXX", confidence=0.85),  # 실제 수취은행 코드
    ]
    _customer, transaction, _fc, _warnings = map_lines_to_ocr_fields(lines)
    assert transaction.recipient_info.swift_bic == "BKTRUS33XXX"


def test_map_lines_account_number_skips_recipient_account_field():
    """같은 서식에 계좌번호 라벨이 여러 번 나온다: 보내는분(송금인) 계좌번호와
    수취인 계좌번호. 수취인 계좌번호가 문서 앞쪽에 먼저 나오면, 우리
    스키마(RecipientInfo)에는 수취인 계좌번호를 담을 자리가 없어서 송금인
    본인 계좌번호 필드에 수취인 계좌번호가 잘못 들어갈 위험이 있다."""

    lines = [
        OcrLine(text="수취인 계좌번호(BNF's A/C No.)", confidence=0.9),
        OcrLine(text="9876-543-210", confidence=0.85),  # 수취인 계좌 - 잡히면 안 됨
        OcrLine(text="보내는분 계좌번호(A/C NO)", confidence=0.9),
        OcrLine(text="1002-345-678901", confidence=0.85),  # 실제 송금인 계좌
    ]
    customer, _transaction, _fc, _warnings = map_lines_to_ocr_fields(lines)
    assert customer.account_number == "1002-345-678901"
