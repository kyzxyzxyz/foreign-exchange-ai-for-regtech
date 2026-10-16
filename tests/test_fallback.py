"""1순위 API → 2순위 로컬 Ollama → 3순위 Mock 대체 규칙(services/fallback.py와 각 팩토리)."""

from __future__ import annotations

import pytest

import config.settings as config_settings
import rag.retriever as retriever_module
import services.embedding_client as embedding_client_module
import services.llm as llm_module
import services.ocr as ocr_module
from rag.document_loader import PdfPage
from rag.retriever import RagRetriever
from schemas.analysis import TransactionAnalysis, TransactionAnalysisInput
from services import fallback, local_ollama, runtime_status
from services.llm.base import LLMServiceError
from services.ocr import MOCK_OCR_WARNING
from tests.conftest import make_isolated_get_session


def _settings(**overrides) -> config_settings.Settings:
    values = dict(
        llm_mode="auto", ocr_mode="auto", embed_mode="mock", rag_mode="auto",
        ollama_api_key=None, claude_ocr_api_key=None, law_api_key=None,
        cloudflare_embed_account_id=None, cloudflare_embed_api_token=None,
    )
    values.update(overrides)
    return config_settings.Settings(_env_file=None, **values)


@pytest.fixture
def use(monkeypatch):
    def _use(local_models=(), **overrides):
        s = _settings(**overrides)
        for module in (llm_module, ocr_module, runtime_status, retriever_module, embedding_client_module):
            monkeypatch.setattr(module, "get_settings", lambda s=s: s)
        monkeypatch.setattr(local_ollama, "has_model", lambda model: model in local_models)
        monkeypatch.setattr(fallback, "_recent", {})
        return s

    return _use


# --- 설정 -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("old", "new"), [("live", "auto"), ("claude", "auto"), ("vision", "local"), ("pdf", "local"), ("", "auto")]
)
def test_legacy_mode_values_are_read(old, new):
    assert _settings(llm_mode=old).llm_mode == new


def test_default_mode_is_auto(monkeypatch):
    for key in ("LLM_MODE", "OCR_MODE", "EMBED_MODE", "RAG_MODE"):
        monkeypatch.delenv(key, raising=False)
    s = config_settings.Settings(_env_file=None)
    assert (s.llm_mode, s.ocr_mode, s.embed_mode, s.rag_mode) == ("auto", "auto", "auto", "auto")


# --- 공용 규칙 ---------------------------------------------------------------------


def _tier(key, ok=True, fail=False):
    def build():
        def call():
            if fail:
                raise RuntimeError(f"{key} 실패")
            return key

        return call

    return fallback.Tier(key, key.upper(), lambda: ok, build)


def test_run_skips_unavailable_and_failed_tiers():
    result, attempt = fallback.run("auto", [_tier("api", ok=False), _tier("local", fail=True), _tier("mock")],
                                   lambda c: c(), what="테스트")
    assert result == "mock"
    assert attempt.fell_back and len(attempt.skipped) == 2
    assert "Mock" in fallback.fallback_notice(attempt, "테스트")


def test_run_uses_first_tier_without_notice():
    result, attempt = fallback.run("auto", [_tier("api"), _tier("mock")], lambda c: c(), what="테스트")
    assert result == "api"
    assert fallback.fallback_notice(attempt, "테스트") is None


def test_forced_mode_uses_only_that_tier():
    with pytest.raises(fallback.AllTiersFailed):
        fallback.run("api", [_tier("api", fail=True), _tier("mock")], lambda c: c(), what="테스트")
    result, _ = fallback.run("local", [_tier("api"), _tier("local"), _tier("mock")], lambda c: c(), what="테스트")
    assert result == "local"


# --- LLM ---------------------------------------------------------------------------

_INPUT = TransactionAnalysisInput(raw_transaction_purpose="해외 주택 구매 계약금", recipient_country="US")


