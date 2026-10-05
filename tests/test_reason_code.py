"""사유코드 Vector Search 테스트 (섹션 37 - 사유코드).

임의의 숫자 가중치 점수식을 쓰지 않는다는 원칙(섹션 12)에 따라, 여기서는
Embedding 유사도 기반 Top-K 검색이 그럴듯한 후보를 반환하는지만 검증한다.
"""

from __future__ import annotations

import pytest

import config.settings as config_settings
from services.reason_code import mapper as mapper_module
from services.reason_code.mapper import ReasonCodeMapper, build_required_documents_result
from services import embedding_client as embedding_client_module


def test_clear_purpose_returns_matching_top_candidate():
    """명확한 거래 목적: 해외부동산 취득 문맥이 부동산 관련 사유코드를 1순위로 반환한다."""

    mapper = ReasonCodeMapper()
    candidates = mapper.search("해외 주택 구매 목적으로 계약금 송금하려고 함", top_k=5)

    assert candidates
    assert "부동산" in candidates[0].reason_code.name or "REAL_ESTATE" in candidates[0].reason_code.regulation_tags


def test_similar_purpose_matches_study_abroad_category():
    """유사 거래 목적: 표현이 달라도(등록금/학비) 유학 관련 사유코드가 후보에 포함된다."""

    mapper = ReasonCodeMapper()
    candidates = mapper.search("미국 대학교 등록금 납부 목적의 송금", top_k=5)

    codes_and_names = [(c.reason_code.code, c.reason_code.name) for c in candidates]
    assert any("유학" in name or "학비" in name for _, name in codes_and_names)


def test_multiple_candidates_are_distinct():
    """복수 후보: Top-K 검색은 서로 다른 사유코드를 여러 건 반환한다."""

    mapper = ReasonCodeMapper()
    candidates = mapper.search("수입 물품대금 결제", top_k=5)

    assert len(candidates) >= 2
    codes = [c.reason_code.code for c in candidates]
    assert len(set(codes)) == len(codes)  # 중복 없음
    for c in candidates:
        assert 0.0 <= c.score <= 1.0


def test_keyword_match_ignores_spacing():
    """일치 키워드: "해외 법인 설립"처럼 띄어 써도 키워드 "법인설립"과 일치로 본다."""

    mapper = ReasonCodeMapper()
    candidates = mapper.search("해외 법인 설립 해외 법인 설립", top_k=100)  # 순위와 상관없이 전체에서 확인

    fdi = next(c for c in candidates if c.reason_code.code == "FX-0054")
    assert "법인설립" in fdi.matched_keywords


