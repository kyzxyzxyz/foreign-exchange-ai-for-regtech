"""필요서류 적용 판단(services/reason_code/applicability.py).

규칙이 법령 원문에서 찾은 서류 후보를 LLM이 후보 안에서만 해당 / 조건부 / 해당 없음으로 나눈다.
실제 LLM 대신 정해진 JSON을 돌려주는 가짜 서비스로 결과 반영 규칙을 확인한다.
"""

from __future__ import annotations

import pytest

import config.settings as config_settings
from schemas.analysis import RegulationMatch, RequiredDocumentItem, RequiredDocumentsResult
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
        self.last_user = user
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


def test_not_applicable_judgement_is_only_a_suggestion(judge):
    """AI가 해당 없음이라 해도 서류를 빼지 않고, 근거와 함께 제안으로만 붙인다(41.127)."""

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

    assert [item.name for item in judged.items] == [item.name for item in result.items]
    assert judged.excluded_items == []
    school_item = judged.items[school]
    assert not school_item.is_conditional and school_item.applicability is None
    assert school_item.ai_suggestion == "not_applicable" and school_item.ai_verified
    assert school_item.ai_reason == "해외유학생만 해당하는 서류 (근거: 제4-5조 “다만, 해외유학생은 이후에도 매연도별로”)"
    assert judged.items[stay].ai_suggestion is None
    assert judged.judged_by == "가짜 LLM"
    assert judged.judge_notice is None


def test_conditional_judgement_does_not_unblock_the_document(judge):
    """AI가 조건부라 해도 필수 서류는 그대로 두고(체크하거나 해당 없음 처리해야 진행) 제안만 붙인다."""

    result = _candidates()
    judge({"documents": [
        {"id": i, "applicability": "conditional", "article": "제4-5조", "quote": "해외유학생은 이후에도 매연도별로", "reason": "해외유학생인 경우"}
        for i in range(len(result.items))
    ]})

    judged = _judge(result)

    assert [item.name for item in judged.items] == [item.name for item in result.items]
    assert not any(item.is_conditional for item in judged.items)
    assert all(item.ai_suggestion == "conditional" and item.ai_verified for item in judged.items)


def test_generic_evidence_is_added_when_every_candidate_is_conditional(judge):
    """필수 서류가 하나도 없으면('(요구 시)' 서류만 있으면) 검색된 제4-2조의 일반 증빙서류를 맨 앞에 붙인다."""

    requested = "기타 신고기관의 장이 필요하다고 인정하는 서류 (요구 시)"
    result = RequiredDocumentsResult(
        items=[RequiredDocumentItem(name=requested, is_conditional=True, source_article="제4-5조")],
        extraction_status="COMPLETE",
    )
    judge({"documents": [{"id": 0, "applicability": "conditional", "quote": "", "reason": "요구 시"}]})

    judged = _judge(result)

    assert [item.name for item in judged.items] == ["지급등의 사유와 금액을 입증하는 서류", requested]
    assert judged.items[0].source_article == "제4-2조" and not judged.items[0].is_conditional


def test_generic_evidence_is_never_excluded(judge):
    result = build_required_documents_result(_TRIP, [_ARTICLE_4_2])
    assert [item.name for item in result.items] == ["지급등의 사유와 금액을 입증하는 서류"]
    judge({"documents": [{"id": 0, "applicability": "not_applicable", "article": "제4-2조",
                          "quote": "지급등을 하고자 하는 자는 외국환은행의 장에게", "reason": "잘못된 판단"}]})

    judged = _judge(result)

    assert [item.applicability for item in judged.items] == ["required"]
    assert judged.excluded_items == []


@pytest.mark.parametrize("value", ["required", "conditional", "not_applicable"])
@pytest.mark.parametrize("quote", ["다만, 해외유학생은 이후에도 매연도별로", "지어낸 문장입니다"])
def test_checklist_is_the_same_whatever_the_ai_answers(judge, value, quote):
    """AI 답이 실행마다 달라도 체크리스트(서류 목록·순서·조건부 표시)는 같다. 달라지는 것은 제안뿐이다."""

    result = _candidates()
    judge({"documents": [
        {"id": i, "applicability": value, "article": "제4-5조", "quote": quote, "reason": "이유"}
        for i in range(len(result.items))
    ]})

    judged = _judge(result)

    assert [(item.name, item.is_conditional) for item in judged.items] == [
        (item.name, item.is_conditional) for item in result.items
    ]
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