def _analysis(name: str) -> TransactionAnalysis:
    return TransactionAnalysis(transaction_category=name, transaction_action="취득", transaction_nature="자본거래",
                               normalized_purpose=name)


def test_llm_without_key_and_local_uses_mock_with_notice(use):
    use()
    result = llm_module.get_llm_service().analyze_transaction(_INPUT)
    assert result.transaction_category == "해외부동산"  # 키워드 규칙표
    assert result.engine == "Mock 규칙 기반"
    assert "Mock" in result.fallback_notice


def test_llm_cloud_failure_falls_back_to_local(use, monkeypatch):
    use(local_models={"qwen2.5"}, ollama_api_key="key")
    from services.llm import ollama_service

    def analyze(self, data):
        if self._model == "qwen2.5":
            return _analysis("로컬")
        raise LLMServiceError("Cloud 장애")

    monkeypatch.setattr(ollama_service.OllamaLLMService, "analyze_transaction", analyze)
    monkeypatch.setattr(local_ollama, "client", lambda: object())
    result = llm_module.get_llm_service().analyze_transaction(_INPUT)
    assert result.transaction_category == "로컬"
    assert result.engine == "로컬 qwen2.5 (Ollama)"
    assert "로컬" in result.fallback_notice


def test_llm_cloud_success_has_no_notice(use, monkeypatch):
    use(ollama_api_key="key")
    from services.llm import ollama_service

    monkeypatch.setattr(ollama_service.OllamaLLMService, "analyze_transaction", lambda self, data: _analysis("클라우드"))
    result = llm_module.get_llm_service().analyze_transaction(_INPUT)
    assert result.engine == "gpt-oss:120b-cloud (Ollama Cloud)"
    assert result.fallback_notice is None


def test_llm_forced_api_without_key_raises(use):
    use(llm_mode="api")
    with pytest.raises(LLMServiceError):
        llm_module.get_llm_service().analyze_transaction(_INPUT)


# --- OCR ---------------------------------------------------------------------------


def test_ocr_without_key_and_local_uses_mock_with_strong_warning(use):
    use()
    result = ocr_module.get_ocr_service().extract("application.png")
    assert result.engine == "Mock 예시"
    assert result.warnings[0] == MOCK_OCR_WARNING


def test_ocr_claude_failure_falls_back_to_local_vision(use, monkeypatch):
    use(local_models={"qwen2.5vl"}, claude_ocr_api_key="key")
    from services.ocr import claude_ocr, mock_ocr, vision_ocr
    from services.ocr.base import OCRError

    def claude_fail(self, path):
        raise OCRError("Claude 장애")

    def vision_ok(self, path):
        return mock_ocr.MockOCRService().extract(path)

    monkeypatch.setattr(claude_ocr.ClaudeOCRService, "extract", claude_fail)
    monkeypatch.setattr(vision_ocr.VisionOCRService, "__init__", lambda self: None)
    monkeypatch.setattr(vision_ocr.VisionOCRService, "extract", vision_ok)
    result = ocr_module.get_ocr_service().extract("application.png")
    assert result.engine == "로컬 qwen2.5vl (Ollama)"
    assert "Claude Vision을 쓸 수 없어" in result.warnings[0]
    assert MOCK_OCR_WARNING not in result.warnings


# --- 실행 환경 표시 -------------------------------------------------------------------


def test_badges_show_only_the_tier_in_use(use):
    use(local_models={"qwen2.5", "qwen2.5vl"}, ollama_api_key="key")
    badges = dict(runtime_status.mode_badges())
    assert badges["LLM"] == "gpt-oss:120b-cloud (Ollama Cloud)"
    assert badges["OCR"] == "로컬 qwen2.5vl (Ollama)"


def test_badges_mock_only(use):
    use()
    assert dict(runtime_status.mode_badges())["LLM"] == "Mock 규칙 기반 (API·로컬 Ollama 없음)"


