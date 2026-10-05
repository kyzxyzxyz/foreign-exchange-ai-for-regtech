"""사유코드의 적용 고객과 고객유형이 어긋나는지 확인한다(41.133).

예: 법인 고객의 신청서에 "개인간 소액 송금"처럼 개인 고객용 사유코드를 고른 경우. 법인도 해외의 개인에게 송금할 수
있지만 그때는 용역대가·급여 같은 다른 사유가 맞으므로, 막지 않고 은행원이 사유코드를 다시 확인하게 한다.
적용 고객은 사유코드 마스터의 값(``customer_scope``, 관리자 화면에서 수정)이며 AI를 쓰지 않는다.
"""

from __future__ import annotations

from sqlalchemy import select

from database.connection import get_session
from database.models import ReasonCode as ReasonCodeORM

CUSTOMER_SCOPES = ("ALL", "INDIVIDUAL", "CORPORATE")
_LABELS = {"INDIVIDUAL": "개인", "CORPORATE": "법인"}


def customer_scope_warning(*, code: str, name: str, scope: str | None, customer_type: str | None) -> str | None:
    """적용 고객이 정해진 사유코드인데 고객유형이 다르면 확인 문구를, 아니면 None을 돌려준다."""

    customer = str(getattr(customer_type, "value", customer_type) or "").upper()
    if scope not in _LABELS or customer not in _LABELS or customer == scope:
        return None
    return (
        f"고객유형은 {_LABELS[customer]}인데, 선택한 사유코드({code} {name})는 {_LABELS[scope]} 고객용입니다. "
        "송금 목적에 맞는 사유코드인지 확인하세요."
    )


def stored_customer_scope(code: str) -> str:
    """사유코드 마스터에 저장된 적용 고객(없거나 비어 있으면 공통)."""

    with get_session() as session:
        value = session.execute(select(ReasonCodeORM.customer_scope).where(ReasonCodeORM.code == code)).scalar_one_or_none()
    return value if value in CUSTOMER_SCOPES else "ALL"
