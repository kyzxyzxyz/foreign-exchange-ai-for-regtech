"""PaddleOCR 기반 실제 OCR 구현 (섹션 8).

PaddleOCR로 이미지에서 텍스트 줄을 인식한 뒤, ``text_field_mapper`` 의 규칙
기반 매핑으로 CustomerProfile/TransactionRequest 초안을 구성한다.

.. note::
    실제 서식으로 ``OCR_MODE=vision``(``qwen2.5vl``)과 비교 검증한 결과,
    PaddleOCR은 처리 시간이 훨씬 길고(같은 이미지 기준 수 분 vs vision
    10~30초) 라벨이 밀집된 실제 서식에서 필드 매핑 정확도도 크게 떨어졌다
    (41.12/41.17 참고). Ollama를 쓸 수 있는 환경이면 ``vision`` 모드를
    권장하며, PaddleOCR은 Ollama 없이 완전히 오프라인으로 동작해야 하는
    경우의 대안으로 남겨둔다.

버전/환경 참고:
    이 프로젝트를 확인한 환경(Windows CPU)에서는 PaddleOCR의 oneDNN(MKL-DNN)
    가속 경로가 일부 모델 조합에서 크래시했다
    (``NotImplementedError: ConvertPirAttribute2RuntimeAttribute...``).
    ``enable_mkldnn=False`` 로 비활성화하면 정상 동작을 확인했다 - 속도는
    약간 느려지지만 정확도에는 영향이 없다.

    ``paddleocr>=3.x`` 는 구버전(``.ocr()``, 리스트 기반) API 대신
    ``.predict()`` (Result 객체, ``result.json["res"]["rec_texts"]``) 를
    사용하므로 이 모듈은 신버전 API를 기준으로 작성했다.

제약:
    - 이미지 파일(JPG/PNG) 또는 PDF를 지원한다. PDF는 PaddleOCR이 내부적으로
      쓰는 paddlex의 ``PDFReader``(pypdfium2 기반)가 페이지별로 이미지로
      변환해 처리하므로 별도 전처리 없이 그대로 넘기면 된다. 여러 페이지가
      있으면 페이지마다 인식된 텍스트 줄을 전부 합쳐서 필드 매핑에 쓴다
      (페이지 구분 없이 하나의 텍스트로 취급 - 서로 다른 페이지의 라벨/값이
      섞일 수 있으니 은행원 확인이 특히 중요하다).
    - PDF는 페이지 수만큼 전체 파이프라인(문서방향 판별→왜곡보정→줄방향
      판별→검출→인식)을 반복하므로 이미지 1장보다 오래 걸린다. 큰 이미지/
      다중 페이지 PDF는 CPU 환경에서 수 분 이상 걸릴 수 있다(섹션 41.15
      참고).
    - PaddleOCR 엔진은 최초 호출 시 모델 가중치를 다운로드하며(수백MB, 인터넷
      필요) 다소 시간이 걸릴 수 있다. 프로세스 내에서 한 번만 초기화되도록
      캐시한다.
"""

from __future__ import annotations

from pathlib import Path

from config.settings import get_settings
from services.ocr.base import OCRError, OCRExtractionResult, OCRService
from services.ocr.text_field_mapper import OcrLine, map_lines_to_ocr_fields
from utils.logging import get_logger

logger = get_logger(__name__)

_SUPPORTED_SUFFIXES = {".jpg", ".jpeg", ".png", ".pdf"}

_engine = None  # 프로세스 내 캐시 (모델 재로딩 방지)


def _get_engine():
    global _engine
    if _engine is None:
        try:
            from paddleocr import PaddleOCR
        except ImportError as exc:
            raise OCRError(
                "PaddleOCR 라이브러리가 설치되어 있지 않습니다. "
                "requirements.txt의 paddleocr/paddlepaddle을 설치해주세요."
            ) from exc

        settings = get_settings()
        logger.info(
            "PaddleOCR 엔진 초기화 중 (lang=%s)... 최초 실행 시 모델 다운로드로 시간이 걸릴 수 있습니다.",
            settings.paddleocr_lang,
        )
        init_kwargs: dict = {
            "lang": settings.paddleocr_lang,
            # Windows CPU 환경에서 oneDNN 가속 경로가 일부 모델 조합에서
            # 크래시하는 문제를 우회한다 (환경별로 다를 수 있음).
            "enable_mkldnn": False,
        }
        if settings.paddleocr_use_gpu:
            init_kwargs["device"] = "gpu"

        try:
            _engine = PaddleOCR(**init_kwargs)
        except Exception as exc:  # noqa: BLE001
            logger.exception("PaddleOCR 엔진 초기화 실패")
            raise OCRError(f"PaddleOCR 엔진을 초기화하지 못했습니다: {exc}") from exc
    return _engine


class PaddleOCRService(OCRService):
    """PaddleOCR 텍스트 인식 + 규칙 기반 필드 매핑."""

    def extract(self, file_path: str | Path) -> OCRExtractionResult:
        path = Path(file_path)
        if path.suffix.lower() not in _SUPPORTED_SUFFIXES:
            raise OCRError(
                f"PaddleOCR은 이미지 파일(JPG/PNG) 또는 PDF만 지원합니다: {path.suffix}. "
                "다른 형식이면 Mock 모드를 사용하거나 지원되는 형식으로 변환해 업로드하세요."
            )

        engine = _get_engine()
        try:
            results = list(engine.predict(str(path)))
        except OCRError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("PaddleOCR 처리 실패")
            raise OCRError(f"PaddleOCR 인식에 실패했습니다: {exc}") from exc

        lines: list[OcrLine] = []
        for page_result in results:
            res = page_result.json.get("res", {}) if hasattr(page_result, "json") else {}
            texts = res.get("rec_texts") or []
            scores = res.get("rec_scores") or []
            for text, score in zip(texts, scores):
                if text and text.strip():
                    lines.append(OcrLine(text=text.strip(), confidence=float(score)))

        if not lines:
            raise OCRError(
                "이미지에서 텍스트를 인식하지 못했습니다. 해상도가 낮거나 글씨가 흐릿할 수 있습니다."
            )

        customer, transaction, field_confidence, warnings = map_lines_to_ocr_fields(lines)
        warnings.insert(
            0,
            "PaddleOCR로 인식한 텍스트를 규칙 기반으로 필드에 매핑한 초안입니다. "
            "실제 신청서 레이아웃에 따라 오인식/누락이 있을 수 있으니 원본과 반드시 대조하세요.",
        )

        return OCRExtractionResult(
            customer_profile=customer,
            transaction_request=transaction,
            field_confidence=field_confidence,
            warnings=warnings,
            source_file_name=path.name,
        )
