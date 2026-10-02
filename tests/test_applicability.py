"""필요서류 적용 판단(services/reason_code/applicability.py).

규칙이 법령 원문에서 찾은 서류 후보를 LLM이 후보 안에서만 해당 / 조건부 / 해당 없음으로 나눈다.
실제 LLM 대신 정해진 JSON을 돌려주는 가짜 서비스로 결과 반영 규칙을 확인한다.
"""

from __future__ import annotations

import pytest

import config.settings as config_settings
from schemas.analysis import RegulationMatch
from schemas.reason_code import ReasonCode
from services import fallback
from services.reason_code import applicability
from services.reason_code.mapper import build_required_documents_result

_ARTICLE_4_5 = RegulationMatch(
    law_name="외국환거래규정",
    article="제4-5조",
    file_name="외국환거래규정.pdf",
    content=(
        "제4-5조(해외여행경비 지급절차)\n"
        "② 해외체재자 및 해외유학생이 해외여행경비를 지급하고자 하는 경우에는 거래외국환은행을 "
        "지정하여야 하며, 해외체재 또는 해외유학을 입증할 수 있는 서류를 제출하여야 한다. 다만, "
        "해외유학생은 이후에도 매연도별로 외국교육기관의 장이 발급하는 재학증명서 등 재학사실을 "
        "입증할 수 있는 서류를 제출하여야 한다."
    ),
    score=0.75,
)
_ARTICLE_4_2 = RegulationMatch(
    law_name="외국환거래규정",
    article="제4-2조",
    file_name="외국환거래규정.pdf",
    content=(
        "제4-2조(지급등의 절차)\n① 지급등을 하고자 하는 자는 외국환은행의 장에게 지급등의 사유와 "
        "금액을 입증하는 서류(이하 이 장에서 \"지급등의 증빙서류\"라 한다)를 제출하여야 한다."
    ),
    score=0.0,
)

_TRIP = ReasonCode(
    code="FX-0024", name="해외출장 체재비", category="경상거래", description="해외출장 체재비 관련 외환거래",
    keywords=["해외출장", "체재비", "유학", "학비", "등록금"], required_documents=["CSV 테스트 서류"],
    regulation_tags=["STUDY_ABROAD", "CURRENT_TRANSACTION"],  # data/reason_codes.csv의 FX-0024와 같음
)


class _FakeLLM:
    def __init__(self, answer):
        self.answer = answer
        self.calls = 0

    def chat_json(self, system, user):
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def judge(monkeypatch):
    """가짜 LLM 한 순위로 판단하게 한다. ``judge(answer)``로 응답을 정한다."""

    applicability.reset_cache()

    def _use(answer, mode="auto"):
        llm = _FakeLLM(answer)
        settings = config_settings.Settings(_env_file=None, llm_mode=mode)
        monkeypatch.setattr(applicability, "get_settings", lambda: settings)
        monkeypatch.setattr(
            applicability, "_judge_tiers", lambda: [fallback.Tier("api", "가짜 LLM", lambda: True, lambda: llm)]
        )
        return llm

    yield _use
    applicability.reset_cache()


def _candidates():
    result = build_required_documents_result(_TRIP, [_ARTICLE_4_5])
    names = [item.name for item in result.items]
    # 규칙 추출은 원문의 단서를 구분하지 못해 재학증명서까지 후보로 뽑는다.
    assert "재학증명서 등 재학사실을 입증할 수 있는 서류" in names
    return result


def _judge(result):
    return applicability.judge_required_documents(
        result, reason_code=_TRIP, regulation_matches=[_ARTICLE_4_5, _ARTICLE_4_2],
        analysis={"transaction_category": "해외출장", "transaction_action": "지급", "normalized_purpose": "해외출장 체재비"},
    )


def test_not_applicable_documents_are_moved_out_with_reason(judge):
    result = _candidates()
    stay = next(i for i, item in enumerate(result.items) if item.name.startswith("해외체재"))
    school = next(i for i, item in enumerate(result.items) if item.name.startswith("재학증명서"))
    judge({"documents": [
        {"id": stay, "applicability": "required", "article": "제4-5조",
         "quote": "해외체재 또는 해외유학을 입증할 수 있는 서류를 제출하여야 한다", "reason": "해외체재자에 해당"},
        {"id": school, "applicability": "not_applicable", "article": "제4-5조",
         "quote": "다만, 해외유학생은 이후에도 매연도별로", "reason": "해외유학생만 해당하는 서류"},
    ]})

    judged = _judge(result)

    assert [item.name for item in judged.items] == ["해외체재 또는 해외유학을 입증할 수 있는 서류"]
    assert [item.name for item in judged.excluded_items] == ["재학증명서 등 재학사실을 입증할 수 있는 서류"]
    assert judged.excluded_items[0].applicability_note == (
        "해외유학생만 해당하는 서류 (근거: 제4-5조 “다만, 해외유학생은 이후에도 매연도별로”)"
    )
    assert judged.judged_by == "가짜 LLM"
    assert judged.judge_notice is None


