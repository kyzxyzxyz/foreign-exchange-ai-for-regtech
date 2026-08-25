"""OCR Service 팩토리.

``config.settings.Settings.ocr_mode`` 값에 따라 Mock/PaddleOCR/Vision 구현을
선택한다. UI/다른 서비스는 이 팩토리를 통해서만 OCRService를 얻는다.
"""

from __future__ import annotations

from config.settings import get_settings
from services.ocr.base import OCRService


def get_ocr_service() -> OCRService:
    settings = get_settings()

    if settings.ocr_mode == "paddle":
        from services.ocr.paddle_ocr import PaddleOCRService

        return PaddleOCRService()

    if settings.ocr_mode == "vision":
        from services.ocr.vision_ocr import VisionOCRService

        return VisionOCRService()

    from services.ocr.mock_ocr import MockOCRService

    return MockOCRService()
