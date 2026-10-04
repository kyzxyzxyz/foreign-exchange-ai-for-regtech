"""LLM Service 팩토리.

1순위 Ollama Cloud → 2순위 로컬 Ollama → 3순위 Mock(키워드 규칙표) 순서로 분석한다
(``services/fallback.py``, ``LLM_MODE``). 결과의 ``engine``에 실제로 쓴 순위를,
대체됐으면 ``fallback_notice``에 안내 문구를 담는다.
"""

from __future__ import annotations

from config.settings import get_settings
from schemas.analysis import TransactionAnalysis, TransactionAnalysisInput
from services import fallback, local_ollama
from services.llm.base import LLMService, LLMServiceError


def llm_tiers() -> list[fallback.Tier[LLMService]]:
    settings = get_settings()

    def cloud() -> LLMService:
        from services.llm.ollama_service import OllamaLLMService

        return OllamaLLMService()

    def local() -> LLMService:
        from services.llm.ollama_service import OllamaLLMService

        return OllamaLLMService(local_ollama.client(), settings.local_llm_model)

    def mock() -> LLMService:
        from services.llm.mock_llm import MockLLMService

        return MockLLMService()

    return [
        fallback.Tier("api", f"{settings.ollama_model} (Ollama Cloud)", lambda: bool(settings.ollama_api_key), cloud),
        fallback.Tier(
            "local", f"로컬 {settings.local_llm_model} (Ollama)",
            lambda: local_ollama.has_model(settings.local_llm_model), local,
        ),
        fallback.Tier("mock", "Mock 규칙 기반", lambda: True, mock),
    ]


class FallbackLLMService(LLMService):
    def analyze_transaction(self, data: TransactionAnalysisInput) -> TransactionAnalysis:
        try:
            result, attempt = fallback.run(
                get_settings().llm_mode, llm_tiers(), lambda svc: svc.analyze_transaction(data), what="거래 문맥 분석"
            )
        except fallback.AllTiersFailed as exc:
            raise LLMServiceError(
                "AI 분석 서비스를 사용할 수 없습니다. OLLAMA_API_KEY 또는 로컬 Ollama 설치를 확인해주세요."
            ) from exc
        return result.model_copy(
            update={"engine": attempt.tier.label, "fallback_notice": fallback.fallback_notice(attempt, "거래 문맥 분석")}
        )


def get_llm_service() -> LLMService:
    return FallbackLLMService()