def test_no_match_when_reason_code_table_is_empty(monkeypatch, tmp_path):
    """매칭 결과 없음: 사유코드가 하나도 없으면 검색 결과도 빈 리스트다."""

    class _FakeResult:
        def scalars(self):
            return self

        def all(self):
            return []

    class _FakeSession:
        def execute(self, *_args, **_kwargs):
            return _FakeResult()

    class _FakeSessionCtx:
        def __enter__(self):
            return _FakeSession()

        def __exit__(self, *_exc):
            return False

    import config.settings as config_settings

    fake_settings = config_settings.Settings(chroma_persist_dir=str(tmp_path / "chroma_empty_test"))

    monkeypatch.setattr(mapper_module, "get_session", lambda: _FakeSessionCtx())
    monkeypatch.setattr(mapper_module, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(embedding_client_module, "get_settings", lambda: fake_settings)

    mapper = ReasonCodeMapper()
    count = mapper.build_index(force=True)

    assert count == 0
    assert mapper.search("아무 의미 없는 질의") == []


def test_index_follows_reason_code_master_changes(monkeypatch, tmp_path):
    """관리자 화면처럼 DB의 사유코드를 추가·비활성화하면 다음 검색부터 반영된다."""

    import config.settings as config_settings
    from database.models import ReasonCode as ReasonCodeORM
    from tests.conftest import make_isolated_get_session

    fake_settings = config_settings.Settings(
        llm_mode="mock", chroma_persist_dir=str(tmp_path / "chroma_refresh_test")
    )
    get_session = make_isolated_get_session(tmp_path)
    monkeypatch.setattr(mapper_module, "get_session", get_session)
    monkeypatch.setattr(mapper_module, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(embedding_client_module, "get_settings", lambda: fake_settings)

    def _add(code: str, name: str, keyword: str) -> None:
        with get_session() as session:
            session.add(
                ReasonCodeORM(
                    code=code, name=name, category="경상거래", description=f"{name} 송금",
                    keywords=[keyword], required_documents=[], regulation_tags=[],
                )
            )

    _add("FX-9001", "해외유학 학비", "유학")
    mapper = ReasonCodeMapper()
    assert [c.reason_code.code for c in mapper.search("해외유학 학비 송금")] == ["FX-9001"]

    _add("FX-9002", "가상자산 매입", "가상자산")
    codes = [c.reason_code.code for c in ReasonCodeMapper().search("가상자산 매입 송금")]
    assert codes[0] == "FX-9002"

    with get_session() as session:
        session.query(ReasonCodeORM).filter_by(code="FX-9002").update({"is_active": False})
    codes = [c.reason_code.code for c in ReasonCodeMapper().search("가상자산 매입 송금")]
    assert codes == ["FX-9001"]


def test_required_documents_result_from_reason_code():
    """build_required_documents_result는 RAG 조문 매치가 있어야 서류를 추출한다.

    matches 없이 호출하면 설계상 항상 빈 결과만 반환하므로(render_api.py/
    frontend/regulation.py와 동일한 순서), 실제 서비스와 동일하게
    search_intent="required_documents"로 검색한 결과를 넘겨야 한다.
    """

    from rag.retriever import RagRetriever

    mapper = ReasonCodeMapper()
    candidates = mapper.search("해외 주택 구매 목적으로 계약금 송금하려고 함", top_k=1)
    reason_code = candidates[0].reason_code
    regulation_matches = RagRetriever().search(
        reason_code.name,
        top_k=3,
        regulation_tags=reason_code.regulation_tags,
        search_intent="required_documents",
    )
    result = build_required_documents_result(reason_code, regulation_matches)

    assert result.items
    assert all(item.checked is False for item in result.items)


def test_required_documents_are_extracted_from_rag_core_article():
    """RAG 핵심 조문에서 신고서 + 번호 목록을 체크리스트로 변환한다."""

    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode
    from services.reason_code.mapper import build_required_documents_result

    reason_code = ReasonCode(
        code="FX-0054",
        name="해외직접투자(법인설립)",
        category="자본거래",
        description="해외직접투자 관련 거래",
        keywords=["해외직접투자", "법인설립"],
        required_documents=["CSV 테스트 서류"],
        regulation_tags=["FDI"],
    )
    match = RegulationMatch(
        law_name="외국환거래규정",
        article="제9-5조",
        file_name="regulation.pdf",
        content=(
            "제9-5조(해외직접투자의 신고 등) ③ 해외직접투자를 하고자 하는 자는 "
            "별지 제9-1호 서식의 해외직접투자신고서(보고서)에 다음 각 호의 서류를 "
            "첨부하여 외국환은행의 장에게 제출하여야 한다.\n"
            "1. 사업계획서(자금조달 및 운용계획 포함)\n"
            "2. 조세체납이 없음을 입증하는 서류"
        ),
        score=0.7,
    )

    result = build_required_documents_result(reason_code, [match])
    names = [item.name for item in result.items]

    assert "해외직접투자신고서(보고서)" in names
    assert "사업계획서(자금조달 및 운용계획 포함)" in names
    assert "조세체납이 없음을 입증하는 서류" in names
    assert "CSV 테스트 서류" not in names
    assert "제9-5조" in (result.source_note or "")


def test_institution_reporting_article_falls_back_to_reason_code_documents():
    """기관장이 제출하는 보고서는 고객 필요서류로 오인하지 않는다.

    다만 폴백 시 ``reason_codes.csv``의 예시 목록은 사용하지 않는다(설계 변경,
    ``build_required_documents_result`` 독스트링 참고) - 법령 원문에서 거래
    당사자 제출서류를 찾지 못하면 예시 데이터 대신 빈 목록과 안내 문구를
    반환해야 한다.
    """

    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode
    from services.reason_code.mapper import build_required_documents_result

    reason_code = ReasonCode(
        code="FX-TEST",
        name="테스트 거래",
        category="자본거래",
        description="테스트",
        required_documents=["기존 테스트 서류"],
    )
    match = RegulationMatch(
        law_name="외국환거래규정",
        article="제9-22조",
        file_name="regulation.pdf",
        content="한국수출입은행장은 보고서를 작성하여 재정경제부장관에게 제출하여야 한다.",
        score=0.6,
    )

    result = build_required_documents_result(reason_code, [match])
    assert result.items == []
    assert "예시 데이터는 반환하지 않습니다" in (result.source_note or "")


def test_parenthesized_real_estate_form_name_is_extracted(monkeypatch):
    """부동산취득신고(수리)서처럼 괄호가 포함된 별지 서식명도 추출한다.

    FormResolver가 본문의 "별지 제9-12호" 참조를 실제 색인된 공식 서식과
    매칭하면 그 서식의 첨부서류 목록(부동산매매계약서 등)까지 함께 반환한다
    - 서식명 하나만 있는 PARTIAL이 아니라 첨부목록까지 확인된 COMPLETE가
    맞는 동작이다.

    서식 저장소는 법령 API 동기화 결과라 실행 환경마다 다르므로, API가 실제로
    내려주는 별지 제9-12호 HWP 파일(tests/fixtures)로 만든 저장소를 주입한다.
    """

    from pathlib import Path

    from rag.form_resolver import FormResolver
    from rag.law_api import extract_hwp_text
    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode
    from services.reason_code import mapper
    from services.reason_code.mapper import build_required_documents_result

    form_text = extract_hwp_text(
        (Path(__file__).parent / "fixtures" / "law_forms" / "admbyl_000912.hwp").read_bytes()
    )
    monkeypatch.setattr(
        mapper,
        "_load_form_resolver",
        lambda: FormResolver(
            [{"law_name": "외국환거래규정", "form_number": "000912", "branch_number": "", "text": form_text}]
        ),
    )

    reason_code = ReasonCode(
        code="FX-0048",
        name="해외부동산 취득(주택)",
        category="자본거래",
        description="해외부동산 취득",
        required_documents=["CSV 부동산 서류"],
    )
    match = RegulationMatch(
        law_name="외국환거래규정",
        article="제9-39조",
        file_name="regulation.pdf",
        content=(
            "거주자가 외국에 있는 부동산을 취득하고자 하는 경우에는 "
            "별지 제9-12호 서식의 부동산취득신고(수리)서를 작성하여 "
            "지정거래외국환은행의 장에게 신고하여 수리를 받아야 한다."
        ),
        score=0.7,
    )

    result = build_required_documents_result(reason_code, [match])
    names = [item.name for item in result.items]
    assert names[0] == "부동산취득신고(수리)서"
    assert "부동산매매계약서" in names
    assert result.extraction_status == "COMPLETE"


def test_mixed_actor_parent_does_not_add_bank_report():
    """같은 조문에 거래 당사자 항과 은행 보고 항이 있어도 주체 범위를 섞지 않는다."""

    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode
    from services.reason_code.mapper import build_required_documents_result

    reason_code = ReasonCode(
        code="FX-MIXED",
        name="해외투자",
        category="자본거래",
        description="테스트",
        required_documents=["CSV fallback"],
    )
    match = RegulationMatch(
        law_name="외국환거래규정",
        article="제9-5조",
        file_name="regulation.pdf",
        content=(
            "③ 해외직접투자를 하고자 하는 자는 신고서에 다음 각 호의 서류를 첨부하여 제출한다.\n"
            "1. 사업계획서\n"
            "2. 조세체납이 없음을 입증하는 서류\n"
            "④ 외국환은행의 장은 다음 각 호의 보고서를 재정경제부장관에게 제출한다.\n"
            "1. 연간사업실적보고서"
        ),
    )
    result = build_required_documents_result(reason_code, [match])
    names = [item.name for item in result.items]
    assert "사업계획서" in names
    assert "연간사업실적보고서" not in names
    assert result.extraction_status == "COMPLETE"


def test_conditional_document_does_not_lose_condition_metadata():
    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode
    from services.reason_code.mapper import build_required_documents_result

    reason_code = ReasonCode(
        code="FX-CONDITIONAL",
        name="해외투자",
        category="자본거래",
        description="테스트",
        required_documents=[],
    )
    match = RegulationMatch(
        law_name="외국환거래규정",
        article="제9-5조",
        file_name="regulation.pdf",
        content=(
            "③ 거주자는 신고서에 다음 각 호의 서류를 첨부하여 제출한다.\n"
            "1. 사업계획서\n"
            "2. 기타 신고기관의 장이 필요하다고 인정하는 서류"
        ),
    )
    result = build_required_documents_result(reason_code, [match])
    conditional = next(item for item in result.items if "기타" in item.name)
    assert conditional.is_conditional is True
    assert "요구 시" in conditional.name


def test_conditional_documents_are_listed_last():
    """'(요구 시)' 조건부 서류는 원문 순서와 관계없이 체크리스트 맨 끝에 둔다."""
    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode
    from services.reason_code.mapper import build_required_documents_result

    reason_code = ReasonCode(
        code="FX-CONDITIONAL-ORDER",
        name="해외투자",
        category="자본거래",
        description="테스트",
        required_documents=[],
    )
    match = RegulationMatch(
        law_name="외국환거래규정",
        article="제9-5조",
        file_name="regulation.pdf",
        content=(
            "③ 거주자는 신고서에 다음 각 호의 서류를 첨부하여 제출한다.\n"
            "1. 기타 신고기관의 장이 필요하다고 인정하는 서류\n"
            "2. 사업계획서\n"
            "3. 납세증명서"
        ),
    )
    result = build_required_documents_result(reason_code, [match])
    flags = [item.is_conditional for item in result.items]
    assert flags[-1] is True
    assert flags == sorted(flags)
    assert result.items[0].name.startswith("사업계획서")


def test_pdf_line_break_inside_document_name_is_joined():
    """PDF 원문은 '입증하는 서' / '류(이하 …'처럼 단어 중간에서 줄을 바꾼다. 이어 붙여 서류를 찾는다."""

    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode

    reason_code = ReasonCode(
        code="FX-0030",
        name="해외카드대금 정산",
        category="경상거래",
        description="해외카드대금 정산 관련 외환거래 (경상거래)",
        keywords=["해외카드대금", "정산"],
        required_documents=["CSV 테스트 서류"],
        regulation_tags=["TRAVEL", "CURRENT_TRANSACTION"],
    )
    match = RegulationMatch(
        law_name="외국환거래규정",
        article="제4-2조",
        file_name="외국환거래규정.pdf",
        content=(
            "제4-2조(지급등의 절차)\n"
            "① 지급등을 하고자 하는 자는 외국환은행의 장에게 지급등의 사유와 금액을 입증하는 서\n"
            "류(이하 이 장에서　\"지급등의 증빙서류\"라 한다)를 제출하여야 한다.\n"
            "② 지급등을 하고자 하는 자는 당해 지급등을 하기에 앞서 신고등을 먼저 하여야 한다."
        ),
        score=0.64,
    )

    result = build_required_documents_result(reason_code, [match])

    assert [item.name for item in result.items] == ["지급등의 사유와 금액을 입증하는 서류"]



def test_form_reference_prefers_the_form_written_before_the_name():
    """'별지 제7-2호 서식의 금전의 대차계약신고서[증권발행의 경우에는 별지 제7-5호 …]'는 제7-2호다."""

    scope = (
        "차입시 별지 제7-2호 서식의 금전의 대차계약신고서[증권발행의 경우에는 별지 제7-5호 서식의 "
        "증권발행신고서]에 차입자금의 용도 등을 기재하여 제출하여야 한다."
    )
    assert mapper_module._form_reference_for_name(scope, "대차계약신고서") == "별지 제7-2호 서식"
    assert mapper_module._form_reference_for_name(scope, "증권발행신고서") == "별지 제7-5호 서식"


def test_bracketed_alternative_form_is_left_for_ai_judgement():
    """대괄호 안의 대체 서식("[증권발행의 경우에는 … 증권발행신고서]")은 사유코드 이름으로 빼지 않고 후보로 둔다.

    이 거래에 해당하는지는 AI 적용 판단이 원문의 "증권발행의 경우" 문구를 근거로 정한다.
    """

    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode
    from services.reason_code.mapper import build_required_documents_result

    reason_code = ReasonCode(code="FX-0073", name="해외차입금 도입", category="자본거래",
                             description="해외차입금 도입", required_documents=[])
    match = RegulationMatch(
        law_name="외국환거래규정", article="제7-14조", file_name="regulation.pdf", score=0.7,
        content=(
            "② 거주자가 비거주자로부터 외화자금을 차입하고자 하는 경우에는 차입시 별지 제7-2호 서식의 "
            "금전의 대차계약신고서[증권발행의 경우에는 별지 제7-5호 서식의 증권발행신고서]를 "
            "지정거래외국환은행의 장에게 제출하여 신고하여야 한다."
        ),
    )

    names = [item.name for item in build_required_documents_result(reason_code, [match]).items]
    # 대괄호가 바로 붙어도 정식 서식명("금전의 …")을 그대로 뽑는다.
    assert "금전의 대차계약신고서" in names and "대차계약신고서" not in names, names
    assert "증권발행신고서" in names, names


def test_form_attachments_are_linked_to_their_declaration():
    documents = [
        mapper_module._ExtractedDocument(name="부동산취득신고(수리)서", form_reference="별지 제9-12호 서식"),
        mapper_module._ExtractedDocument(name="부동산매매계약서", form_reference="별지 제9-12호 서식"),
    ]
    linked = mapper_module._link_form_attachments(documents, {"부동산매매계약서": "별지 제9-12호 서식"})

    assert linked[0].attachment_of is None
    assert linked[1].attachment_of == "부동산취득신고(수리)서"


def test_seed_upgrades_only_reason_codes_still_equal_to_previous_example(monkeypatch, tmp_path):
    """고친 예시 데이터는 이전 예시와 같은 사유코드에만 반영하고, 관리자가 고친 사유코드는 그대로 둔다."""

    import csv as csv_module

    import database.seed as seed_module
    from database.models import ReasonCode as ReasonCodeORM
    from sqlalchemy import select
    from tests.conftest import make_isolated_get_session

    header = ["code", "name", "category", "description", "keywords", "required_documents", "regulation_tags", "is_active"]
    previous = [
        ["FX-0058", "해외지점 설치비", "자본거래", "설명", "해외지점|해외직접투자", "서류", "FDI|CAPITAL_TRANSACTION", "true"],
        ["FX-0057", "해외지사 운영자금", "자본거래", "설명", "해외지사|해외직접투자", "서류", "FDI|CAPITAL_TRANSACTION", "true"],
    ]
    current = [
        ["FX-0058", "해외지점 설치비", "자본거래", "설명", "해외지점|해외지사", "서류", "BRANCH|CAPITAL_TRANSACTION", "true"],
        ["FX-0057", "해외지사 운영자금", "자본거래", "설명", "해외지사|운영자금", "서류", "BRANCH|CAPITAL_TRANSACTION", "true"],
    ]
    for name, rows in (("reason_codes_previous.csv", previous), ("reason_codes.csv", current)):
        with (tmp_path / name).open("w", newline="", encoding="utf-8") as f:
            writer = csv_module.writer(f)
            writer.writerow(header)
            writer.writerows(rows)

    settings = config_settings.Settings(_env_file=None, data_dir=str(tmp_path))
    monkeypatch.setattr(seed_module, "get_settings", lambda: settings)
    get_session = make_isolated_get_session(tmp_path)
    monkeypatch.setattr(seed_module, "get_session", get_session)
    with get_session() as session:
        session.add(ReasonCodeORM(code="FX-0058", name="해외지점 설치비", category="자본거래", description="설명",
                                  keywords=["해외지점", "해외직접투자"], required_documents=["서류"],
                                  regulation_tags=["FDI", "CAPITAL_TRANSACTION"], is_active=True))
        # 관리자가 키워드를 고친 사유코드
        session.add(ReasonCodeORM(code="FX-0057", name="해외지사 운영자금", category="자본거래", description="설명",
                                  keywords=["관리자가 고친 키워드"], required_documents=["서류"],
                                  regulation_tags=["FDI", "CAPITAL_TRANSACTION"], is_active=True))

    assert seed_module.upgrade_reason_codes() == 1
    assert seed_module.upgrade_reason_codes() == 0  # 다시 실행해도 그대로

    with get_session() as session:
        rows = {row.code: row for row in session.execute(select(ReasonCodeORM)).scalars()}
        assert rows["FX-0058"].regulation_tags == ["BRANCH", "CAPITAL_TRANSACTION"]
        assert rows["FX-0057"].keywords == ["관리자가 고친 키워드"]
        assert rows["FX-0057"].regulation_tags == ["FDI", "CAPITAL_TRANSACTION"]


def test_branch_articles_are_not_mistaken_for_direct_investment():
    """해외지사(제9-18조)는 해외직접투자(제9-5조)와 다른 영역이다. 해외지사 사유코드는 제9-18조를 받는다."""

    from rag.legal_scope import assess_scope, classify_article_scope, infer_query_scope

    branch_query = infer_query_scope(
        regulation_tags=["BRANCH", "CAPITAL_TRANSACTION"], query_text="해외지점 설치비", focus_terms=["해외지점 설치비"]
    )
    article_9_18 = classify_article_scope(
        text="제9-18조(설치신고 등) ① 비금융기관이 해외지사를 설치하고자 하는 경우에는 지정거래외국환은행의 장에게 신고하여야 한다."
    )
    article_9_5 = classify_article_scope(
        text="제9-5조(해외직접투자의 신고 등) ① 거주자가 해외직접투자를 하고자 하는 경우에는 지정거래외국환은행의 장에게 신고하여야 한다."
    )

    assert article_9_18.primary_domain == "BRANCH"
    assert assess_scope(branch_query, article_9_18).accepted
    assert not assess_scope(branch_query, article_9_5).accepted


def test_article_for_both_stayers_and_students_belongs_to_both_domains():
    """제4-5조제2항(해외체재자 및 해외유학생)은 해외출장(여행·체재)과 유학 사유코드 모두에 해당한다."""

    from rag.legal_scope import classify_article_scope

    paragraph = classify_article_scope(
        text="② 해외체재자 및 해외유학생이 해외여행경비를 지급하고자 하는 경우에는 해외체재 또는 해외유학을 "
             "입증할 수 있는 서류를 제출하여야 한다. 다만, 해외유학생은 이후에도 매연도별로 재학증명서 등 "
             "재학사실을 입증할 수 있는 서류를 제출하여야 한다."
    )
    assert {"TRAVEL", "STUDY_ABROAD"} <= paragraph.domains


def test_report_duty_without_form_name_is_listed_from_the_text():
    """서식 이름 없이 '…에게 신고하여야 한다'만 정한 조문은 무엇을 누구에게 신고하는지 원문대로 남긴다."""

    duties = mapper_module._extract_report_duties(
        "제9-18조(설치신고 등) ① 비금융기관이 해외지사를 설치하고자 하는 경우에는 지정거래외국환은행의 장에게 신고\n"
        "하여야 한다. ③ 해외지사를 설치한 자가 자금을 지급하고자 하는 경우에는 지정거래외국환은행을 통하여 지급하여야 한다."
    )
    assert duties == ["해외지사 설치 신고 (지정거래외국환은행의 장에게)"]

    # 은행(외국환업무취급기관) 자신의 신고 의무는 거래 당사자의 서류가 아니다.
    assert mapper_module._extract_report_duties(
        "① 외국환은행이 비거주자로부터 외화자금을 차입하고자 하는 경우에는 재정경제부장관에게 신고하여야 한다."
    ) == []


def test_report_duty_comes_with_generic_payment_evidence():
    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode

    reason_code = ReasonCode(
        code="FX-0058", name="해외지점 설치비", category="자본거래", description="해외지점 설치비 관련 외환거래 (자본거래)",
        keywords=["해외지점", "설치비", "해외지사"], required_documents=["CSV 테스트 서류"],
        regulation_tags=["BRANCH", "CAPITAL_TRANSACTION"],
    )
    matches = [
        RegulationMatch(law_name="외국환거래규정", article="제9-18조", file_name="규정.pdf", score=0.7,
                        content="제9-18조(설치신고 등) ① 비금융기관이 해외지사를 설치하고자 하는 경우에는 지정거래외국환은행의 장에게 신고하여야 한다."),
        RegulationMatch(law_name="외국환거래규정", article="제4-2조", file_name="규정.pdf", score=0.0,
                        content="제4-2조(지급등의 절차) ① 지급등을 하고자 하는 자는 외국환은행의 장에게 지급등의 사유와 금액을 입증하는 서류를 제출하여야 한다."),
    ]

    result = build_required_documents_result(reason_code, matches)

    assert [(item.name, item.item_type) for item in result.items] == [
        ("해외지사 설치 신고 (지정거래외국환은행의 장에게)", "report_duty"),
        ("지급등의 사유와 금액을 입증하는 서류", "document"),
    ]
    assert result.items[0].source_article == "제9-18조"


def test_chapter_title_does_not_decide_the_article_domain():
    """'제9장 직접투자 및 부동산 취득'이라는 장 제목 때문에 해외지사 조문이 부동산으로 분류되지 않는다."""

    from rag.legal_scope import classify_article_scope

    scope = classify_article_scope(
        text="제9-18조(설치신고 등) ① 비금융기관이 해외지사를 설치하고자 하는 경우에는 지정거래외국환은행의 장에게 신고하여야 한다. "
             "③ 해외지사를 설치한 자가 해외지사의 설치ㆍ운영ㆍ확장에 필요한 자금을 지급하고자 하는 경우에는 지정거래외국환은행을 통하여 지급하여야 한다.",
        chapter="제9장 직접투자 및 부동산 취득",
        section="제2절 국내기업 등 해외지사",
    )
    assert scope.primary_domain == "BRANCH"


def test_duty_cue_matches_even_when_pdf_splits_the_words():
    import rag.retriever as retriever_module

    assert retriever_module._duty_cue_hits("지정거래외국환은행의 장에게 신고\n하여야 한다") == 1


def test_specific_documents_are_kept_before_general_payment_evidence():
    """거래별 서류가 있으면 제4-2조 공통 증빙이 이를 대체하지 않고 뒤에 붙는다."""

    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode
    from services.reason_code.mapper import (
        build_required_documents_result,
        merge_required_documents_results,
    )

    reason_code = ReasonCode(
        code="FX-0054",
        name="해외직접투자(법인설립)",
        category="자본거래",
        description="해외직접투자 법인설립",
        required_documents=[],
    )
    specific = build_required_documents_result(
        reason_code,
        [
            RegulationMatch(
                law_name="외국환거래규정",
                article="제9-5조",
                file_name="regulation.pdf",
                content=(
                    "해외직접투자를 하고자 하는 자는 해외직접투자신고서에 "
                    "다음 각 호의 서류를 첨부하여 제출하여야 한다.\n"
                    "1. 사업계획서\n"
                    "2. 조세체납이 없음을 입증하는 서류"
                ),
            )
        ],
    )
    general = build_required_documents_result(
        reason_code,
        [
            RegulationMatch(
                law_name="외국환거래규정",
                article="제4-2조",
                file_name="regulation.pdf",
                content=(
                    "지급등을 하고자 하는 자는 외국환은행의 장에게 지급등의 "
                    "사유와 금액을 입증하는 서류를 제출하여야 한다."
                ),
            )
        ],
    )

    result = merge_required_documents_results(specific, general)

    assert result.extraction_status == "COMPLETE"
    assert all(item.source_article == "제9-5조" for item in result.items[:-1])
    assert result.items[-1].source_article == "제4-2조"
    assert result.items[-1].name == "지급등의 사유와 금액을 입증하는 서류"


def test_general_payment_evidence_is_partial_when_no_specific_documents_exist():
    """거래별 서류가 없으면 포괄조문을 반환하되 완전 목록으로 과장하지 않는다."""

    from schemas.analysis import RegulationMatch, RequiredDocumentsResult
    from schemas.reason_code import ReasonCode
    from services.reason_code.mapper import (
        build_required_documents_result,
        merge_required_documents_results,
    )

    reason_code = ReasonCode(
        code="FX-GENERAL",
        name="기타 송금",
        category="기타",
        description="구체 서류 조문이 없는 지급",
        required_documents=[],
    )
    general = build_required_documents_result(
        reason_code,
        [
            RegulationMatch(
                law_name="외국환거래규정",
                article="제4-2조",
                file_name="regulation.pdf",
                content=(
                    "지급등을 하고자 하는 자는 외국환은행의 장에게 지급등의 "
                    "사유와 금액을 입증하는 서류를 제출하여야 한다."
                ),
            )
        ],
    )

    result = merge_required_documents_results(RequiredDocumentsResult(), general)

    assert result.extraction_status == "PARTIAL"
    assert [item.source_article for item in result.items] == ["제4-2조"]


@pytest.mark.parametrize(
    ("name", "description", "keywords", "tags", "article", "content", "expected"),
    [
        (
            "해외지사 운영자금", "이미 운영 중인 해외지사의 일상 운영자금 지급", ["해외지사", "운영자금"],
            ["BRANCH", "CAPITAL_TRANSACTION"], "제9-18조",
            "비금융기관이 해외지사를 설치하고자 하는 경우에는 지정거래외국환은행의 장에게 신고하여야 한다.",
            "해외지사 설치 신고",
        ),
        (
            "해외부동산 리모델링비용", "보유 중인 해외부동산의 공사비 지급", ["해외부동산", "리모델링"],
            ["REAL_ESTATE", "CAPITAL_TRANSACTION"], "제9-39조",
            "거주자가 해외부동산을 취득하려는 경우 별지 제9-12호 서식의 부동산취득신고(수리)서에 "
            "다음 각 호의 서류를 첨부하여 제출하여야 한다.\n1. 부동산매매계약서\n2. 부동산감정서",
            "부동산매매계약서",
        ),
        (
            "해외직접투자 청산대금 회수", "현지법인 청산 후 대금을 회수", ["해외직접투자", "청산", "회수"],
            ["FDI", "CAPITAL_TRANSACTION"], "제9-9조",
            "해외직접투자자는 다음 각호의 1의 보고서 또는 서류를 신고기관의 장에게 제출하여야 한다.\n"
            "1. 외화증권(채권)취득보고서\n4. 송금(투자)보고서\n5. 연간사업실적보고서\n6. 청산보고서",
            "청산보고서",
        ),
    ],
)
def test_extraction_keeps_candidates_for_ai_judgement(name, description, keywords, tags, article, content, expected):
    """거래 단계·대상이 다를 수 있는 서류도 추출 단계에서 규칙으로 빼지 않는다.

    사유코드 이름의 단어로 서류를 빼면 같은 거래라도 이름에 따라 결과가 달라진다
    (예: '해외출장 체재비'와 '해외출장 항공/숙박비'). 이 거래에 해당하는지는 AI 적용 판단이
    조문 원문 근거로 정하고(services/reason_code/applicability.py), 남은 것은 은행원이 해당 없음으로
    처리한다. '다음 각 호의 1의 보고서 또는 서류' 목록도 서류 후보로 읽는다.
    """

    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode

    reason_code = ReasonCode(
        code="FX-TEST", name=name, category="자본거래", description=description,
        keywords=keywords, regulation_tags=tags,
    )
    result = build_required_documents_result(
        reason_code,
        [RegulationMatch(law_name="외국환거래규정", article=article, file_name="규정.pdf", content=content)],
    )

    names = [item.name for item in result.items]
    assert any(expected in item for item in names), names



def test_pdf_page_footer_is_removed_from_document_names():
    """쪽이 넘어가는 서류 목록에 끼어든 PDF 꼬리말이 서류 이름에 붙지 않는다."""

    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode

    reason_code = ReasonCode(
        code="FX-TEST", name="해외직접투자 청산대금 회수", category="자본거래", description="청산대금 회수",
        keywords=["해외직접투자", "청산"], regulation_tags=["FDI", "CAPITAL_TRANSACTION"],
    )
    result = build_required_documents_result(
        reason_code,
        [
            RegulationMatch(
                law_name="외국환거래규정", article="제9-9조", file_name="규정.pdf",
                content=(
                    "해외직접투자자는 다음 각호의 1의 보고서 또는 서류를 신고기관의 장에게 제출하여야 한다.\n"
                    "4. 송금(투자)보고서 : 송금 또는 투자 즉시 법제처 95 국가법령정보센터\n외국환거래규정\n"
                    "6. 청산보고서"
                ),
            )
        ],
    )

    names = [item.name for item in result.items]
    assert names and not any("법제처" in name or "국가법령정보센터" in name for name in names), names


def test_form_references_keep_the_order_of_the_article_text():
    """서식 번호는 원문에 나온 순서대로 본다. 집합으로 모으면 서버를 다시 띄울 때마다 첨부서류 순서가 바뀐다."""

    from services.reason_code.mapper import _ordered_form_references

    scope = (
        "별지 제7-2호 서식의 금전의 대차계약신고서[증권발행의 경우에는 별지 제7-5호 서식의 증권발행신고서]를 "
        "제출하여야 한다. 별지 제7-2호 서식을 다시 참조한다."
    )
    assert _ordered_form_references(scope) == ["별지 제7-2호 서식", "별지 제7-5호 서식"]
    assert _ordered_form_references(scope, ["증권발행신고서", "금전의 대차계약신고서"]) == [
        "별지 제7-5호 서식", "별지 제7-2호 서식",
    ]
