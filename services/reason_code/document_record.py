"""필요서류 확인 기록(``TransactionRequest.required_documents_checked``).

서류 이름마다 다음 중 하나를 저장한다. 예전 기록(``true``/``false``만 있음)도 그대로 읽힌다.

- ``true``: 은행원이 실제로 받아 확인한 서류
- ``false``: 아직 확인하지 않은 서류
- ``{"not_applicable": "사유"}``: 은행원이 이 거래에 해당하지 않는다고 판단한 서류와 사유

AI는 서류를 빼지 않고 제안만 하므로(41.127), 은행원이 받지 않은 서류를 받았다고 체크하지 않고 사유를 남긴 채
진행할 수 있게 하기 위한 형식이다.
"""

from __future__ import annotations

from fastapi import HTTPException

MAX_REASON_LENGTH = 200
GENERIC_EVIDENCE = "지급등의 사유와 금액을 입증하는 서류"
# 은행원이 고르는 해당 없음 사유. 마지막 항목을 고르면 직접 입력한다(배포 화면과 같은 목록).
NOT_APPLICABLE_REASONS = ("이 거래와 무관한 서류", "이전 거래에서 이미 제출", "기타(직접 입력)")
# AI 제안(해당 없음·조건부)이 붙은 서류는 이 사유를 맨 앞에 두고 미리 골라 둔다. 처리 로그에 AI 제안의 이유가 남는다.
AI_SUGGESTION_REASON = "AI 제안 확인"


def ai_suggestion_reason(ai_reason: str | None) -> str:
    """은행원이 AI 제안을 확인해 해당 없음으로 처리할 때 남기는 사유(200자 이내)."""

    reason = f"{AI_SUGGESTION_REASON}: {ai_reason.strip()}" if ai_reason and ai_reason.strip() else AI_SUGGESTION_REASON
    return reason[:MAX_REASON_LENGTH]


def is_generic_evidence(name: str) -> bool:
    """제4-2조 지급 증빙서류는 모든 지급에 필요하므로 해당 없음으로 처리할 수 없다."""

    return name.replace(" ", "") == GENERIC_EVIDENCE.replace(" ", "")


def cascaded_reason(parent: str, reason: str) -> str:
    """신고서가 해당 없으면 그 서식의 첨부서류에 붙이는 사유."""

    return f"{parent} 해당 없음에 따름 ({reason})"


def documents_record(checked: dict[str, bool], not_applicable: dict[str, str]) -> dict[str, object]:
    record: dict[str, object] = {name: bool(value) for name, value in checked.items()}
    for name, reason in not_applicable.items():
        reason = (reason or "").strip()
        if not reason:
            raise HTTPException(422, f"'{name}'을(를) 해당 없음으로 처리하려면 사유를 입력하세요.")
        if len(reason) > MAX_REASON_LENGTH:
            raise HTTPException(422, f"해당 없음 사유는 {MAX_REASON_LENGTH}자 이내로 입력하세요.")
        if record.get(name) is True:
            raise HTTPException(422, f"'{name}'은(는) 받은 서류와 해당 없음을 함께 선택할 수 없습니다.")
        record[name] = {"not_applicable": reason}
    return record


def is_not_applicable(value: object) -> bool:
    return isinstance(value, dict) and bool(value.get("not_applicable"))


def documents_summary(record: dict[str, object] | None) -> str:
    """처리 로그 표시용: "받은 수/전체 수", 해당 없음이 있으면 " · 해당 없음 N"을 붙인다."""

    record = record or {}
    received = sum(1 for value in record.values() if value is True)
    excluded = sum(1 for value in record.values() if is_not_applicable(value))
    summary = f"{received}/{len(record)}"
    return f"{summary} · 해당 없음 {excluded}" if excluded else summary
