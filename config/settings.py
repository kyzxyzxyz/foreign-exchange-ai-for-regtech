"""애플리케이션 전역 설정.

모든 환경변수는 이 모듈을 통해서만 읽는다. 다른 모듈에서 ``os.environ``을
직접 참조하지 않고 ``from config.settings import get_settings`` 를 사용한다.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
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
    ocr_mode: Literal["mock", "vision", "qwen_cloud", "claude"] = "mock"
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
    # 실제 손글씨 신청서 샘플 3장으로 비교 검증한 결과(프롬프트 md 8절·41.57 참고),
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

    # ---- Claude Vision (OCR_MODE=claude 전용) ----
    # Anthropic Messages API로 이미지를 보내 구조화된 JSON을 추출한다. 키와
    # 접속 주소를 모두 환경변수로만 받으므로, 테스트 기간에는 SSAFY GMS 같은
    # 프록시 키로 쓰다가 제출 시에는 코드 수정 없이 본인의 Anthropic API 키로
    # 바꿀 수 있다.
    #   - 프록시(GMS 등): CLAUDE_OCR_API_KEY=<프록시 키>, CLAUDE_OCR_BASE_URL=<프록시 주소>
    #   - Anthropic 직접: CLAUDE_OCR_API_KEY=<sk-ant-... 키>, CLAUDE_OCR_BASE_URL은 비움
    claude_ocr_api_key: str | None = None
    # 비워두면 Anthropic 공식 엔드포인트(https://api.anthropic.com)를 쓴다.
    claude_ocr_base_url: str | None = None
    # 프록시마다 인증 헤더 형식이 다를 수 있어 선택할 수 있게 둔다.
    # x-api-key: "x-api-key: <키>" (Anthropic 공식 방식, 기본값)
    # bearer: "Authorization: Bearer <키>"
    claude_ocr_auth_header: Literal["x-api-key", "bearer"] = "x-api-key"
    claude_ocr_model: str = "claude-opus-4-8"
    claude_ocr_timeout: int = 120

    @field_validator("claude_ocr_auth_header", mode="before")
    @classmethod
    def _default_auth_header(cls, value: object) -> object:
        # .env에 "CLAUDE_OCR_AUTH_HEADER="처럼 빈 값으로 두면 기본값을 쓴다.
        if isinstance(value, str):
            return value.strip().lower() or "x-api-key"
        return value

    # ---- Ollama Embedding (사유코드/RAG 검색) ----
    # LLM과 별도의 엔드포인트를 쓸 수 있다 - 예: LLM은 Ollama Cloud의 대형
    # 모델, 임베딩은 로컬 Ollama의 경량 모델(bge-m3) 조합. 비워두면
    # 위의 ollama_base_url/ollama_api_key를 그대로 사용한다. Vision과
    # 마찬가지로 Ollama Cloud는 임베딩 모델을 제공하지 않으므로 로컬로
    # 분리한다. 다국어(한국어 포함) 검색 품질이 좋아 bge-m3를 기본값으로
    # 쓴다(.env.example/README 권장값과 일치 - OLLAMA_EMBED_MODEL을 명시
    # 안 하는 배포 환경에서도 이 기본값이 그대로 적용된다).
    ollama_embed_model: str = "bge-m3"
    ollama_embed_base_url: str | None = None
    ollama_embed_api_key: str | None = None

    # ---- Cloudflare Workers AI Embedding (LLM_MODE=live인데 로컬 Ollama가 없는
    # 배포 환경에서 "진짜 bge-m3"를 쓰기 위한 폴백) ----
    # 로컬 Ollama(위 OLLAMA_EMBED_*)에 연결하지 못하면(배포 환경 등) 이 클라우드
    # 임베딩을 시도한다. Cloudflare Workers AI가 로컬과 완전히 동일한 모델
    # (``@cf/baai/bge-m3``)을 그대로 호스팅하므로(아래 Qwen Cloud 임베딩과
    # 달리 근사 대체 모델이 아니다), 배포 환경에서도 로컬과 동일한 벡터
    # 공간을 쓸 수 있다. 하루 10,000 뉴런까지 무료(가입에 신용카드 불필요) -
    # https://dash.cloudflare.com/profile/api-tokens 에서 "Workers AI" 권한이
    # 있는 API Token을, 대시보드 우측 사이드바에서 Account ID를 확인한다.
    cloudflare_embed_account_id: str | None = None
    cloudflare_embed_api_token: str | None = None
    cloudflare_embed_model: str = "@cf/baai/bge-m3"
    cloudflare_embed_base_url: str = "https://api.cloudflare.com/client/v4"
    cloudflare_embed_timeout: int = 30

    # ---- Qwen Cloud Embedding (위 Cloudflare마저 없거나 실패했을 때의 2차 폴백) ----
    # Ollama Cloud는 임베딩 모델을 제공하지 않지만, 이미 OCR에 쓰고 있는 Qwen
    # Cloud(DashScope) 계정은 별도 텍스트 임베딩 모델(text-embedding-v3, bge-m3와는
    # 다른 모델 - 근사 대체용)도 제공하므로 로컬 설치 없이 배포 환경에서도 최소한
    # 의미 기반 임베딩은 쓸 수 있다. 비워두면 QWEN_OCR_API_KEY를 그대로
    # 재사용한다(같은 DashScope 계정이면 키를 따로 안 받아도 됨).
    qwen_embed_api_key: str | None = None
    qwen_embed_base_url: str = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    qwen_embed_model: str = "text-embedding-v3"
    qwen_embed_timeout: int = 30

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

    # ---- 한국은행 ECOS Open API (④ 지급절차 판정의 미화 환산) ----
    # 송금 통화가 USD가 아니면 무증빙 한도(미화 5천불/10만불)를 판정하기 전에
    # 미화로 환산해야 한다. https://ecos.bok.or.kr/api 에서 발급받은 인증키를
    # 넣으면 "주요국 통화의 대원화환율"(매매기준율)로 교차 환산한다. 비워두면
    # 자동 환산을 하지 않고 은행원이 USD 환산액을 직접 입력한다.
    bok_ecos_api_key: str | None = None
    bok_ecos_base_url: str = "https://ecos.bok.or.kr/api"
    bok_ecos_timeout: int = 10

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
