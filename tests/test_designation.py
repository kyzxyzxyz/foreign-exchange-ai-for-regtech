"""거래외국환은행 지정 대상 판단(services/reason_code/designation.py)과 지급절차 판정 반영.

예전에는 사유코드 구분이 "자본거래"인지로 지정 대상을 짐작했지만, 제10-11조제1항은 해외유학·체재
경비(제4호) 같은 경상거래도 열거한다. AI가 호를 고르고 원문 인용을 확인한다.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

import config.settings as config_settings
import render_api
from schemas.analysis import RegulationMatch
from schemas.reason_code import ReasonCode
from services import fallback
from services.payment_procedure import evaluate_payment_procedure
from services.reason_code import designation

# 운영 색인의 제10-11조 전문 앞부분과 같은 모양(삭제된 호, 줄이 바뀐 개정 표시, 쪽 꼬리말 포함).
_ARTICLE_10_11 = (
    "제10-11조(거래외국환은행 지정 등) ① 다음 각호의 1에 해당하는 거래당사자는 외국환거래의 신고 등 및 사후관리\n"
    "를 위하여 거래외국환은행을 지정하여야 한다.\n"
    "1. 제2-28조제1항의 규정에 의하여 환전업무를 영위하는 자\n"
    "3. 제4-4조제1항제3호 및 제8호, 제2항의 규정에 따라 지급하고자 하는 자 <재정경제부고시 제2007-62호, 2007.\n"
    "12. 17. 신설>\n"
    "4. 제4-5조 제2항 및 제6항의 규정에 의하여 해외여행경비를 지급하고자 하는 자 <기획재정부고시 제2008-6호,\n"
    "2008. 6. 2. 개정>\n"
    "5. <삭 제> <기획재정부고시 제2020-21호, 2020. 8. 4. 개정>\n"
    "12. 제7-14조 및 제7-15조의 규정에 의하여 자금을 차입(현지금융은 포함하지 않는다)하고자 하는 자 법제처"
    "                111                국가법령정보센터\n외국환거래규정\n"
    "18. 제9-5조제1항 및 제2항의 규정에 의하여 해외직접투자를 하고자 하는 자\n"
    "19. 제9장제2절의 규정에 의하여 해외지사를 설치ㆍ운영하고자 하는 자\n"
    "20. 기타 한국은행총재가 필요하다고 인정하는 자 <재정경제부고시 제2007-62호, 2007. 12. 17. 개정>\n"
    "② 제1항의 규정에 의하여 거래외국환은행으로 지정신청을 받은 외국환은행은 지정명부에 등록하여야 한다."
)
_ARTICLE_4_5 = RegulationMatch(
    law_name="외국환거래규정", article="제4-5조", file_name="regulation.pdf", score=0.7,
    content="제4-5조(해외여행경비 지급절차) ② 해외체재자 및 해외유학생이 해외여행경비를 지급하고자 하는 경우에는 "
            "거래외국환은행을 지정하여야 하며, 해외체재 또는 해외유학을 입증할 수 있는 서류를 제출하여야 한다.",
)
_STUDY = ReasonCode(code="FX-0021", name="해외유학비(등록금)", category="경상거래", description="해외유학 등록금",
                    keywords=[], required_documents=[], regulation_tags=[])


# 조문 → (장, 절). 실제로는 법령 원문 PDF의 장·절 제목으로 계산한다(designation.article_locations).
_LOCATIONS = {"제4-5조": (4, None), "제9-18조": (9, 2), "제9-5조": (9, 1), "제7-14조": (7, 3), "제4-2조": (4, None)}


def _match(article, content="원문"):
    return RegulationMatch(law_name="외국환거래규정", article=article, file_name="regulation.pdf", content=content)


def _judge(matches):
    return designation.judge_designation(_STUDY, regulation_matches=matches, article_lookup=_lookup, locations=_LOCATIONS)


def _lookup(law_name, article):
    return {"제10-11조": _ARTICLE_10_11, "제4-5조": _ARTICLE_4_5.content}.get(article)


class _FakeLLM:
    def __init__(self, answer):
        self.answer, self.calls, self.last_user = answer, 0, ""

    def chat_json(self, system, user):
        self.calls += 1
        self.last_user = user
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def judge(monkeypatch):
    designation.reset_cache()

    def _use(answer, mode="auto"):
        llm = _FakeLLM(answer)
        settings = config_settings.Settings(_env_file=None, llm_mode=mode)
        monkeypatch.setattr(designation, "get_settings", lambda: settings)
        monkeypatch.setattr(designation, "_judge_tiers",
                            lambda: [fallback.Tier("api", "가짜 LLM", lambda: True, lambda: llm)])
        return llm

    yield _use
    designation.reset_cache()


def test_items_are_parsed_from_article_text():
    items = designation.parse_items(_ARTICLE_10_11)

    assert sorted(items) == [1, 3, 4, 12, 18, 19, 20]  # 삭제된 제5호는 뺀다
    assert items[4] == "제4-5조 제2항 및 제6항의 규정에 의하여 해외여행경비를 지급하고자 하는 자"
    assert "법제처" not in items[12] and "<" not in items[3]


def test_study_abroad_is_designation_target_even_though_it_is_current_transaction(judge):
    llm = judge({"item": 4, "quote": "해외여행경비를 지급하고자 하는 자", "reason": "해외유학생의 유학경비 지급"})

    result = _judge([_ARTICLE_4_5, _match("제4-2조")])

    assert result.required is True and result.item == 4
    assert result.basis == "외국환거래규정 제10-11조제1항제4호: 제4-5조 제2항 및 제6항의 규정에 의하여 해외여행경비를 지급하고자 하는 자"
    # AI에는 근거 조문과 관련된 후보 호(제4호)만 보내고, 근거 조문 원문을 함께 보낸다.
    assert '"item": 4' in llm.last_user and '"item": 18' not in llm.last_user and '"item": 3' not in llm.last_user
    assert "해외체재자 및 해외유학생" in llm.last_user
    _judge([_ARTICLE_4_5, _match("제4-2조")])
    assert llm.calls == 1  # 같은 질문은 캐시를 쓴다


@pytest.mark.parametrize(
    ("articles", "expected"),
    [(["제4-5조"], [4]), (["제9-18조"], [19]), (["제9-5조"], [18]), (["제7-14조"], [12]), (["제4-2조"], []),
     (["제7-31조"], [])],
    ids=["조문 참조(제4-5조)", "절 참조(제9장제2절)", "제9-5조", "제7-14조", "일반 지급(제4-2조)", "증권 취득"],
)
def test_candidates_come_from_article_and_section_references(articles, expected):
    items = designation.parse_items(_ARTICLE_10_11)
    assert designation.candidate_items(items, articles, _LOCATIONS) == expected


def test_quote_from_the_cited_article_is_accepted(judge):
    """호 원문 대신 근거 조문(제4-5조 제2항)의 대상 구절을 인용해도 인정한다."""

    judge({"item": 4, "quote": "해외체재자 및 해외유학생이 해외여행경비를 지급하고자 하는 경우", "reason": "유학생"})

    assert _judge([_ARTICLE_4_5]).required is True


def test_no_candidate_means_not_designation_target_without_asking_ai(judge):
    llm = judge({"item": 3, "quote": "지급하고자 하는 자"})

    result = _judge([_match("제4-2조")])

    assert result.required is False and result.basis is None and result.notice is None
    assert llm.calls == 0  # 후보가 없으면 AI에 묻지 않는다(관계없는 호를 고르는 일을 막음)


def test_ai_can_say_candidate_does_not_apply(judge):
    judge({"item": None, "reason": "일반 해외여행자라 제2항 대상이 아님"})

    result = _judge([_ARTICLE_4_5])

    assert result.required is False and result.notice is None


@pytest.mark.parametrize(
    ("answer", "mode"),
    [({"item": 4, "quote": "해외직접투자를 하고자 하는 자"}, "auto"), ({"item": 18, "quote": "해외직접투자를 하고자 하는 자"}, "auto"),
     (RuntimeError("응답 없음"), "auto"), ({"item": 4, "quote": "해외여행경비를 지급하고자 하는 자"}, "mock")],
    ids=["근거에 없는 구절 인용", "후보에 없는 호", "AI 실패", "Mock 모드"],
)
def test_unverified_or_missing_judgement_is_not_guessed(judge, answer, mode):
    judge(answer, mode=mode)

    result = _judge([_ARTICLE_4_5])

    # 지정 대상이 아닌 것으로 판정하되, 어느 호의 후보였는지 안내한다.
    assert result.required is None and "제10-11조제1항 제4호" in result.notice


def test_procedure_uses_designation_basis_and_notice():
    blocked = evaluate_payment_procedure(
        designated_bank_status="NONE", designation_required=True,
        designation_basis="외국환거래규정 제10-11조제1항제4호: 제4-5조 제2항 …",
        is_documented=True, amount_usd=Decimal("3000"), accumulated_usd=Decimal("0"),
    )
    assert not blocked.can_proceed_as_selected
    assert "거래외국환은행을 지정해야 하는 거래(외국환거래규정 제10-11조제1항제4호" in blocked.message
    assert "자본거래" not in blocked.message

    unknown = evaluate_payment_procedure(
        designated_bank_status="NONE", designation_required=False, designation_notice="원문과 대조하세요.",
        is_documented=True, amount_usd=Decimal("3000"), accumulated_usd=Decimal("0"),
    )
    assert unknown.can_proceed_as_selected and unknown.notice == "원문과 대조하세요."


@pytest.mark.parametrize(
    ("extra", "blocked"),
    [({"designation_required": True, "designation_basis": "제10-11조제1항제4호"}, True),
     ({"designation_required": False}, False),
     ({"is_capital_transaction": True}, True)],
    ids=["지정 대상", "지정 대상 아님", "예전 화면 요청"],
)
def test_procedure_api_accepts_designation(extra, blocked):
    body = {"designated_bank_status": "NONE", "is_documented": True, "amount_usd": "3000",
            "accumulated_usd": "0", **extra}
    response = TestClient(render_api.app).post("/api/payment-procedure", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["can_proceed_as_selected"] is (not blocked)


def test_customer_type_and_residence_are_sent_to_ai(judge):
    """②에서 확정한 고객 유형·거주자 구분을 함께 보낸다(“거주자인지 몰라 뺐다”는 오판을 줄임)."""

    llm = judge({"item": None, "reason": "해당 없음"})

    designation.judge_designation(_STUDY, regulation_matches=[_ARTICLE_4_5], article_lookup=_lookup,
                                  locations=_LOCATIONS, customer={"customer_type": "CORPORATE", "residence_status": "RESIDENT"})

    assert '"고객 유형": "법인"' in llm.last_user and '"거주자 구분": "거주자"' in llm.last_user


_ARTICLE_4_5_FULL = (
    "제4-5조(해외여행경비 지급절차) ① 해외여행자는 다음 각호의 1에 해당하는 해외여행경비를 지급할 수 있다.\n"
    "1. 일반해외여행자의 해외여행경비 3. 외국에서의 치료비\n"
    "② 해외체재자 및 해외유학생이 해외여행경비를 지급하고자 하는 경우에는 거래외국환은행을 지정하여야 하며,\n"
    "해외체재 또는 해외유학을 입증할 수 있는 서류를 제출하여야 한다. 법제처   44   국가법령정보센터\n외국환거래규정\n"
    "③ 일반해외여행자는 지정을 요하지 아니한다.\n"
    "⑥ 해외여행자는 해외여행경비를 신용카드등으로 지급할 수 있다. 다만, 외국인거주자의 경우 지정거래외국환은행을\n"
    "통하여 지급할 수 있다. <기획재정부고시 제2008-6호, 2008. 6. 2. 본문개정>\n"
    "⑦ 법인은 소속 임직원에게 해외여행경비를 지급할 수 있다."
)


def test_only_the_referenced_paragraphs_are_sent(judge):
    """후보 호가 가리키는 항(제4-5조 제2항·제6항)만 잘라 보낸다. 제1항의 일반 여행·치료비 목록은 보내지 않는다."""

    llm = judge({"item": None, "reason": "일반 해외여행자"})

    designation.judge_designation(
        _STUDY, regulation_matches=[_match("제4-5조")], locations=_LOCATIONS,
        article_lookup=lambda law, article: {"제10-11조": _ARTICLE_10_11, "제4-5조": _ARTICLE_4_5_FULL}.get(article),
    )

    assert "[외국환거래규정 제4-5조 제2항]" in llm.last_user and "[외국환거래규정 제4-5조 제6항]" in llm.last_user
    assert "외국인거주자의 경우 지정거래외국환은행" in llm.last_user  # 제6항 단서까지 보낸다
    assert "외국에서의 치료비" not in llm.last_user and "일반해외여행자는 지정을 요하지" not in llm.last_user
    assert "법제처" not in llm.last_user and "<기획재정부고시" not in llm.last_user


def test_paragraphs_are_split_by_circled_numbers():
    paragraphs = designation._paragraphs(_ARTICLE_4_5_FULL)

    assert sorted(paragraphs) == [1, 2, 3, 6, 7]  # 빠진 항(④·⑤)이 있어도 다음 항을 찾는다
    assert paragraphs[2].startswith("② 해외체재자 및 해외유학생") and paragraphs[2].endswith("서류를 제출하여야 한다.")
