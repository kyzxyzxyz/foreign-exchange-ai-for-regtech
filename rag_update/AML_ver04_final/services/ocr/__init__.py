"""OCR Service 팩토리.

1순위 Claude Vision → 2순위 로컬 Ollama Vision → 3순위 Mock(파일명 예시 결과) 순서로
신청서를 읽는다(``services/fallback.py``, ``OCR_MODE``). 결과에는 실제로 쓴 순위를
``engine``에 담고, 대체됐으면 ``warnings`` 맨 앞에 안내를 넣는다. Mock 결과는 실제 신청서
내용이 아니므로 원본을 보고 직접 확인·입력하라는 경고를 붙인다.

.. note::
    이전에는 PaddleOCR(``OCR_MODE=paddle``) 모드도 있었으나, 실제 서식으로
    Vision(``qwen2.5vl``)과 비교한 결과 속도/정확도 모두 크게 뒤처져 제거했다
    (섹션 41.18 참고).
"""

from __future__ import annotations

from pathlib import Path

from config.settings import get_settings
from services import fallback, local_ollama
from services.ocr.base import OCRError, OCRExtractionResult, OCRService

MOCK_OCR_WARNING = (
    "⚠️ Mock(예시) 결과입니다. 실제 신청서를 읽은 값이 아니므로 원본을 보고 모든 항목을 직접 확인·입력하세요."
)


def ocr_tiers() -> list[fallback.Tier[OCRService]]:
    settings = get_settings()

    def claude() -> OCRService:
        from services.ocr.claude_ocr import ClaudeOCRService

        return ClaudeOCRService()

    def vision() -> OCRService:
        from services.ocr.vision_ocr import VisionOCRService

        return VisionOCRService()

    def mock() -> OCRService:
        from services.ocr.mock_ocr import MockOCRService

        return MockOCRService()

    return [
        fallback.Tier(
            "api", f"{settings.claude_ocr_model} (Claude)",
            lambda: bool((settings.claude_ocr_api_key or "").strip()), claude,
        ),
        fallback.Tier(
            "local", f"로컬 {settings.local_vision_model} (Ollama)",
            lambda: local_ollama.has_model(settings.local_vision_model), vision,
        ),
        fallback.Tier("mock", "Mock 예시", lambda: True, mock),
    ]


class FallbackOCRService(OCRService):
    def extract(self, file_path: str | Path) -> OCRExtractionResult:
        try:
            result, attempt = fallback.run(
                get_settings().ocr_mode, ocr_tiers(), lambda svc: svc.extract(file_path), what="OCR"
            )
        except fallback.AllTiersFailed as exc:
            raise OCRError(
                "신청서를 읽을 수 있는 OCR이 없습니다. CLAUDE_OCR_API_KEY 또는 로컬 Ollama 설치를 확인하고, "
                "그동안은 은행원이 직접 입력해주세요."
            ) from exc
        notices = []
        if attempt.tier.key == "mock":
            notices.append(MOCK_OCR_WARNING)
        elif attempt.fell_back:
            notices.append(f"Claude Vision을 쓸 수 없어 로컬 Ollama Vision으로 읽었습니다(사용: {attempt.tier.label}). 원본과 꼭 대조하세요.")
        return result.model_copy(update={"engine": attempt.tier.label, "warnings": notices + list(result.warnings)})


def get_ocr_service() -> OCRService:
    return FallbackOCRService()
