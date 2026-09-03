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

import json
import re
import tempfile
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pydantic import ValidationError

from config.settings import get_settings
from schemas.customer import CustomerProfile
from schemas.transaction import RecipientInfo, TransactionRequest
from services.ocr.base import OCRExtractionResult, OCRError, OCRService
from services.ollama_client import build_ollama_client
from utils.logging import get_logger

logger = get_logger(__name__)

_SUPPORTED_SUFFIXES = {".jpg", ".jpeg", ".png", ".pdf"}

# PDF 첫 페이지를 렌더링할 배율. PDFium 기본 좌표계는 72DPI 기준이라 2.0배면
# 약 144DPI - 손글씨 인식에 충분하면서 과도하게 큰 이미지는 아니다.
_PDF_RENDER_SCALE = 2.0

# 렌더링 결과의 긴 쪽 최대 픽셀. 표준 A4/Letter 신청서라면 위 배율(2.0)로도
# 이 한도(1800px)를 넘지 않는다(A4 842pt*2.0=1684px, Letter 792pt*2.0=1584px).
# 하지만 실제로 스캐너가 페이지를 비정상적으로 크게 잡거나(예: A0급
# 캔버스에 낮은 DPI로 찍은 스캔) 원본 PDF 페이지 자체가 큰 경우, 배율을
# 그대로 곱하면 수천만 화소짜리 이미지가 나와 Vision 모델의 컨텍스트
# 크기를 훨씬 초과한다(모델은 DPI가 아니라 절대 픽셀 수로 토큰화하므로
# DPI가 낮아도 페이지가 크면 그만큼 토큰이 늘어난다). 렌더링 전에 페이지
# 크기를 먼저 확인해 이 한도를 넘지 않도록 배율을 낮춘다.
_MAX_RENDER_DIM_PX = 1800


def _rasterize_first_page(pdf_path: Path) -> tuple[Path, int]:
    """PDF 첫 페이지를 임시 PNG 파일로 렌더링하고 (경로, 전체 페이지 수)를 반환한다."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        page_count = len(pdf)
        page = pdf[0]
        width_pt, height_pt = page.get_size()
        scale = min(_PDF_RENDER_SCALE, _MAX_RENDER_DIM_PX / max(width_pt, height_pt))
        bitmap = page.render(scale=scale)
        image = bitmap.to_pil()
    finally:
        pdf.close()

    tmp_path = Path(tempfile.gettempdir()) / f"fixar_vision_ocr_{uuid.uuid4().hex}.png"
    image.save(tmp_path)
    return tmp_path, page_count


_PROMPT = """\
당신은 은행 창구에서 사용하는 외화송금신청서 OCR 보조 도구입니다.
첨부된 외화송금신청서 이미지를 읽고 아래 JSON 스키마와 정확히 동일한 키를
가진 JSON만 출력하세요. 값을 읽을 수 없으면 null을 사용하세요. 설명 문장을
절대 추가하지 마세요.