def test_badges_show_fallback_when_key_is_set_but_call_fails(use, monkeypatch):
    """키가 설정돼 있어도 만료 등으로 호출이 실패하면, 실행 환경에 실제로 쓴 순위와 실패한 순위를 보여 준다."""

    use(claude_ocr_api_key="expired-key")
    from services.ocr import claude_ocr, mock_ocr
    from services.ocr.base import OCRError

    assert dict(runtime_status.mode_badges())["OCR"] == "claude-opus-4-8 (Claude)"  # 호출 전에는 키 유무만 안다

    def claude_fail(self, path):
        raise OCRError("401 키 만료")

    monkeypatch.setattr(claude_ocr.ClaudeOCRService, "__init__", lambda self: None)
    monkeypatch.setattr(claude_ocr.ClaudeOCRService, "extract", claude_fail)
    assert ocr_module.get_ocr_service().extract("application.png").engine == "Mock 예시"
    assert dict(runtime_status.mode_badges())["OCR"] == "Mock 예시 · 최근 요청에서 claude-opus-4-8 (Claude) 호출 실패로 대체"

    monkeypatch.setattr(claude_ocr.ClaudeOCRService, "extract", lambda self, path: mock_ocr.MockOCRService().extract(path))
    ocr_module.get_ocr_service().extract("application.png")
    assert dict(runtime_status.mode_badges())["OCR"] == "claude-opus-4-8 (Claude)"  # 다시 성공하면 원래대로


def test_llm_badge_uses_the_latest_call_of_any_llm_feature(use):
    use(ollama_api_key="key")
    from services.llm.ollama_service import OllamaLLMService

    fallback._recent["필요서류 적용 판단"] = fallback.Recent(
        fallback.Tier("mock", "Mock 규칙 기반", lambda: True, OllamaLLMService), ("gpt-oss:120b-cloud (Ollama Cloud)",), at=2.0
    )
    fallback._recent["거래 문맥 분석"] = fallback.Recent(None, (), at=1.0)
    assert dict(runtime_status.mode_badges())["LLM"] == (
        "Mock 규칙 기반 · 최근 요청에서 gpt-oss:120b-cloud (Ollama Cloud) 호출 실패로 대체"
    )


# --- RAG ---------------------------------------------------------------------------


def _rag(use, monkeypatch, tmp_path, **overrides):
    use(chroma_persist_dir=str(tmp_path / "chroma"), regulation_pdf_dir=str(tmp_path / "regs"), **overrides)
    monkeypatch.setattr(retriever_module, "get_session", make_isolated_get_session(tmp_path))
    pages = [PdfPage(file_name="외국환거래규정.pdf", page_number=1, text="제1조(목적) 이 규정은 외국환거래를 정한다. " * 3)]
    monkeypatch.setattr(retriever_module, "load_all_regulation_pdfs", lambda _dir: pages)


def test_rag_api_failure_falls_back_to_pdf(use, monkeypatch, tmp_path):
    _rag(use, monkeypatch, tmp_path, law_api_key="oc")

    def api_fail():
        raise RuntimeError("법령 API 장애")

    monkeypatch.setattr(retriever_module, "load_target_regulations", api_fail)
    retriever = RagRetriever()
    retriever.build_index()
    assert retriever.source == "pdf"
    assert retriever.source_label == "PDF 원문"


def test_rag_without_key_uses_pdf_and_without_pdf_uses_sample(use, monkeypatch, tmp_path):
    _rag(use, monkeypatch, tmp_path)
    monkeypatch.setattr(retriever_module, "load_target_regulations", lambda: pytest.fail("키가 없으면 API를 부르면 안 된다"))
    retriever = RagRetriever()
    retriever.build_index()
    assert retriever.source == "pdf"

    monkeypatch.setattr(retriever_module, "load_all_regulation_pdfs", lambda _dir: [])
    retriever.build_index(force=True)
    assert retriever.source == "sample"


