"""로컬 Ollama Vision 모델 기반 OCR (OCR 2순위).

Claude Vision(1순위)을 쓸 수 없을 때 이 PC의 Ollama Vision 모델(``LOCAL_VISION_MODEL``,
기본 ``qwen2.5vl``)로 신청서 이미지/PDF를 읽는다.

``qwen2.5vl``은 실제 한글 손글씨 서식에서 이름·주민번호·계좌번호·SWIFT까지 거의
정확히 읽었고, ``llava``는 프롬프트의 필드 설명을 그대로 베끼는 문제가 있어 고르지
않았다(섹션 41.17). 첫 호출은 모델을 메모리에 올리느라 1분 넘게 걸릴 수 있다.

PDF는 ``pypdfium2``로 첫 페이지만 이미지로 바꿔 넘긴다. 프롬프트·JSON 파싱·스키마
정규화는 ``claude_ocr.py``와 함께 ``services/ocr/_common.py``를 쓴다. 인식 결과는
참고용이며 은행원이 원본과 대조해야 한다.
"""

from __future__ import annotations

from pathlib import Path

from config.settings import get_settings
from services.ocr._common import (
    PROMPT as _PROMPT,
    SUPPORTED_SUFFIXES as _SUPPORTED_SUFFIXES,
    build_extraction_result,
    extract_json as _extract_json,
    normalize_amount as _normalize_amount,
    normalize_enum_value as _normalize_enum_value,
    rasterize_first_page as _rasterize_first_page,
)
from services.ocr.base import OCRExtractionResult, OCRError, OCRService
from services import local_ollama
from utils.logging import get_logger

logger = get_logger(__name__)


class VisionOCRService(OCRService):
    """로컬 Ollama Vision 모델을 이용한 OCR."""

    def __init__(self) -> None:
        settings = get_settings()
        self._client = local_ollama.client()
        self._model = settings.local_vision_model
        self._num_ctx = settings.local_vision_num_ctx

    def extract(self, file_path: str | Path) -> OCRExtractionResult:
        path = Path(file_path)
        if path.suffix.lower() not in _SUPPORTED_SUFFIXES:
            raise OCRError(
                f"Vision OCR은 이미지 파일(JPG/PNG) 또는 PDF만 지원합니다: {path.suffix}. "
                "지원되는 형식으로 변환해 업로드하세요."
            )

        image_path = path
        temp_image_path: Path | None = None
        page_count = 1
        if path.suffix.lower() == ".pdf":
            try:
                temp_image_path, page_count = _rasterize_first_page(path)
            except Exception as exc:  # noqa: BLE001
                logger.exception("PDF 래스터화 실패")
                raise OCRError(f"PDF를 이미지로 변환하지 못했습니다: {exc}") from exc
            image_path = temp_image_path

        try:
            try:
                response = self._client.chat(
                    model=self._model,
                    messages=[
                        {
                            "role": "user",
                            "content": _PROMPT,
                            "images": [str(image_path)],
                        }
                    ],
                    # 지정하지 않으면 모델/서버 기본 컨텍스트 크기(흔히 4096)를
                    # 쓰는데, 이미지 인코딩 토큰만으로 이를 넘기기 쉬워
                    # "exceed_context_size_error"가 난다. 명시적으로 키운다.
                    options={"num_ctx": self._num_ctx},
                )
            except Exception as exc:  # noqa: BLE001 - Ollama 클라이언트 예외를 통일된 오류로 변환
                logger.exception("Vision OCR 호출 실패")
                raise OCRError(f"로컬 Ollama Vision 모델 호출에 실패했습니다: {exc}") from exc
        finally:
            if temp_image_path is not None:
                temp_image_path.unlink(missing_ok=True)

        content = response["message"]["content"]
        data = _extract_json(content)
        return build_extraction_result(data, path=path, page_count=page_count)
