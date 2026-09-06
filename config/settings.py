"""애플리케이션 전역 설정.

모든 환경변수는 이 모듈을 통해서만 읽는다. 다른 모듈에서 ``os.environ``을
직접 참조하지 않고 ``from config.settings import get_settings`` 를 사용한다.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# 프로젝트 루트 (이 파일 기준 상위 디렉토리)
BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """.env / 환경변수에서 로드되는 설정값.

    실제 값이 없을 경우에도 프로토타입이 Mock 모드로 동작할 수 있도록
    모든 필드에 안전한 기본값을 둔다.
    """

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- 실행 모드 ----
    llm_mode: Literal["mock", "live"] = "mock"
    ocr_mode: Literal["mock", "vision", "qwen_cloud"] = "mock"
    rag_mode: Literal["mock", "pdf", "api"] = "mock"

    # ---- Ollama (LLM 분석 전용) ----
    # 로컬 Ollama(http://localhost:11434, 인증 불필요) 또는
    # Ollama Cloud(https://ollama.com, OLLAMA_API_KEY 필요) 둘 다 지원한다.
    # 기본값은 Ollama Cloud의 gpt-oss:120b-cloud다 - 실측 비교 결과
    # llama3.1(8B, 로컬)보다 종합 지능/코딩/한국어 이해 전부 확실히 앞서서
    # (섹션 41.21 참고) LLM_MODE=live일 때의 기본 모델로 채택했다. 다만
    # Ollama Cloud 계정/API Key가 필요하다 - 키가 없으면 아래 OLLAMA_MODEL을
    # `llama3.1`로, OLLAMA_BASE_URL을 `http://localhost:11434`로 바꾸고
    # `ollama pull llama3.1`로 로컬에서 무료로 쓸 수 있다.
    ollama_base_url: str = "https://ollama.com"
    ollama_model: str = "gpt-oss:120b-cloud"
    # Vision OCR 콜드 스타트(모델이 메모리에서 내려간 뒤 첫 호출)가 이미지
    # 인코딩만으로 약 50초, 전체는 70~90초까지 걸릴 수 있어(섹션 41.20) 60초
    # 미만이면 타임아웃이 실제로 발생한다. 120초로 여유를 둔다.
    ollama_timeout: int = 120
    # Ollama Cloud 등 인증이 필요한 엔드포인트용 API Key. 설정되면 LLM 분석
    # 호출에 "Authorization: Bearer <key>" 헤더로 자동 첨부된다. 로컬
    # Ollama는 비워두면 된다.
    ollama_api_key: str | None = None

    # ---- Ollama Vision (OCR_MODE=vision 전용) ----
    # LLM과 별도의 엔드포인트를 쓸 수 있다(비워두면 위 ollama_base_url/
    # ollama_api_key를 그대로 씀). Ollama Cloud는 qwen2.5vl 같은 Vision
    # 모델을 제공하지 않으므로, 위 LLM 기본값이 Cloud로 바뀐 것과 별개로
    # Vision은 항상 로컬 Ollama를 쓰는 것으로 분리했다(.env.example 참고).
    ollama_vision_model: str = "qwen2.5vl"
    ollama_vision_base_url: str | None = None
    ollama_vision_api_key: str | None = None
    # Ollama가 명시적으로 지정하지 않으면 모델/서버 기본값(흔히 4096)을 쓰는데,
    # 이미지 인코딩 토큰만으로도 이를 쉽게 초과해 "exceed_context_size_error"가
    # 난다(신청서 이미지 + 프롬프트 기준 약 4400 토큰 필요). 여유를 두고
    # 8192로 키운다. 필요하면 .env에서 조정한다.
    ollama_vision_num_ctx: int = 8192

    # ---- Qwen Cloud Vision (OCR_MODE=qwen_cloud 전용) ----
    # 로컬 Ollama 프로세스 없이 REST API만으로 동작하는 클라우드 Vision-Language
    # 모델. Ollama Cloud가 Vision 모델을 제공하지 않아 Vision OCR이 로컬
    # 실행을 강제했던 문제(배포 환경에서 OCR만 동작하지 않음)를 해결하기
    # 위해 도입했다. https://www.qwencloud.com 에서 발급받은 API Key를
    # 넣으면 된다 - Alibaba Cloud Model Studio(DashScope)의 OpenAI 호환
    # (compatible-mode) 엔드포인트를 그대로 쓴다.
    qwen_ocr_api_key: str | None = None
    qwen_ocr_base_url: str = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    # 실제 손글씨 신청서 샘플 3장으로 비교 검증한 결과(README "OCR 모드" 참고),
    # qwen2.5-omni-7b(실시간 멀티모달 대화/음성용으로 튜닝된 모델)는 인쇄된
    # 영문(은행명/SWIFT)은 잘 읽지만 손글씨 필드(이름/주민번호/계좌번호/통화)에서
    # customer_type을 매번 CORPORATE로 잘못 찍거나, 빈 칸이면 옆 라벨 문구를
    # 그대로 베끼는 등 심각한 오류를 보였다. 문서 인식에 특화된 qwen-vl-max로
    # 바꾸자 같은 필드들이 대부분 정확히 인식됐다(숫자 1~2자리 오인식 정도만
    # 남음). qwen-vl-ocr도 시도했으나 프롬프트의 필드 설명 문구를 값으로 그대로
    # 베끼는 문제가 있어(예전 llava와 동일한 패턴) 제외했다.
    qwen_ocr_model: str = "qwen-vl-max"
    # Vision OCR과 동일하게 콜드 스타트/큰 이미지 처리 시간을 감안해 여유를 둔다.
    qwen_ocr_timeout: int = 120

    # ---- Ollama Embedding (사유코드/RAG 검색) ----
    # LLM과 별도의 엔드포인트를 쓸 수 있다 - 예: LLM은 Ollama Cloud의 대형
    # 모델, 임베딩은 로컬 Ollama의 경량 모델(예: bge-m3) 조합. 비워두면
    # 위의 ollama_base_url/ollama_api_key를 그대로 사용한다. Vision과
    # 마찬가지로 Ollama Cloud는 임베딩 모델을 제공하지 않으므로 로컬로
    # 분리한다.
    ollama_embed_model: str = "nomic-embed-text"
    ollama_embed_base_url: str | None = None
    ollama_embed_api_key: str | None = None

    # ---- Database ----
    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'fx_remittance.db').as_posix()}"

    # ---- Vector Store / RAG ----
    chroma_persist_dir: str = str(BASE_DIR / "data" / "chroma")
    regulation_pdf_dir: str = str(BASE_DIR / "data" / "regulations")

    # ---- 국가법령정보 공동활용 Open API (RAG_MODE=api) ----
    # OC 인증값만 .env에 추가하면 된다. 키는 로그, 캐시, 벡터 metadata에
    # 저장하지 않는다. API는 사용자 검색 때마다 호출하지 않고 아래 cache에
    # 최신 원문 snapshot을 보관한 뒤 그 snapshot을 ChromaDB에 색인한다.
    law_api_key: str | None = None
    law_api_base_url: str = "https://www.law.go.kr/DRF"
    law_api_timeout: int = 30
    law_api_cache_dir: str = str(BASE_DIR / "data" / "law_api_cache")
    law_api_refresh_hours: int = 24
    law_api_include_appendices: bool = True

    # ---- Logging ----
    log_level: str = "INFO"

    # ---- 기타 경로 ----
    data_dir: str = str(BASE_DIR / "data")


@lru_cache
def get_settings() -> Settings:
    """설정 싱글턴을 반환한다.

    ``lru_cache`` 로 프로세스 내에서 한 번만 로드하여 반복적인 환경변수
    파싱 비용을 피한다.
    """

    return Settings()
