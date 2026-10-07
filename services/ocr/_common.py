"""Vision 기반 OCR 구현체가 공유하는 프롬프트/파싱/정규화 로직.

``vision_ocr.py``(로컬 Ollama Vision)와 ``claude_ocr.py``(Anthropic API)는
모델 호출 방식만 다를 뿐 "이미지를 프롬프트와 함께 Vision-Language
모델에 보내고, 돌아온 JSON을 CustomerProfile/TransactionRequest로 변환한다"는
로직은 완전히 동일하다. 이 모듈에 그 공통 로직을 모아 중복 구현을 피한다.
"""

from __future__ import annotations

import base64
import io
import json
import re
import tempfile
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pydantic import ValidationError

from schemas.customer import CustomerProfile
from schemas.transaction import RecipientInfo, TransactionRequest
from services.ocr.base import OCRError, OCRExtractionResult
from utils.logging import get_logger

logger = get_logger(__name__)

SUPPORTED_SUFFIXES = {".jpg", ".jpeg", ".png", ".pdf"}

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


def rasterize_first_page(pdf_path: Path) -> tuple[Path, int]:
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


# ② 원본 미리보기 이미지의 긴 변(px)과 JPEG 품질. 화면에서 대조하기에 충분하고 응답이 너무 커지지 않는 값.
_PREVIEW_MAX_PX = 1400
_PREVIEW_JPEG_QUALITY = 82


def pdf_preview_data_url(pdf_path: Path) -> str | None:
    """PDF 첫 페이지를 ② 원본 미리보기용 JPEG data URL로 만든다. 실패하면 None.

    배포 화면은 PDF를 브라우저 내장 PDF 뷰어(iframe)로 보여 줬는데, 크롬의 "PDF 파일은 항상 다운로드"
    설정이나 뷰어 오류가 있으면 빈 칸이 된다. 이미지로 보내면 브라우저 설정과 관계없이 보인다.
    미리보기는 OCR을 돕는 부가 기능이라 실패해도 OCR 결과는 그대로 돌려준다.
    """

    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(pdf_path))
        try:
            page = pdf[0]
            width_pt, height_pt = page.get_size()
            image = page.render(scale=_PREVIEW_MAX_PX / max(width_pt, height_pt)).to_pil().convert("RGB")
        finally:
            pdf.close()
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=_PREVIEW_JPEG_QUALITY)
    except Exception as exc:  # noqa: BLE001 - 미리보기 실패가 OCR을 막지 않게 한다.
        logger.warning("PDF 미리보기 이미지를 만들지 못했습니다: %s", type(exc).__name__)
        return None
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


PROMPT = """\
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


def extract_json(text: str) -> dict:
    match = _JSON_BLOCK_RE.search(text)
    if not match:
        raise OCRError("Vision 모델 응답에서 JSON을 찾지 못했습니다.")
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise OCRError(f"Vision 모델 JSON 파싱 실패: {exc}") from exc


def normalize_enum_value(value: object, valid_values: set[str]) -> str | None:
    """Vision 모델이 스키마와 정확히 일치하지 않는 값(한글, 소문자, 여분의
    설명 등)을 돌려줘도 억지로 추측해서 매핑하지 않는다. 잘못 추측해 은행원을
    오도하는 것보다, 인식 실패로 보고 빈 값으로 남겨 화면에서 직접 선택하게
    하는 편이 안전하다(빈 값이면 ② 화면의 필수 선택 검증에 걸린다)."""
    if not isinstance(value, str):
        return None
    normalized = value.strip().upper()
    return normalized if normalized in valid_values else None


def normalize_amount(value: object) -> str | None:
    """Vision 모델이 자주 섞어 보내는 천단위 쉼표, 통화 기호/코드, 공백을
    제거해 ``Decimal``로 파싱 가능한 문자열로 정리한다. 그래도 숫자로 못
    바꾸면 ``None``을 반환해 필드를 비워두고 은행원이 직접 입력하게 한다
    (여기서 실패해도 OCR 전체를 실패시키지 않는다)."""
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


def build_extraction_result(
    data: dict, *, path: Path, page_count: int = 1
) -> OCRExtractionResult:
    """Vision 모델이 돌려준 dict를 검증/정규화해 ``OCRExtractionResult``로 변환한다.

    스키마와 맞지 않는 값(한글 enum, 쉼표 섞인 금액 등)은 필드별로 걸러
    빈 값 + 경고로 남기고, OCR 전체를 실패시키지 않는다.
    """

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

    customer_type = normalize_enum_value(data.get("customer_type"), _VALID_CUSTOMER_TYPES)
    _note_unrecognized("고객유형", data.get("customer_type"), customer_type)
    residence_status = normalize_enum_value(
        data.get("residence_status"), _VALID_RESIDENCE_STATUSES
    )
    _note_unrecognized("거주자구분", data.get("residence_status"), residence_status)
    recipient_type = normalize_enum_value(data.get("recipient_type"), _VALID_RECIPIENT_TYPES)
    _note_unrecognized("수취인유형", data.get("recipient_type"), recipient_type)
    remittance_amount = normalize_amount(data.get("remittance_amount"))
    _note_unrecognized("송금액", data.get("remittance_amount"), remittance_amount)

    # customer_type/residence_status는 스키마 기본값이 없는(Optional) 필드라,
    # 인식하지 못했을 때 None을 그대로 넘겨도 미인식 상태로 남는다 - 예전처럼
    # kwarg를 생략해 INDIVIDUAL/RESIDENT로 조용히 채워지지 않는다
    # (schemas/customer.py 참고).
    customer_kwargs: dict = {
        "customer_type": customer_type,
        "residence_status": residence_status,
        "name_ko": data.get("name_ko"),
        "name_eng": data.get("name_eng"),
        "identification_no": data.get("identification_no"),
        "account_number": data.get("account_number"),
    }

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
