"""Claude Vision OCR 테스트.

``ClaudeOCRService.extract()`` 전체 흐름은 실제 네트워크 호출이 필요해
결정론적 단위 테스트에 적합하지 않다.
프롬프트/JSON 파싱/스키마 정규화 로직은 ``services/ocr/_common.py``를 공유하므로
이미 ``test_vision_ocr.py``에서 검증된다 - 여기서는 Claude 고유 로직인 키/접속
주소 설정, 요청 형식, 이미지 축소, 오류 처리만 확인한다(API 호출은
monkeypatch로 대체).
"""

from __future__ import annotations

import base64
import io
import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from PIL import Image

import config.settings as config_settings
import services.ocr.claude_ocr as claude_ocr_module
from services.ocr.base import OCRError
from services.ocr.claude_ocr import ClaudeOCRService, _prepare_image


def _fake_settings(**overrides) -> config_settings.Settings:
    overrides.setdefault("claude_ocr_api_key", "test-key")
    return config_settings.Settings(**overrides)


def _use_settings(monkeypatch, **overrides) -> None:
    monkeypatch.setattr(claude_ocr_module, "get_settings", lambda: _fake_settings(**overrides))


def _text_response(text: str, stop_reason: str = "end_turn") -> SimpleNamespace:
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=text)],
    )


def _write_png(path, size=(40, 30)) -> None:
    Image.new("RGB", size, "white").save(path, format="PNG")


def _status_error(cls, status_code: int):
    request = httpx2.Request("POST", "https://example.test/v1/messages")
    response = httpx2.Response(status_code, request=request)
    return cls("error", response=response, body=None)


def test_claude_ocr_requires_api_key(monkeypatch, tmp_path):
    _use_settings(monkeypatch, claude_ocr_api_key="")
    with pytest.raises(OCRError, match="CLAUDE_OCR_API_KEY"):
        ClaudeOCRService().extract(tmp_path / "sample.png")


def test_claude_ocr_rejects_unsupported_file_suffix(monkeypatch, tmp_path):
    _use_settings(monkeypatch)
    with pytest.raises(OCRError, match="JPG/PNG"):
        ClaudeOCRService().extract(tmp_path / "sample.txt")


def test_claude_ocr_uses_official_endpoint_when_base_url_is_empty(monkeypatch):
    """제출용 Anthropic 직접 키로 바꿀 때는 주소를 비우기만 하면 된다."""

    _use_settings(monkeypatch, claude_ocr_base_url="")
    client = ClaudeOCRService()._client
    assert str(client.base_url).rstrip("/") == "https://api.anthropic.com"
    assert client.api_key == "test-key"


def test_claude_ocr_uses_proxy_base_url_and_bearer_header(monkeypatch):
    """GMS 같은 프록시는 주소와 인증 헤더 형식만 설정으로 바꾼다."""

    _use_settings(
        monkeypatch,
        claude_ocr_base_url="https://proxy.example.test/anthropic",
        claude_ocr_auth_header="bearer",
    )
    client = ClaudeOCRService()._client
    assert str(client.base_url).startswith("https://proxy.example.test/anthropic")
    assert client.auth_token == "test-key"


def test_claude_ocr_sends_image_then_prompt_and_parses_json(monkeypatch, tmp_path):
    _use_settings(monkeypatch, claude_ocr_model="claude-opus-4-8")
    payload = {
        "customer_type": "INDIVIDUAL",
        "residence_status": "RESIDENT",
        "name_ko": "홍길동",
        "remittance_amount": "12345000",
        "recipient_type": "CORPORATE",
        "recipient_country": "US",
    }
    captured: list[dict] = []

    service = ClaudeOCRService()

    def _fake_create(**kwargs):
        captured.append(kwargs)
        return _text_response(f"```json\n{json.dumps(payload, ensure_ascii=False)}\n```")

    monkeypatch.setattr(service._client.messages, "create", _fake_create)

    image = tmp_path / "sample.png"
    _write_png(image)
    result = service.extract(image)

    assert result.customer_profile.name_ko == "홍길동"
    assert result.customer_profile.customer_type.value == "INDIVIDUAL"
    assert result.transaction_request.recipient_info.recipient_country == "US"

    request = captured[0]
    assert request["model"] == "claude-opus-4-8"
    # Opus 4.8에서 400이 나는 파라미터는 보내지 않는다.
    assert "temperature" not in request and "thinking" not in request
    content = request["messages"][0]["content"]
    assert [block["type"] for block in content] == ["image", "text"]
    assert content[0]["source"]["media_type"] == "image/png"


def test_prepare_image_downscales_large_images(tmp_path):
    big = tmp_path / "photo.png"
    _write_png(big, size=(4000, 3000))
    media_type, data = _prepare_image(big)
    assert media_type == "image/jpeg"
    with Image.open(io.BytesIO(base64.b64decode(data))) as resized:
        assert max(resized.size) == 1800


def test_prepare_image_keeps_small_images_as_is(tmp_path):
    small = tmp_path / "small.png"
    _write_png(small)
    media_type, data = _prepare_image(small)
    assert media_type == "image/png"
    assert base64.b64decode(data) == small.read_bytes()


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (_status_error(anthropic.AuthenticationError, 401), "인증에 실패"),
        (_status_error(anthropic.RateLimitError, 429), "호출 한도"),
        (_status_error(anthropic.InternalServerError, 500), "HTTP 500"),
    ],
)
def test_claude_ocr_maps_api_errors_to_ocr_error(monkeypatch, tmp_path, error, message):
    _use_settings(monkeypatch)
    service = ClaudeOCRService()

    def _raise(**_kwargs):
        raise error

    monkeypatch.setattr(service._client.messages, "create", _raise)
    image = tmp_path / "sample.png"
    _write_png(image)
    with pytest.raises(OCRError, match=message):
        service.extract(image)


def test_claude_ocr_raises_on_refusal(monkeypatch, tmp_path):
    _use_settings(monkeypatch)
    service = ClaudeOCRService()
    monkeypatch.setattr(
        service._client.messages, "create", lambda **_k: _text_response("", stop_reason="refusal")
    )
    image = tmp_path / "sample.png"
    _write_png(image)
    with pytest.raises(OCRError, match="거절"):
        service.extract(image)