def test_suggestion_without_verifiable_quote_is_marked_unverified(judge):
    """근거 구절이 원문에 없으면 제안에 "근거 미확인"(ai_verified=False)을 표시한다."""

    result = _candidates()
    school = next(i for i, item in enumerate(result.items) if item.name.startswith("재학증명서"))
    judge({"documents": [{"id": school, "applicability": "not_applicable", "article": "제4-2조제2항",
                          "quote": "원문에 없는 지어낸 문장입니다", "reason": "제4-2조제2항에 따라 해당 없음"}]})

    judged = _judge(result)

    assert judged.excluded_items == []
    kept = next(item for item in judged.items if item.name.startswith("재학증명서"))
    assert kept.applicability is None and not kept.is_conditional
    assert kept.ai_suggestion == "not_applicable" and not kept.ai_verified
    # 근거 구절을 확인하지 못했으므로 조문 번호는 적지 않고 이유만 남긴다.
    assert kept.ai_reason == "제4-2조제2항에 따라 해당 없음"

    stay = next(i for i, item in enumerate(result.items) if item.name.startswith("해외체재"))
    applicability.reset_cache()
    judge({"documents": [{"id": stay, "applicability": "conditional", "quote": "지어낸 조건", "reason": "조건부"}]})
    kept = next(item for item in _judge(result).items if item.name.startswith("해외체재"))
    assert not kept.is_conditional and not kept.ai_verified
    assert kept.ai_suggestion == "conditional" and kept.ai_reason == "조건부"


def test_requested_document_judged_conditional_needs_no_quote(judge):
    """이미 조건부('(요구 시)')인 서류를 AI도 조건부라 하면 근거 구절 확인 없이 조건부로 두고 안내를 겹치지 않는다."""

    requested = "기타 신고기관의 장이 필요하다고 인정하는 서류 (요구 시)"
    items = [
        RequiredDocumentItem(name="해외체재 또는 해외유학을 입증할 수 있는 서류", source_article="제4-5조",
                             source_law_name="외국환거래규정"),
        RequiredDocumentItem(name=requested, is_conditional=True, source_article="제4-5조",
                             source_law_name="외국환거래규정"),
    ]
    result = RequiredDocumentsResult(items=items, extraction_status="COMPLETE")
    judge({"documents": [
        {"id": 0, "applicability": "required", "quote": "", "reason": "필요"},
        {"id": 1, "applicability": "conditional", "quote": requested, "reason": "요구 시에만 제출"},
    ]})

    kept = next(item for item in _judge(result).items if item.name == requested)
    assert kept.applicability == "conditional" and kept.is_conditional
    assert kept.ai_suggestion is None and kept.ai_reason is None
    assert kept.applicability_note == "서류 이름에 적힌 대로 요구할 때만 냅니다."

    # 근거 없이 '해당 없음'이라 한 판단은 그대로 따르지 않고 안내로만 남긴다.
    applicability.reset_cache()
    judge({"documents": [{"id": 1, "applicability": "not_applicable", "quote": "지어낸 문장", "reason": "해당 없음"}]})
    judged = _judge(result)
    kept = next(item for item in judged.items if item.name == requested)
    assert judged.excluded_items == [] and kept.ai_suggestion == "not_applicable"


def test_wrong_article_number_is_replaced_by_the_article_containing_the_quote(judge):
    result = _candidates()
    school = next(i for i, item in enumerate(result.items) if item.name.startswith("재학증명서"))
    judge({"documents": [{"id": school, "applicability": "not_applicable", "article": "제4-2조",
                          "quote": "해외유학생은 이후에도 매연도별로", "reason": "해외유학생만 해당"}]})

    judged = _judge(result)

    school_item = next(item for item in judged.items if item.name.startswith("재학증명서"))
    assert "근거: 제4-5조" in school_item.ai_reason and school_item.ai_verified