def test_conditional_documents_keep_condition_and_do_not_block(judge):
    result = _candidates()
    judge({"documents": [
        {"id": i, "applicability": "conditional", "article": "제4-5조", "quote": "해외유학생은 이후에도 매연도별로", "reason": "해외유학생인 경우"}
        for i in range(len(result.items))
    ]})

    judged = _judge(result)

    assert all(item.is_conditional for item in judged.items if item.applicability == "conditional")
    # 필수 서류가 하나도 없으면 검색된 제4-2조의 일반 증빙서류를 맨 앞에 붙인다.
    assert judged.items[0].name == "지급등의 사유와 금액을 입증하는 서류"
    assert judged.items[0].is_conditional is False


def test_generic_evidence_is_added_when_every_candidate_is_excluded(judge):
    result = _candidates()
    judge({"documents": [
        {"id": i, "applicability": "not_applicable", "article": "제4-5조", "quote": "해외체재자 및 해외유학생이", "reason": "해당 없음"}
        for i in range(len(result.items))
    ]})

    judged = _judge(result)

    assert [item.name for item in judged.items] == ["지급등의 사유와 금액을 입증하는 서류"]
    assert judged.items[0].source_article == "제4-2조"
    assert len(judged.excluded_items) == len(result.items)


def test_generic_evidence_is_never_excluded(judge):
    result = build_required_documents_result(_TRIP, [_ARTICLE_4_2])
    assert [item.name for item in result.items] == ["지급등의 사유와 금액을 입증하는 서류"]
    judge({"documents": [{"id": 0, "applicability": "not_applicable", "article": "제4-2조",
                          "quote": "지급등을 하고자 하는 자는 외국환은행의 장에게", "reason": "잘못된 판단"}]})

    judged = _judge(result)

    assert [item.applicability for item in judged.items] == ["required"]
    assert judged.excluded_items == []


def test_mock_mode_or_failure_keeps_every_candidate_with_notice(judge):
    result = _candidates()

    judge({"documents": []}, mode="mock")
    in_mock = _judge(result)
    judge(RuntimeError("AI 장애"))
    on_failure = _judge(result)
    judge({"documents": [{"id": 99, "applicability": "required"}]})  # 후보에 없는 id만 있는 응답
    on_bad_answer = _judge(result)

    for judged in (in_mock, on_failure, on_bad_answer):
        assert [item.name for item in judged.items] == [item.name for item in result.items]
        assert judged.excluded_items == []
        assert "AI 적용 판단을 하지 못해" in judged.judge_notice


def test_same_question_is_answered_from_cache(judge):
    result = _candidates()
    llm = judge({"documents": [{"id": 0, "applicability": "required", "note": "본문"}]})

    _judge(result)
    again = _judge(result)

    assert llm.calls == 1
    assert again.judged_by == "가짜 LLM"


def test_loosening_without_verifiable_quote_is_ignored(judge):
    """근거 구절이 원문에 없으면 '해당 없음'·'조건부' 판단을 따르지 않고 원래대로 둔다."""

    result = _candidates()
    school = next(i for i, item in enumerate(result.items) if item.name.startswith("재학증명서"))
    judge({"documents": [{"id": school, "applicability": "not_applicable", "article": "제4-2조제2항",
                          "quote": "원문에 없는 지어낸 문장입니다", "reason": "제4-2조제2항에 따라 해당 없음"}]})

    judged = _judge(result)

    assert judged.excluded_items == []
    kept = next(item for item in judged.items if item.name.startswith("재학증명서"))
    assert kept.applicability is None and not kept.is_conditional
    assert "원문에서 확인하지 못해" in kept.applicability_note

    stay = next(i for i, item in enumerate(result.items) if item.name.startswith("해외체재"))
    applicability.reset_cache()
    judge({"documents": [{"id": stay, "applicability": "conditional", "quote": "지어낸 조건", "reason": "조건부"}]})
    assert not next(item for item in _judge(result).items if item.name.startswith("해외체재")).is_conditional


def test_wrong_article_number_is_replaced_by_the_article_containing_the_quote(judge):
    result = _candidates()
    school = next(i for i, item in enumerate(result.items) if item.name.startswith("재학증명서"))
    judge({"documents": [{"id": school, "applicability": "not_applicable", "article": "제4-2조",
                          "quote": "해외유학생은 이후에도 매연도별로", "reason": "해외유학생만 해당"}]})

    judged = _judge(result)

    assert "근거: 제4-5조" in judged.excluded_items[0].applicability_note


def test_quoting_only_the_document_name_does_not_justify_loosening(judge):
    """서류 이름을 그대로 인용한 것은 조건·대상의 근거가 아니므로 필수 서류를 낮추지 않는다."""

    result = _candidates()
    stay = next(i for i, item in enumerate(result.items) if item.name.startswith("해외체재"))
    judge({"documents": [{"id": stay, "applicability": "conditional", "article": "제4-5조",
                          "quote": "해외체재 또는 해외유학을 입증할 수 있는 서류", "reason": "거래 정보로는 판단 불가"}]})

    kept = next(item for item in _judge(result).items if item.name.startswith("해외체재"))
    assert not kept.is_conditional
    assert "원문에서 확인하지 못해" in kept.applicability_note