def test_rag_fallback_index_retries_api_after_an_hour(use, monkeypatch, tmp_path):
    _rag(use, monkeypatch, tmp_path, law_api_key="oc")
    monkeypatch.setattr(retriever_module, "load_target_regulations", lambda: (_ for _ in ()).throw(RuntimeError("장애")))
    retriever = RagRetriever()
    retriever.build_index()
    assert retriever._collection.count() > 0
    assert RagRetriever()._collection.count() > 0  # 한 시간 안에는 PDF 색인을 그대로 쓴다

    monkeypatch.setattr(retriever_module, "_API_RETRY_SECONDS", -1)
    assert RagRetriever()._collection.count() == 0  # 지나면 비워서 다음 검색 때 API로 다시 색인


def test_badges_show_expired_key_before_any_call(use, monkeypatch):
    """요청이 아직 없어도, 과금되지 않는 키 확인에서 인증이 거부되면 다음 순위를 보여 준다."""

    from services import key_check

    use(claude_ocr_api_key="expired-key", ollama_api_key="key")
    monkeypatch.setattr(key_check, "claude_key", lambda: (False, 100.0))
    monkeypatch.setattr(key_check, "ollama_cloud_key", lambda: (True, 100.0))
    badges = dict(runtime_status.mode_badges())
    assert badges["OCR"] == "Mock 예시 · claude-opus-4-8 (Claude) 키 인증 실패(만료 확인 필요)"
    assert badges["LLM"] == "gpt-oss:120b-cloud (Ollama Cloud)"

    # 키 확인 뒤에 1순위 호출이 성공했으면(키를 바꾸고 다시 켠 경우 등) 그 결과를 따른다.
    fallback._recent["OCR"] = fallback.Recent(ocr_module.ocr_tiers()[0], (), at=200.0)
    assert dict(runtime_status.mode_badges())["OCR"] == "claude-opus-4-8 (Claude)"


def test_unknown_key_check_keeps_the_key_based_label(use, monkeypatch):
    from services import key_check

    use(claude_ocr_api_key="key")
    monkeypatch.setattr(key_check, "claude_key", lambda: (None, 100.0))
    assert dict(runtime_status.mode_badges())["OCR"] == "claude-opus-4-8 (Claude)"


class _Resp:
    def __init__(self, status_code):
        self.status_code = status_code


@pytest.mark.parametrize(("status", "expected"), [(200, True), (401, False), (403, False), (500, None)])
def test_ollama_key_check_reads_only_auth_failures_as_invalid(use, monkeypatch, _no_real_key_check, status, expected):
    from services import key_check

    use(ollama_api_key="key")
    monkeypatch.setattr(key_check, "get_settings", lambda: _settings(ollama_api_key="key"))
    calls = []
    monkeypatch.setattr(key_check.httpx, "post", lambda url, **kw: calls.append(url) or _Resp(status))
    assert _no_real_key_check["ollama"]()[0] is expected
    assert _no_real_key_check["ollama"]()[0] is expected  # 10분 안에는 다시 확인하지 않는다
    assert calls == ["https://ollama.com/api/me"]


def test_claude_key_check_uses_free_token_count(use, monkeypatch, _no_real_key_check):
    import anthropic
    import httpx2

    from services import key_check

    monkeypatch.setattr(key_check, "get_settings", lambda: _settings(claude_ocr_api_key="expired"))
    response = httpx2.Response(401, request=httpx2.Request("POST", "https://example.com/v1/messages/count_tokens"))

    def count_tokens(self, **kwargs):
        assert kwargs["messages"][0]["content"] == "ping"
        raise anthropic.AuthenticationError("Invalid or expired GMS key", response=response, body=None)

    monkeypatch.setattr(anthropic.resources.Messages, "count_tokens", count_tokens)
    assert _no_real_key_check["claude"]()[0] is False

    assert key_check.claude_key is not _no_real_key_check["claude"]  # 다른 테스트는 확인을 부르지 않는다