def test_quoting_only_the_document_name_is_not_a_verified_basis(judge):
    """서류 이름을 그대로 인용한 것은 조건·대상의 근거가 아니므로 근거 미확인 제안으로 둔다."""

    result = _candidates()
    stay = next(i for i, item in enumerate(result.items) if item.name.startswith("해외체재"))
    judge({"documents": [{"id": stay, "applicability": "conditional", "article": "제4-5조",
                          "quote": "해외체재 또는 해외유학을 입증할 수 있는 서류", "reason": "거래 정보로는 판단 불가"}]})

    kept = next(item for item in _judge(result).items if item.name.startswith("해외체재"))
    assert not kept.is_conditional
    assert kept.ai_suggestion == "conditional" and not kept.ai_verified



# --- 서식 첨부서류 ------------------------------------------------------------------

_ARTICLE_9_39 = RegulationMatch(
    law_name="외국환거래규정",
    article="제9-39조",
    file_name="외국환거래규정.pdf",
    content=(
        "제9-39조(신고절차) ② 거주자가 외국에 있는 부동산 또는 이에 관한 권리를 취득하고자 하는 경우에는 "
        "별지 제9-12호 서식의 부동산취득신고(수리)서를 지정거래외국환은행의 장에게 제출하여 신고수리를 받아야 한다."
    ),
    score=0.8,
)


def _real_estate(name: str) -> tuple[ReasonCode, list[RequiredDocumentItem]]:
    reason_code = ReasonCode(
        code="FX-0050", name=name, category="자본거래", description=f"{name} 관련 외환거래",
        keywords=["해외부동산"], required_documents=["CSV 테스트 서류"], regulation_tags=["REAL_ESTATE"],
    )
    form = "별지 제9-12호 서식"
    items = [
        RequiredDocumentItem(name="부동산취득신고(수리)서", source_article="제9-39조", form_reference=form),
        RequiredDocumentItem(name="부동산매매계약서", source_article="제9-39조", form_reference=form,
                             attachment_of="부동산취득신고(수리)서"),
        RequiredDocumentItem(name="부동산감정서", source_article="제9-39조", form_reference=form,
                             attachment_of="부동산취득신고(수리)서"),
    ]
    return reason_code, items


def _judge_real_estate(name, answer, judge):
    llm = judge(answer)
    reason_code, items = _real_estate(name)
    result = RequiredDocumentsResult(items=items, extraction_status="COMPLETE")
    judged = applicability.judge_required_documents(
        result, reason_code=reason_code, regulation_matches=[_ARTICLE_9_39, _ARTICLE_4_2], analysis=None
    )
    return judged, llm


def test_form_attachments_follow_the_declaration_and_are_not_judged_alone(judge):
    """서식 첨부서류는 AI가 서식 본문을 보지 못하므로 따로 묻지 않고, 그 서식의 신고서를 따른다."""

    captured = {}

    class _Spy:
        def chat_json(self, system, user):
            captured["user"] = user
            return {"documents": [{"id": 0, "applicability": "required", "article": "제9-39조",
                                   "quote": "부동산취득신고(수리)서를 지정거래외국환은행의 장에게 제출", "reason": "취득"}]}

    applicability.reset_cache()
    judge(None)  # 설정만 맞추고 서비스는 아래에서 바꾼다
    applicability._judge_tiers = lambda: [fallback.Tier("api", "가짜 LLM", lambda: True, lambda: _Spy())]
    reason_code, items = _real_estate("해외부동산 취득(주택)")
    judged = applicability.judge_required_documents(
        RequiredDocumentsResult(items=items, extraction_status="COMPLETE"),
        reason_code=reason_code, regulation_matches=[_ARTICLE_9_39], analysis=None,
    )

    assert '"id": 1' not in captured["user"]  # 첨부서류는 후보 번호로 묻지 않는다
    assert "부동산매매계약서" in captured["user"]  # 신고서의 첨부서류라는 정보는 함께 준다
    assert [item.name for item in judged.items] == ["부동산취득신고(수리)서", "부동산매매계약서", "부동산감정서"]
    assert judged.items[0].applicability == "required"
    assert "서식(별지 제9-12호 서식) 첨부서류" in judged.items[1].applicability_note


