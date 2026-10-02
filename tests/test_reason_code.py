"""사유코드 Vector Search 테스트 (섹션 37 - 사유코드).

임의의 숫자 가중치 점수식을 쓰지 않는다는 원칙(섹션 12)에 따라, 여기서는
Embedding 유사도 기반 Top-K 검색이 그럴듯한 후보를 반환하는지만 검증한다.
"""

from __future__ import annotations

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


def test_enrollment_certificate_only_for_study_abroad():
    """제4-5조제2항 단서의 재학증명서는 해외유학생에게만 해당한다. 해외출장 체재비에는 넣지 않는다."""

    from schemas.analysis import RegulationMatch
    from schemas.reason_code import ReasonCode

    match = RegulationMatch(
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

    def documents(code: str, name: str) -> list[str]:
        reason_code = ReasonCode(
            code=code, name=name, category="경상거래", description=f"{name} 관련 외환거래 (경상거래)",
            keywords=[name, "체재비", "유학"], required_documents=["CSV 테스트 서류"],
            regulation_tags=["STUDY_ABROAD", "CURRENT_TRANSACTION"],
        )
        return [item.name for item in build_required_documents_result(reason_code, [match]).items]

    trip = documents("FX-0024", "해외출장 체재비")
    assert "해외체재 또는 해외유학을 입증할 수 있는 서류" in trip
    assert not any("재학" in name for name in trip)

    study = documents("FX-0021", "해외유학비(등록금)")
    assert "재학증명서 등 재학사실을 입증할 수 있는 서류" in study
