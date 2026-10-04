"""법령 원문 표시 형식 회귀 테스트."""

from frontend.regulation import _format_law_text_for_display


def test_display_preserves_original_list_numbers_and_deleted_markers():
    source = "③ 제출서류\n1. 사업계획서\n2. <삭 제>\n3. <삭제>\n④ <삭 제>\n⑤ 사후신고"

    rendered = _format_law_text_for_display(source)

    assert "1\\. 사업계획서" in rendered
    assert "2\\. 삭제" in rendered
    assert "3\\. 삭제" in rendered
    assert "④ 삭제" in rendered
    assert "⑤ 사후신고" in rendered
    assert "<삭 제>" not in rendered
    assert "<삭제>" not in rendered


def test_not_applicable_lock_reason_explains_missing_button():
    """'해당 없음' 버튼이 없는 서류에는 그 이유를 적는다(배포 화면 naLockReason과 같은 문구)."""

    from frontend.regulation import _can_mark_not_applicable, _not_applicable_lock_reason
    from schemas.analysis import RequiredDocumentItem

    generic = RequiredDocumentItem(name="지급등의 사유와 금액을 입증하는 서류")
    procedure = RequiredDocumentItem(name="취득경위 입증서류")
    conditional = RequiredDocumentItem(name="기타 신고기관의 장이 필요하다고 인정하는 서류 (요구 시)", is_conditional=True)
    specific = RequiredDocumentItem(name="해외지사 설치 신고 (지정거래외국환은행의 장에게)")
    procedure_documents = ["취득경위 입증서류"]

    assert "무증빙" in _not_applicable_lock_reason(generic, True, procedure_documents)
    assert "개별로 뺄 수 없음" in _not_applicable_lock_reason(procedure, True, procedure_documents)
    assert "체크하지 않아도 진행" in _not_applicable_lock_reason(conditional, True, procedure_documents)
    # 버튼이 있는 서류와, 무증빙이라 참고용인 목록에는 적지 않는다.
    assert _can_mark_not_applicable(specific, True, procedure_documents)
    assert _not_applicable_lock_reason(specific, True, procedure_documents) is None
    assert _not_applicable_lock_reason(generic, False, procedure_documents) is None


def test_ai_suggestion_text_marks_unverified_basis():
    """AI 제안 문구(배포 화면과 같음). 근거 구절을 확인하지 못한 제안은 "근거 미확인"으로 구분한다."""

    from frontend.regulation import ai_suggestion_text
    from schemas.analysis import RequiredDocumentItem

    verified = RequiredDocumentItem(name="재학증명서", ai_suggestion="not_applicable", ai_reason="유학생만", ai_verified=True)
    unverified = RequiredDocumentItem(name="재학증명서", ai_suggestion="conditional", ai_reason="조건")

    assert ai_suggestion_text(verified) == "AI 제안: 이 거래에 해당 없음 — 유학생만"
    assert ai_suggestion_text(unverified) == "AI 제안(근거 미확인): 조건부 — 조건"

