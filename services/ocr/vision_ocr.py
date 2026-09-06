"""Ollama Vision 모델 기반 실제 OCR 구현.

별도의 상용 OCR API 대신, LLM과 동일하게 Ollama의 이미지 인식 모델
(``OLLAMA_VISION_MODEL``)을 사용하여 외화송금신청서 이미지/PDF를 구조화된
JSON으로 추출한다.

권장 모델: ``qwen2.5vl``. 실제 한글 손글씨 서식(빈칸에 직접 작성한 예시)으로
``llava``와 비교 검증한 결과, ``llava``는 이미지를 제대로 읽지 못하고 위
프롬프트의 필드 설명 문구를 그대로 베껴 쓰는 문제가 있었다(예:
``name_ko`` 값이 실제 이름이 아니라 "고객 한글명" 그대로). ``qwen2.5vl``은
같은 이미지에서 이름/주민번호/계좌번호/SWIFT까지 거의 전부 정확히
추출했고, PaddleOCR(``OCR_MODE=paddle``, 같은 이미지 기준 수 분 소요)보다
훨씬 빠르다(10~30초 내외). 자세한 비교 결과는 프롬프트 파일 섹션 41.17
참고.

로컬 Ollama(또는 Ollama가 설치된 서버)가 반드시 필요해 Streamlit
Cloud/Render처럼 별도 GPU/Ollama 프로세스를 띄울 수 없는 배포 환경에서는
동작하지 않는다 - 그런 환경에서는 ``OCR_MODE=qwen_cloud``(REST API만
필요한 ``services/ocr/qwen_ocr.py``)를 대신 쓴다.

프롬프트/JSON 파싱/스키마 정규화 로직은 ``qwen_ocr.py``와 공유하며
``services/ocr/_common.py``에 있다(중복 구현 방지).

제약:
    - 이미지 파일(JPG/PNG) 또는 PDF를 지원한다. PDF는 ``pypdfium2``로 첫
      페이지만 이미지로 변환한 뒤 Vision 모델에 넘긴다(poppler 등 시스템
      패키지 불필요 - PDFium 바이너리를 함께 배포함). 여러 페이지가 있으면
      1페이지 외 내용은 인식에 반영되지 않으므로 경고를 덧붙인다(외화송금
      신청서는 1페이지에 필요한 정보가 모두 있고 2페이지는 무관한 내용이라
      - 섹션 9 참고 - 실사용에는 문제가 없다).
    - Vision 모델의 인식 결과는 참고용이며, 은행원이 원본과 반드시 대조
      해야 한다(섹션 3의 OCR 처리 원칙과 동일).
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
from services.ollama_client import build_ollama_client
from utils.logging import get_logger

logger = get_logger(__name__)


class VisionOCRService(OCRService):
    """Ollama Vision 모델을 이용한 실제 OCR 구현."""

    def __init__(self) -> None:
        settings = get_settings()
        self._client = build_ollama_client(
            settings,
            host=settings.ollama_vision_base_url,
            api_key=settings.ollama_vision_api_key,
        )
        self._model = settings.ollama_vision_model
        self._num_ctx = settings.ollama_vision_num_ctx

    def extract(self, file_path: str | Path) -> OCRExtractionResult:
        path = Path(file_path)
        if path.suffix.lower() not in _SUPPORTED_SUFFIXES:
            raise OCRError(
                f"Vision OCR은 이미지 파일(JPG/PNG) 또는 PDF만 지원합니다: {path.suffix}. "
                "다른 형식이면 Mock 모드를 사용하거나 지원되는 형식으로 변환해 업로드하세요."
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
                raise OCRError(f"Ollama Vision 모델 호출에 실패했습니다: {exc}") from exc
        finally:
            if temp_image_path is not None:
                temp_image_path.unlink(missing_ok=True)

        content = response["message"]["content"]
        data = _extract_json(content)
        return build_extraction_result(data, path=path, page_count=page_count)
