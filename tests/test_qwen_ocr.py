"""Qwen Cloud OCR 테스트.

``QwenCloudOCRService.extract()`` 전체 흐름은 실제 Qwen Cloud 네트워크
호출이 필요해 결정론적 단위 테스트에 적합하지 않다(``tests/test_vision_ocr.py``의
설명과 같은 이유). 프롬프트/JSON 파싱/스키마 정규화 로직은
``services/ocr/_common.py``를 Vision OCR과 공유하므로 이미
``test_vision_ocr.py``에서 검증된다 - 여기서는 Qwen Cloud 고유 로직인
SSE 스트림 파싱과 API Key 검증만 확인한다(HTTP 호출 자체는 monkeypatch로
대체).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import config.settings as config_settings
import services.ocr.qwen_ocr as qwen_ocr_module
from services.ocr.base import OCRError
from services.ocr.qwen_ocr import QwenCloudOCRService, _image_to_data_url


def _fake_settings(**overrides) -> config_settings.Settings:
    overrides.setdefault("qwen_ocr_api_key", "test-key")
    return config_settings.Settings(**overrides)


class _FakeStreamResponse:
    """``requests.post(..., stream=True)``가 돌려주는 응답을 흉내낸다."""

    def __init__(self, lines: list[str]) -> None:
        self._lines = lines

    def raise_for_status(self) -> None:
        return None

    def iter_lines(self, decode_unicode: bool = True):
        return iter(self._lines)

    def close(self) -> None:
        return None


def _sse_lines(*contents: str) -> list[str]:
    """DashScope 호환 모드가 보내는 SSE(``data: {...}``) 라인을 만든다."""

    lines = [
        f"data: {json.dumps({'choices': [{'delta': {'content': content}}]})}"
        for content in contents
    ]
    lines.append("data: [DONE]")
    return lines


def test_qwen_ocr_requires_api_key(monkeypatch, tmp_path):
    monkeypatch.setattr(qwen_ocr_module, "get_settings", lambda: _fake_settings(qwen_ocr_api_key=""))
    service = QwenCloudOCRService()
    with pytest.raises(OCRError, match="QWEN_OCR_API_KEY"):
        service.extract(tmp_path / "sample.png")


def test_qwen_ocr_rejects_unsupported_file_suffix(monkeypatch, tmp_path):
    monkeypatch.setattr(qwen_ocr_module, "get_settings", lambda: _fake_settings())
    service = QwenCloudOCRService()
    with pytest.raises(OCRError, match="JPG/PNG"):
        service.extract(tmp_path / "sample.txt")


def test_qwen_ocr_accumulates_sse_content_chunks(monkeypatch, tmp_path):
    """SSE로 나뉘어 온 JSON 조각을 이어붙여 하나의 결과로 파싱한다."""

    monkeypatch.setattr(qwen_ocr_module, "get_settings", lambda: _fake_settings())
    payload = {
        "customer_type": "INDIVIDUAL",
        "residence_status": "RESIDENT",
        "name_ko": "홍길동",
        "remittance_amount": "12345000",
        "recipient_type": "CORPORATE",
        "recipient_country": "US",
    }
    # 실제 스트리밍처럼 JSON 텍스트를 여러 조각으로 쪼개 보낸다.
    raw = json.dumps(payload)
    split_at = len(raw) // 2
    sse_lines = _sse_lines(raw[:split_at], raw[split_at:])

    captured_requests: list[dict] = []

    def _fake_post(url, *, headers, json, stream, timeout):
        captured_requests.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return _FakeStreamResponse(sse_lines)

    monkeypatch.setattr(qwen_ocr_module.requests, "post", _fake_post)

    dummy_image = tmp_path / "sample.png"
    dummy_image.write_bytes(b"\x89PNG\r\n not a real png but never decoded")

    service = QwenCloudOCRService()
    result = service.extract(dummy_image)

    assert result.customer_profile.name_ko == "홍길동"
    assert result.customer_profile.customer_type.value == "INDIVIDUAL"
    assert result.transaction_request.recipient_info.recipient_country == "US"

    assert len(captured_requests) == 1
    request = captured_requests[0]
    assert request["url"].endswith("/chat/completions")
    assert request["headers"]["Authorization"] == "Bearer test-key"
    assert request["json"]["stream"] is True
    assert request["json"]["modalities"] == ["text"]


def test_qwen_ocr_raises_on_empty_response(monkeypatch, tmp_path):
    monkeypatch.setattr(qwen_ocr_module, "get_settings", lambda: _fake_settings())
    monkeypatch.setattr(
        qwen_ocr_module.requests,
        "post",
        lambda *a, **k: _FakeStreamResponse(["data: [DONE]"]),
    )

    dummy_image = tmp_path / "sample.png"
    dummy_image.write_bytes(b"not a real image")

    service = QwenCloudOCRService()
    with pytest.raises(OCRError, match="비어"):
        service.extract(dummy_image)


def test_image_to_data_url_embeds_base64_and_mime():
    path = Path(__file__).parent / "__qwen_ocr_fixture__.png"
    path.write_bytes(b"fake-bytes")
    try:
        data_url = _image_to_data_url(path)
        assert data_url.startswith("data:image/png;base64,")
    finally:
        path.unlink(missing_ok=True)