def test_declaration_not_applicable_is_suggested_and_attachments_stay(judge):
    """신고서에 해당 없음을 제안해도 신고서·첨부서류를 빼지 않는다. 은행원이 신고서를 해당 없음으로 처리하면
    화면에서 첨부서류도 함께 처리된다."""

    judged, _ = _judge_real_estate(
        "해외부동산 처분대금 회수",
        {"documents": [{"id": 0, "applicability": "not_applicable", "article": "제9-39조",
                        "quote": "부동산 또는 이에 관한 권리를 취득하고자 하는 경우", "reason": "처분대금 회수는 취득이 아님"}]},
        judge,
    )

    assert judged.excluded_items == []
    assert [item.name for item in judged.items] == ["부동산취득신고(수리)서", "부동산매매계약서", "부동산감정서"]
    assert judged.items[0].ai_suggestion == "not_applicable" and judged.items[0].ai_verified
    assert [item.ai_suggestion for item in judged.items[1:]] == [None, None]


def test_quote_with_small_differences_is_still_verified(judge):
    """따옴표·괄호·가운뎃점 표기나 한두 글자 차이는 같은 구절로 본다."""

    judged, _ = _judge_real_estate(
        "해외부동산 처분대금 회수",
        {"documents": [{"id": 0, "applicability": "not_applicable", "article": "제9-39조",
                        "quote": "부동산 또는 이에 관한 권리를 ‘취득’하려는 경우", "reason": "취득이 아님"}]},
        judge,
    )

    assert judged.items[0].name == "부동산취득신고(수리)서" and judged.items[0].ai_verified


def test_full_article_text_is_used_when_the_search_result_is_cut(judge):
    """검색 결과가 조문 일부여도(제2항 제1호까지만) 조문 전문으로 판단하고 근거를 확인한다."""

    cut = RegulationMatch(
        law_name="외국환거래규정", article="제9-39조", file_name="외국환거래규정.pdf", score=0.8,
        content="제9-39조(신고수리절차)\n② 별지 제9-12호 서식의 부동산취득신고(수리)서를 작성하여 신고하여 수리를 받아야 한다.\n"
                "1. 거주자가 주거 이외의 목적으로 외국에 있는 부동산을 취득하는 경우",
    )
    full = cut.content + "\n2. 거주자 본인 또는 거주자의 배우자가 해외에서 체재할 목적으로 주거용 주택을 취득하는 경우"
    captured = {}

    class _Spy:
        def chat_json(self, system, user):
            captured["user"] = user
            return {"documents": [{"id": 0, "applicability": "required", "article": "제9-39조",
                                   "quote": "체재할 목적으로 주거용 주택을 취득하는 경우", "reason": "주거용 주택도 신고 대상"}]}

    applicability.reset_cache()
    judge(None)
    applicability._judge_tiers = lambda: [fallback.Tier("api", "가짜 LLM", lambda: True, lambda: _Spy())]
    reason_code, items = _real_estate("해외부동산 취득(주택)")
    judged = applicability.judge_required_documents(
        RequiredDocumentsResult(items=items, extraction_status="COMPLETE"),
        reason_code=reason_code, regulation_matches=[cut], analysis=None,
        article_lookup=lambda law, article: full if article == "제9-39조" else None,
    )

    assert "주거용 주택을 취득하는 경우" in captured["user"]
    assert "근거: 제9-39조" in judged.items[0].applicability_note


def test_generic_evidence_is_never_made_conditional(judge):
    """무증빙 처리(제4-3조) 여부는 지급절차 판정이 정하므로, 일반 증빙서류를 조건부로 낮추지 않는다."""

    result = build_required_documents_result(_TRIP, [_ARTICLE_4_2])
    judge({"documents": [{"id": 0, "applicability": "conditional", "article": "제4-2조",
                          "quote": "지급등을 하고자 하는 자는 외국환은행의 장에게", "reason": "제4-3조 한도 내면 무증빙"}]})

    judged = _judge(result)

    assert [(item.applicability, item.is_conditional) for item in judged.items] == [("required", False)]



_FDI_PARENT = "해외직접투자신고서(보고서)"


def _fdi_result(*attachments, parent_conditional=False):
    return RequiredDocumentsResult(
        items=[
            RequiredDocumentItem(name=_FDI_PARENT, source_article="제9-5조", source_law_name="외국환거래규정"),
            *[
                RequiredDocumentItem(name=name, is_conditional=conditional, attachment_of=_FDI_PARENT,
                                     source_article="제9-5조", source_law_name="외국환거래규정")
                for name, conditional in attachments
            ],
        ],
        extraction_status="COMPLETE",
    )


