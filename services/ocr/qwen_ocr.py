"""Qwen Cloud(Alibaba Cloud Model Studio/DashScope) Vision-Language 모델 기반 OCR.

로컬 Ollama Vision(``vision_ocr.py``)과 동일한 프롬프트/파싱/정규화 로직
(``services/ocr/_common.py``)을 그대로 쓰되, 호출 방식만 REST API(OpenAI
호환 Chat Completions, base64 이미지)로 바꾼 구현체다.

도입 배경: Vision OCR은 로컬 Ollama 프로세스가 반드시 필요한데, Ollama
Cloud는 Vision 모델을 제공하지 않아(``vision_ocr.py`` 참고) Streamlit
Cloud/Render 같은 배포 환경에서는 OCR만 동작하지 않는 문제가 있었다.
LLM 분석/RAG 임베딩처럼 OCR도 완전한 클라우드 API로 바꿔 이 문제를
해결한다. Qwen Cloud(https://www.qwencloud.com)는 Alibaba Cloud Model
Studio(DashScope)의 OpenAI 호환(``/compatible-mode/v1``) 엔드포인트를
그대로 제공하므로, 로컬 설치 없이 REST 호출만으로 동작한다.

제약:
    - Qwen-Omni 계열 모델은 DashScope 호환 모드에서 ``stream=True``가
      아니면 오류가 난다(공식 문서 명시). 여기서는 SSE(Server-Sent
      Events) 스트림을 직접 읽어 텍스트 조각을 이어붙인다 - Omni가 아닌
      모델(예: 기본값 ``qwen-vl-max``)에도 항상 스트리밍으로 요청하는데,
      정상 동작하며 모델별로 호출 코드를 분기하지 않아도 된다. 오디오
      출력은 필요 없으므로 ``modalities=["text"]``만 요청해 오디오 처리
      비용/지연을 피한다.
    - 이미지는 공개 URL이 아니라 로컬 파일이므로 ``image_url``에 공개
      URL 대신 ``data:<mime>;base64,...`` data URL을 그대로 담아 보낸다.
    - PDF 처리(첫 페이지만 인식)와 스키마 정규화는 Vision OCR과 동일하다.

.. note::
    기본 모델은 ``qwen2.5-omni-7b``가 아니라 ``qwen-vl-max``다(``config/
    settings.py``의 ``qwen_ocr_model`` 참고). 실제 손글씨 신청서 샘플로
    비교 검증한 결과 ``qwen2.5-omni-7b``(실시간 멀티모달 대화/음성용 모델)는
    ``customer_type``을 매번 잘못 판단하고 이름/계좌번호를 다른 필드의
    텍스트로 착각하는 등 문서 인식이 약했다. 문서/이미지 인식에 특화된
    ``qwen-vl-max``로 바꾸자 대부분 필드가 정확히 인식됐다(자세한 비교는
    프롬프트 md 8절·41.57 참고). ``qwen-vl-ocr``도 시도했으나 프롬프트의 필드
    설명 문구를 값으로 그대로 베끼는 문제가 있어(예전 ``llava``와 동일한
    패턴) 제외했다.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import requests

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


def _image_to_data_url(image_path: Path) -> str:
    mime = _MIME_TYPES.get(image_path.suffix.lower(), "image/png")
    encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


class QwenCloudOCRService(OCRService):
    """Qwen Cloud(DashScope 호환 모드) Vision-Language 모델을 이용한 OCR."""

    def __init__(self) -> None:
        settings = get_settings()
        self._api_key = (settings.qwen_ocr_api_key or "").strip()
        self._base_url = settings.qwen_ocr_base_url.rstrip("/")
        self._model = settings.qwen_ocr_model
        self._timeout = settings.qwen_ocr_timeout

    def _require_key(self) -> None:
        if not self._api_key:
            raise OCRError(
                ".env의 QWEN_OCR_API_KEY가 비어 있습니다. "
                "https://www.qwencloud.com 에서 발급받은 API Key를 입력해주세요."
            )

    def _call_model(self, image_path: Path) -> str:
        self._require_key()
        payload = {
            "model": self._model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": PROMPT},
                        {
                            "type": "image_url",
                            "image_url": {"url": _image_to_data_url(image_path)},
                        },
                    ],
                }
            ],
            # 오디오 출력은 필요 없다 - 생략하면 모델에 따라 기본값으로
            # ["text","audio"]를 써 불필요한 지연/비용이 생길 수 있다.
            "modalities": ["text"],
            # Qwen-Omni 계열은 호환 모드에서 stream=False면 오류가 난다
            # (Alibaba Cloud 공식 문서: "stream must be set to True").
            "stream": True,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        try:
            response = requests.post(
                f"{self._base_url}/chat/completions",
                headers=headers,
                json=payload,
                stream=True,
                timeout=self._timeout,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            logger.exception("Qwen Cloud Vision OCR 호출 실패")
            raise OCRError(f"Qwen Cloud Vision 모델 호출에 실패했습니다: {exc}") from exc

        chunks: list[str] = []
        try:
            for raw_line in response.iter_lines(decode_unicode=True):
                if not raw_line or not raw_line.startswith("data:"):
                    continue
                data = raw_line[len("data:") :].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = event.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if isinstance(content, str):
                    chunks.append(content)
                elif isinstance(content, list):
                    # 일부 모델/버전은 delta.content를
                    # [{"type": "text", "text": "..."}] 형태로 보낸다.
                    for part in content:
                        if isinstance(part, dict) and isinstance(part.get("text"), str):
                            chunks.append(part["text"])
        finally:
            response.close()

        content = "".join(chunks).strip()
        if not content:
            raise OCRError("Qwen Cloud Vision 모델 응답이 비어 있습니다.")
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