{
  "customer_type": "INDIVIDUAL 또는 CORPORATE",
  "residence_status": "RESIDENT, NON_RESIDENT, FOREIGN_RESIDENT 중 하나",
  "name_ko": "고객 한글명",
  "name_eng": "고객 영문명",
  "identification_no": "주민등록번호 또는 사업자번호",
  "account_number": "출금 계좌번호",
  "raw_transaction_purpose": "송금 목적/적요 원문",
  "remittance_currency": "통화 코드 (예: USD)",
  "remittance_amount": "송금 금액 (숫자만)",
  "recipient_type": "INDIVIDUAL 또는 CORPORATE",
  "recipient_name": "수취인명",
  "recipient_country": "수취국가 ISO 2자리 코드",
  "beneficiary_bank_name": "수취은행명",
  "swift_bic": "SWIFT BIC 코드"
}
"""

_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)

_VALID_CUSTOMER_TYPES = {"INDIVIDUAL", "CORPORATE"}
_VALID_RESIDENCE_STATUSES = {"RESIDENT", "NON_RESIDENT", "FOREIGN_RESIDENT"}
_VALID_RECIPIENT_TYPES = {"INDIVIDUAL", "CORPORATE"}

_AMOUNT_STRIP_RE = re.compile(r"[^\d.\-]")


def _extract_json(text: str) -> dict:
    match = _JSON_BLOCK_RE.search(text)
    if not match:
        raise OCRError("Vision 모델 응답에서 JSON을 찾지 못했습니다.")
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise OCRError(f"Vision 모델 JSON 파싱 실패: {exc}") from exc


def _normalize_enum_value(value: object, valid_values: set[str]) -> str | None:
    """Vision 모델이 스키마와 정확히 일치하지 않는 값(한글, 소문자, 여분의
    설명 등)을 돌려줘도 억지로 추측해서 매핑하지 않는다. 잘못 추측해 은행원을
    오도하는 것보다, 인식 실패로 보고 빈 값으로 남겨 화면에서 직접 선택하게
    하는 편이 안전하다(빈 값이면 ② 화면의 필수 선택 검증에 걸린다)."""
    if not isinstance(value, str):
        return None
    normalized = value.strip().upper()
    return normalized if normalized in valid_values else None


def _normalize_amount(value: object) -> str | None:
    """Vision 모델이 자주 섞어 보내는 천단위 쉼표, 통화 기호/코드, 공백을
    제거해 ``Decimal``로 파싱 가능한 문자열로 정리한다. 그래도 숫자로 못
    바꾸면 ``None``을 반환해 필드를 비워두고 은행원이 직접 입력하게 한다
    (여기서 실패해도 OCR 전체를 실패시키지 않는다 - 아래 41.53 참고)."""
    if value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        value = str(value)
    if not isinstance(value, str):
        return None
    cleaned = _AMOUNT_STRIP_RE.sub("", value)
    if not cleaned or cleaned in {"-", "."}:
        return None
    try:
        Decimal(cleaned)
    except InvalidOperation:
        return None
    return cleaned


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

        warnings = ["Vision 모델 인식 결과입니다. 반드시 원본 신청서와 대조 후 확정하세요."]

        def _note_unrecognized(field_label: str, raw_value: object, normalized: object) -> None:
            # 원본 값이 있었는데(공란이 아닌데) 정규화 결과가 비어버린 경우만
            # 별도 경고를 남긴다 - 원래 공란이었던 필드까지 매번 경고하면
            # 위 공통 경고와 중복되어 노이즈만 늘어난다.
            if raw_value and normalized is None:
                warnings.append(
                    f"{field_label} 인식 결과('{raw_value}')를 스키마 값으로 변환하지 못해 "
                    "비워뒀습니다. 직접 확인해 입력해주세요."
                )

        customer_type = _normalize_enum_value(data.get("customer_type"), _VALID_CUSTOMER_TYPES)
        _note_unrecognized("고객유형", data.get("customer_type"), customer_type)
        residence_status = _normalize_enum_value(
            data.get("residence_status"), _VALID_RESIDENCE_STATUSES
        )
        _note_unrecognized("거주자구분", data.get("residence_status"), residence_status)
        recipient_type = _normalize_enum_value(data.get("recipient_type"), _VALID_RECIPIENT_TYPES)
        _note_unrecognized("수취인유형", data.get("recipient_type"), recipient_type)
        remittance_amount = _normalize_amount(data.get("remittance_amount"))
        _note_unrecognized("송금액", data.get("remittance_amount"), remittance_amount)

        # customer_type/residence_status는 스키마 기본값이 있는 필드라, 인식하지
        # 못했을 때 kwarg 자체를 넘기지 않아야 기본값(INDIVIDUAL/RESIDENT)이
        # 적용된다 - None을 직접 넘기면 (Optional이 아니라서) pydantic 검증에
        # 실패해 OCR 전체가 예기치 못한 오류로 죽는다.
        customer_kwargs: dict = {
            "name_ko": data.get("name_ko"),
            "name_eng": data.get("name_eng"),
            "identification_no": data.get("identification_no"),
            "account_number": data.get("account_number"),
        }
        if customer_type is not None:
            customer_kwargs["customer_type"] = customer_type
        if residence_status is not None:
            customer_kwargs["residence_status"] = residence_status

        try:
            customer = CustomerProfile(**customer_kwargs)
            transaction = TransactionRequest(
                raw_transaction_purpose=data.get("raw_transaction_purpose"),
                remittance_currency=data.get("remittance_currency"),
                remittance_amount=remittance_amount,
                recipient_info=RecipientInfo(
                    recipient_type=recipient_type,
                    recipient_name=data.get("recipient_name"),
                    recipient_country=data.get("recipient_country"),
                    beneficiary_bank_name=data.get("beneficiary_bank_name"),
                    swift_bic=data.get("swift_bic"),
                ),
            )
        except ValidationError as exc:
            # 위에서 걸러낸 필드 외에 스키마가 바뀌는 등 예상 못한 값이 남아있을
            # 때의 최종 안전망 - "예기치 못한 오류"로 죽이지 않고 원인이 보이는
            # OCRError로 바꿔 화면에 그대로 노출한다.
            logger.exception("Vision 모델 응답을 스키마로 변환 실패")
            raise OCRError(f"Vision 모델 응답을 거래 정보로 변환하지 못했습니다: {exc}") from exc

        if page_count > 1:
            warnings.append(
                f"PDF {page_count}페이지 중 1페이지만 인식에 사용했습니다. "
                "2페이지 이후 내용은 반영되지 않았으니 필요하면 원본을 직접 확인하세요."
            )

        return OCRExtractionResult(
            customer_profile=customer,
            transaction_request=transaction,
            field_confidence={},
            warnings=warnings,
            source_file_name=path.name,
        )