def _judge_fdi(result):
    return applicability.judge_required_documents(
        result, reason_code=_TRIP, regulation_matches=[_ARTICLE_4_2],
        analysis={"transaction_category": "해외직접투자", "transaction_action": "지급", "normalized_purpose": "법인 설립"},
    )


def test_attachment_with_condition_in_its_name_gets_conditional_suggestion(judge):
    """AI가 이름에서 조건을 옮겨 적은 첨부서류에는 조건부 제안을 붙인다(체크리스트는 그대로)."""

    result = _fdi_result(
        ("사업계획서", False),
        ("합작인 경우 당해 사업에 관한 계약서", False),
        ("보증 또는 담보 제공시 해당 신고서", False),
        ("기타 신고기관의 장이 필요하다고 인정하는 서류 (요구 시)", True),
    )
    llm = judge({
        "documents": [{"id": 0, "applicability": "required", "quote": "", "reason": "신고 대상", "name_condition": ""}],
        "attachments": [
            {"id": "a0", "name_condition": ""},
            {"id": "a1", "name_condition": "합작인 경우"},
            {"id": "a2", "name_condition": "보증 또는 담보 제공시"},
            {"id": "a3", "name_condition": ""},
        ],
    })

    judged = _judge_fdi(result)
    by_name = {item.name: item for item in judged.items}
    assert not by_name["사업계획서"].is_conditional and by_name["사업계획서"].ai_suggestion is None
    joint = by_name["합작인 경우 당해 사업에 관한 계약서"]
    assert not joint.is_conditional and joint.ai_suggestion == "conditional" and joint.ai_verified
    assert joint.ai_reason == "서류 이름에 적힌 조건(“합작인 경우”)에 해당할 때만 냅니다."
    assert by_name["보증 또는 담보 제공시 해당 신고서"].ai_suggestion == "conditional"
    # '(요구 시)' 서류는 원래대로 조건부로 남고 제안을 겹치지 않는다.
    requested = by_name["기타 신고기관의 장이 필요하다고 인정하는 서류 (요구 시)"]
    assert requested.is_conditional and requested.ai_suggestion is None
    # AI에는 첨부서류마다 id를 붙여 보낸다.
    assert '"id": "a1", "name": "합작인 경우 당해 사업에 관한 계약서"' in llm.last_user


@pytest.mark.parametrize(
    "name_condition",
    ["금전대여인 경우", "사업계획서", ""],
    ids=["이름에 없는 문구", "이름 전체", "빈 문자열"],
)
def test_name_condition_not_in_the_name_is_ignored(judge, name_condition):
    """서류 이름에 없는 문구를 지어내거나 이름 전체를 옮기면 조건으로 보지 않는다."""

    judge({
        "documents": [{"id": 0, "applicability": "required", "quote": "", "reason": "신고 대상"}],
        "attachments": [{"id": "a0", "name_condition": name_condition}],
    })

    judged = _judge_fdi(_fdi_result(("사업계획서", False)))
    plan = next(item for item in judged.items if item.name == "사업계획서")
    assert plan.ai_suggestion is None and not plan.is_conditional


def test_name_condition_is_used_only_for_form_attachments(judge):
    """첨부서류가 아닌 후보는 이름에서 옮긴 문구로 조건부를 정하지 않는다(원문 구절로 판단한다).

    운영 서버에서 AI가 "해외체재 또는 해외유학을 입증할 수 있는"을 조건으로 옮겨 적어 유학 사유의 핵심 서류가
    조건부가 된 일이 있었다. 서류가 무엇을 입증하는지 설명하는 말은 조건이 아니다.
    """

    name = "해외체재 또는 해외유학을 입증할 수 있는 서류"
    result = RequiredDocumentsResult(
        items=[RequiredDocumentItem(name=name, source_article="제4-5조", source_law_name="외국환거래규정")],
        extraction_status="COMPLETE",
    )
    judge({"documents": [{"id": 0, "applicability": "required", "quote": "", "reason": "유학 경비",
                          "name_condition": "해외체재 또는 해외유학을 입증할 수 있는"}]})

    item = next(item for item in _judge_fdi(result).items if item.name == name)
    assert item.applicability == "required" and not item.is_conditional


