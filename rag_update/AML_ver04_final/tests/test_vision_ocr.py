"""Vision OCR의 PDF 지원 테스트.

``VisionOCRService.extract()`` 전체 흐름은 실제 Ollama Vision 모델 호출이
필요해(무겁고 네트워크 의존적) 결정론적 단위 테스트에 적합하지 않다 -
``tests/test_integration_flow.py``의 설명과 같은 이유로 여기서도 실제 모델
호출 없이 확인 가능한 부분(지원 확장자, PDF 래스터화)만 테스트한다. 실제
Vision 모델 호출은 수동으로 확인했다(프롬프트 파일 섹션 41.23 참고).
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from services.ocr.vision_ocr import (
    _SUPPORTED_SUFFIXES,
    VisionOCRService,
    _normalize_amount,
    _normalize_enum_value,
    _rasterize_first_page,
)

_BLANK_FORM = Path("data/forms/하나은행_외화송금신청서_3-09-0131.pdf")


def test_vision_ocr_supports_pdf_suffix():
    assert ".pdf" in _SUPPORTED_SUFFIXES
    assert ".jpg" in _SUPPORTED_SUFFIXES
    assert ".png" in _SUPPORTED_SUFFIXES


def test_rasterize_first_page_returns_image_and_page_count():
    tmp_path, page_count = _rasterize_first_page(_BLANK_FORM)
    try:
        assert tmp_path.exists()
        assert tmp_path.suffix == ".png"
        # data/forms/README.md에 문서화된 실제 서식 페이지 수(2페이지) 기준.
        assert page_count == 2

        from PIL import Image

        with Image.open(tmp_path) as image:
            width, height = image.size
        assert width > 0 and height > 0
    finally:
        tmp_path.unlink(missing_ok=True)


def test_normalize_enum_value_accepts_case_and_whitespace_variants():
    assert _normalize_enum_value(" individual ", {"INDIVIDUAL", "CORPORATE"}) == "INDIVIDUAL"


def test_normalize_enum_value_rejects_unrecognized_value():
    # 스키마와 안 맞는 값(한글, 오탈자 등)은 추측하지 않고 None으로 남긴다.
    assert _normalize_enum_value("개인", {"INDIVIDUAL", "CORPORATE"}) is None
    assert _normalize_enum_value(None, {"INDIVIDUAL", "CORPORATE"}) is None


def test_normalize_amount_strips_thousands_separators_and_currency_text():
    assert _normalize_amount("12,345,000") == "12345000"
    assert _normalize_amount("USD 1,000.50") == "1000.50"


def test_normalize_amount_rejects_unparseable_value():
    assert _normalize_amount("금액 미상") is None
    assert _normalize_amount(None) is None


def test_extract_falls_back_instead_of_crashing_on_malformed_fields(tmp_path, monkeypatch):
    """Vision 모델이 스키마와 안 맞는 값(한글 enum, 쉼표 포함 금액)을 반환해도
    pydantic ValidationError로 죽지 않고, 해당 필드만 비워둔 채 경고와 함께
    정상적으로 결과를 반환해야 한다(이전에는 프론트엔드에서 "OCR 분석 중
    예기치 못한 오류가 발생했습니다"로만 표시되고 원인을 알 수 없었다)."""

    service = VisionOCRService()
    fake_content = json.dumps(
        {
            "customer_type": "개인",
            "residence_status": "resident",
            "name_ko": "홍길동",
            "remittance_amount": "12,345,000",
            "recipient_type": "법인",
            "recipient_country": "US",
        }
    )
    monkeypatch.setattr(
        service._client, "chat", lambda **kwargs: {"message": {"content": fake_content}}
    )

    dummy_image = tmp_path / "sample.jpg"
    dummy_image.write_bytes(b"not a real image - chat() is mocked so this is never read")

    result = service.extract(dummy_image)

    assert result.customer_profile.customer_type is None  # 인식 실패는 기본값이 아니라 미인식(None)으로 남는다
    assert result.customer_profile.name_ko == "홍길동"
    # "12,345,000"처럼 쉼표가 섞여도 정상 파싱되므로 경고 없이 값이 채워진다.
    assert result.transaction_request.remittance_amount == Decimal("12345000")
    assert result.transaction_request.recipient_info.recipient_type is None
    assert result.transaction_request.recipient_info.recipient_country == "US"
    assert any("고객유형" in w for w in result.warnings)
    assert any("수취인유형" in w for w in result.warnings)
    assert not any("송금액" in w for w in result.warnings)
