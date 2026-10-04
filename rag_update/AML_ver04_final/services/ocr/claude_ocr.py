"""Claude(Anthropic Messages API) Vision 기반 OCR.

로컬 Ollama Vision(``vision_ocr.py``)과 동일한
프롬프트/파싱/정규화 로직(``services/ocr/_common.py``)을 그대로 쓰고, 모델
호출 부분만 Anthropic 공식 Python SDK로 바꾼 구현체다.

키와 접속 주소는 모두 환경변수(``CLAUDE_OCR_*``)로만 받는다. 테스트 기간에는
SSAFY GMS 같은 프록시 키를 쓰고, 제출 시에는 코드 수정 없이 Anthropic 직접
발급 키로 바꿀 수 있도록 하기 위함이다(``config/settings.py`` 참고).

제약:
    - PDF는 Vision OCR과 동일하게 첫 페이지만 이미지로 변환해 보낸다.
    - Messages API는 이미지 한 장의 크기에 상한이 있어, 휴대폰 사진처럼 큰
      이미지는 보내기 전에 긴 변 기준으로 축소한다(``_prepare_image``).
    - Opus 4.8은 ``thinking``을 생략하면 생각 과정 없이 바로 답한다. OCR은
      단순 추출이라 속도/비용을 위해 생략한다. ``temperature``와 assistant
      prefill은 이 모델에서 400 오류가 나므로 보내지 않는다.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

import anthropic
from PIL import Image

from config.settings import get_settings
from services.ocr._common import (
    PROMPT,
    SUPPORTED_SUFFIXES,
    build_extraction_result,
    extract_json,
    rasterize_first_page,
)
from services.ocr.base import OCRError, OCRExtractionResult, OCRService
from utils.logging import get_logger

logger = get_logger(__name__)

_MIME_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}

# PDF 래스터화 상한(_common._MAX_RENDER_DIM_PX)과 맞춘 긴 변 상한. 이보다 크면
# 인식 정확도는 거의 그대로인데 토큰(비용)과 전송량만 늘어난다.
_MAX_IMAGE_DIM_PX = 1800
# API의 이미지 크기 상한(약 5MB)보다 여유 있게 잡은 원본 바이트 상한.
_MAX_IMAGE_BYTES = 3_500_000


def _prepare_image(image_path: Path) -> tuple[str, str]:
    """이미지를 (media_type, base64 문자열)로 만든다. 크면 축소해 JPEG로 보낸다."""

    raw = image_path.read_bytes()
    media_type = _MIME_TYPES.get(image_path.suffix.lower(), "image/png")
    try:
        with Image.open(io.BytesIO(raw)) as image:
            too_large = max(image.size) > _MAX_IMAGE_DIM_PX or len(raw) > _MAX_IMAGE_BYTES
            if too_large:
                image = image.convert("RGB")
                image.thumbnail((_MAX_IMAGE_DIM_PX, _MAX_IMAGE_DIM_PX))
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=90)
                raw = buffer.getvalue()
                media_type = "image/jpeg"
    except OSError:
        # 이미지로 열 수 없으면 원본 그대로 보내고, 판단은 API 오류 메시지에 맡긴다.
        logger.warning("이미지를 열지 못해 원본 그대로 전송합니다: %s", image_path.name)
    return media_type, base64.standard_b64encode(raw).decode("utf-8")


class ClaudeOCRService(OCRService):
    """Anthropic Messages API(Claude Vision)를 이용한 OCR."""

    def __init__(self) -> None:
        settings = get_settings()
        self._api_key = (settings.claude_ocr_api_key or "").strip()
        self._model = settings.claude_ocr_model
        base_url = (settings.claude_ocr_base_url or "").strip() or None
        # 키가 비어 있어도 서비스 객체 생성은 성공해야 한다(화면에서 모드
        # 표시 등). 실제 호출 직전에 _require_key()로 안내 메시지를 낸다.
        credentials = (
            {"auth_token": self._api_key or "missing"}
            if settings.claude_ocr_auth_header == "bearer"
            else {"api_key": self._api_key or "missing"}
        )
        self._client = anthropic.Anthropic(
            **credentials,
            base_url=base_url,
            timeout=float(settings.claude_ocr_timeout),
            max_retries=2,
        )

    def _require_key(self) -> None:
        if not self._api_key:
            raise OCRError(
                ".env의 CLAUDE_OCR_API_KEY가 비어 있습니다. "
                "GMS 키 또는 Anthropic API 키를 입력해주세요."
            )

    def _call_model(self, image_path: Path) -> str:
        self._require_key()
        media_type, data = _prepare_image(image_path)
        try:
            response = self._client.messages.create(
                model=self._model,
                max_tokens=16000,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {"type": "base64", "media_type": media_type, "data": data},
                            },
                            {"type": "text", "text": PROMPT},
                        ],
                    }
                ],
            )
        except anthropic.AuthenticationError as exc:
            raise OCRError(
                "Claude API 인증에 실패했습니다. CLAUDE_OCR_API_KEY와 "
                "CLAUDE_OCR_BASE_URL/CLAUDE_OCR_AUTH_HEADER 조합을 확인하세요."
            ) from exc
        except anthropic.RateLimitError as exc:
            raise OCRError("Claude API 호출 한도를 초과했습니다. 잠시 후 다시 시도하세요.") from exc
        except anthropic.APIStatusError as exc:
            logger.exception("Claude Vision OCR 호출 실패")
            raise OCRError(f"Claude Vision 모델 호출에 실패했습니다 (HTTP {exc.status_code}).") from exc
        except anthropic.APIConnectionError as exc:
            logger.exception("Claude Vision OCR 연결 실패")
            raise OCRError("Claude API 서버에 연결하지 못했습니다. 접속 주소와 네트워크를 확인하세요.") from exc

        if response.stop_reason == "refusal":
            raise OCRError("모델이 이 이미지 처리를 거절했습니다. 은행원이 직접 입력해주세요.")
        content = "".join(block.text for block in response.content if block.type == "text").strip()
        if not content:
            raise OCRError("Claude Vision 모델 응답이 비어 있습니다.")
        return content

    def extract(self, file_path: str | Path) -> OCRExtractionResult:
        path = Path(file_path)
        if path.suffix.lower() not in SUPPORTED_SUFFIXES:
            raise OCRError(
                f"Vision OCR은 이미지 파일(JPG/PNG) 또는 PDF만 지원합니다: {path.suffix}. "
                "다른 형식이면 Mock 모드를 사용하거나 지원되는 형식으로 변환해 업로드하세요."
            )

        image_path = path
        temp_image_path: Path | None = None
        page_count = 1
        if path.suffix.lower() == ".pdf":
            try:
                temp_image_path, page_count = rasterize_first_page(path)
            except Exception as exc:  # noqa: BLE001
                logger.exception("PDF 래스터화 실패")
                raise OCRError(f"PDF를 이미지로 변환하지 못했습니다: {exc}") from exc
            image_path = temp_image_path

        try:
            content = self._call_model(image_path)
        finally:
            if temp_image_path is not None:
                temp_image_path.unlink(missing_ok=True)

        data = extract_json(content)
        return build_extraction_result(data, path=path, page_count=page_count)