def test_name_condition_without_ai_judgement_is_not_guessed(judge):
    """AI 판단이 없으면 이름의 조건을 코드 규칙으로 짐작하지 않고 후보를 그대로 둔다."""

    judge(RuntimeError("응답 없음"))

    judged = _judge_fdi(_fdi_result(("합작인 경우 당해 사업에 관한 계약서", False)))
    joint = next(item for item in judged.items if item.attachment_of)
    assert not joint.is_conditional
    assert judged.judge_notice


_FORM_LIST = ["예금, 신탁계약에 따른 채권의 발생등에 관한 거래", "금전의 대차계약에 따른 채권의 발생등에 관한 거래",
              "증권취득", "파생상품거래"]
_SECURITIES = ReasonCode(code="FX-0064", name="해외상장증권 투자", category="자본거래",
                         description="해외상장증권 투자 관련 외환거래", required_documents=[])


def test_listed_form_is_chosen_by_ai_from_the_list(judge):
    """제7-4조처럼 거래 유형별 서식 목록이 있으면 AI가 목록 안에서 이 거래의 유형을 고른다."""

    llm = judge({"id": 2, "reason": "외화증권을 취득하는 거래"})

    assert applicability.choose_listed_form(_FORM_LIST, reason_code=_SECURITIES, article="제7-4조") == 2
    assert '"id": 2, "거래 유형": "증권취득"' in llm.last_user
    # 같은 질문은 다시 묻지 않는다.
    assert applicability.choose_listed_form(_FORM_LIST, reason_code=_SECURITIES, article="제7-4조") == 2
    assert llm.calls == 1


@pytest.mark.parametrize(
    ("answer", "mode"),
    [({"id": None, "reason": "해당 유형 없음"}, "auto"), ({"id": 9}, "auto"), ({"reason": "id 없음"}, "auto"),
     (RuntimeError("응답 없음"), "auto"), ({"id": 2}, "mock")],
    ids=["해당 없음", "목록에 없는 id", "id 없음", "AI 실패", "Mock 모드"],
)
def test_listed_form_is_not_guessed_without_ai_choice(judge, answer, mode):
    """AI가 고르지 않거나 고를 수 없으면 단어 규칙으로 짐작하지 않고 신고서를 뽑지 않는다."""

    judge(answer, mode=mode)

    assert applicability.choose_listed_form(_FORM_LIST, reason_code=_SECURITIES, article="제7-4조") is None


def test_mapper_extracts_the_form_the_ai_chose(judge, monkeypatch):
    """mapper는 제7-4조 서식 목록 전체를 AI에 넘기고, AI가 고른 행의 서식과 첨부서류만 뽑는다."""

    from rag.form_resolver import ResolvedForm
    from services.reason_code import mapper

    class _Resolver:
        def resolve(self, reference, *, law_name=None):
            if "7-6" not in reference.replace(" ", ""):
                return []
            return [ResolvedForm(reference=reference, law_name=law_name or "", title="증권취득 신고서", text="",
                                 source_url="", attachment_documents=("증권취득 사유서", "증권취득 계약서"))]

    monkeypatch.setattr(mapper, "_load_form_resolver", lambda: _Resolver())
    llm = judge({"id": 2, "reason": "외화증권 취득"})
    match = RegulationMatch(
        law_name="외국환거래규정", article="제7-4조", file_name="regulation.pdf", score=0.7,
        content=(
            "제7-4조(신고등의 절차) ① 자본거래의 신고수리를 받고자 하거나 신고 또는 보고를 하고자 하는 자는 "
            "다음 각호의 1에서 정하는 신고(수리)서를 당해 자본거래의 신고(수리) 또는 보고기관에 제출하여야 한다.\n"
            "1. 예금, 신탁계약에 따른 채권의 발생등에 관한 거래：별지 제7-1호 서식\n"
            "2. 금전의 대차계약에 따른 채권의 발생등에 관한 거래：별지 제7-2호 서식\n"
            "3. 증권취득：별지 제7-6호, 서식\n"
            "4. 파생상품거래：별지 제7-7호 서식"
        ),
    )

    result = mapper.build_required_documents_result(_SECURITIES, [match])

    assert [item.name for item in result.items][:3] == ["증권취득 신고서", "증권취득 사유서", "증권취득 계약서"]
    assert '"거래 유형": "파생상품거래"' in llm.last_user
