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

ModeName = Literal["auto", "api", "local", "mock"]

# 예전 모드 값 → 새 모드. live·claude는 1순위 API를 쓰던 설정이라 auto(API 우선, 실패 시 대체)로,
# vision·pdf는 로컬 Vision·PDF 원문을 쓰던 설정이라 local로 읽는다.
_LEGACY_MODES = {"live": "auto", "claude": "auto", "vision": "local", "pdf": "local"}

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
    # 기능마다 1순위 API → 2순위 로컬 Ollama → 3순위 Mock(최후 수단) 순서로 쓴다.
    #   auto: 키가 없거나 로컬 Ollama가 없으면 건너뛰고, 호출이 실패하면 그 요청만 다음 순위로 다시 시도
    #   api / local / mock: 그 순위만 쓴다(테스트·비교용)
    #   LLM   api: Ollama Cloud      local: 로컬 Ollama LLM     mock: 키워드 규칙표
    #   OCR   api: Claude Vision     local: 로컬 Ollama Vision  mock: 파일명 예시 결과
    #   EMBED api: Cloudflare bge-m3 local: 로컬 Ollama bge-m3  mock: 해시 임베딩
    #   RAG   api: 국가법령정보 API   local: data/regulations PDF mock: 샘플 규정 텍스트
    llm_mode: ModeName = "auto"
    ocr_mode: ModeName = "auto"
    embed_mode: ModeName = "auto"
    rag_mode: ModeName = "auto"

    @field_validator("llm_mode", "ocr_mode", "embed_mode", "rag_mode", mode="before")
    @classmethod
    def _legacy_mode(cls, value: object) -> object:
        # 예전 값(live/claude/vision/pdf)으로 만든 .env·서버 환경변수도 그대로 읽는다.
        if isinstance(value, str):
            normalized = value.strip().lower() or "auto"
            return _LEGACY_MODES.get(normalized, normalized)
        return value

    # ---- Ollama Cloud (LLM 1순위) ----
    # gpt-oss:120b-cloud는 로컬 llama3.1(8B)보다 한국어 이해와 종합 성능이 확실히 앞서
    # 1순위로 쓴다(섹션 41.21). OLLAMA_API_KEY가 있어야 한다.
    ollama_base_url: str = "https://ollama.com"
    ollama_model: str = "gpt-oss:120b-cloud"
    ollama_timeout: int = 120
    ollama_api_key: str | None = None

    # ---- 로컬 Ollama (2순위: LLM·Vision OCR·임베딩) ----
    # 이 PC에 설치한 Ollama(인증 없음). setup 스크립트가 아래 모델을 받는다.
    # 설치되지 않았거나 모델이 없으면 자동으로 건너뛴다.
    local_ollama_base_url: str = "http://localhost:11434"
    # 한국어가 llama3.1보다 나아 qwen2.5(7B)를 쓴다.
    local_llm_model: str = "qwen2.5"
    local_vision_model: str = "qwen2.5vl"
    local_embed_model: str = "bge-m3"
    # Vision 첫 호출(모델을 메모리에 올리는 시간 포함)이 70~90초까지 걸릴 수 있어 넉넉히 둔다(섹션 41.20).
    local_ollama_timeout: int = 180
    # 이미지 인코딩 토큰이 모델 기본 컨텍스트(흔히 4096)를 넘겨
    # "exceed_context_size_error"가 나지 않도록 늘린다(신청서 한 장에 약 4400 토큰).
    local_vision_num_ctx: int = 8192

    # ---- Claude Vision (OCR 1순위) ----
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

    # ---- Cloudflare Workers AI 임베딩 (임베딩 1순위) ----
    # 로컬 Ollama와 같은 bge-m3 모델(``@cf/baai/bge-m3``)이라 벡터 공간이 같다. 하루
    # 10,000 뉴런까지 무료. https://dash.cloudflare.com/profile/api-tokens 에서
    # "Workers AI" 권한 토큰을, 대시보드 사이드바에서 Account ID를 확인한다.
    cloudflare_embed_account_id: str | None = None
    cloudflare_embed_api_token: str | None = None
    cloudflare_embed_model: str = "@cf/baai/bge-m3"
    cloudflare_embed_base_url: str = "https://api.cloudflare.com/client/v4"
    cloudflare_embed_timeout: int = 30

    # ---- Database ----
    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'fx_remittance.db').as_posix()}"
    # 고객명·식별번호·계좌번호 등 개인정보 컬럼 암호화 키(32자 이상 임의 문자열,
    # database/encryption.py). 배포 서버는 환경변수로만 넣는다. 비워두면 로컬 개발용
    # 키 파일(data/.pii_key)을 만들어 쓴다. 키를 잃으면 암호화된 값을 되살릴 수 없다.
    pii_encryption_key: str | None = None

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
