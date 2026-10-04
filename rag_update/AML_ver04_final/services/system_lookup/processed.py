"""당행에서 처리 완료한 송금을 연간 누계에 반영한다.

Mock 조회(``mock_service``)의 연간 누계는 고객 마스터(또는 식별정보 해시)의 고정값이라,
무증빙 송금을 처리해도 다음 신청서에서 그대로다. 실제로는 해외송금 통합관리시스템이
전 기관 송금을 합산하므로, 당행에서 올해 처리를 완료한 같은 고객의 무증빙 송금
(``TransactionRequest.cumulative_usd``)을 그 값에 더해 돌려준다. 고객 마스터 원본은
고치지 않아서 DB를 새로 만들면 처음 값으로 돌아간다.

같은 고객은 식별번호로 찾고, 식별번호가 없으면 출금 계좌번호로 찾는다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select

from database.connection import get_session
from database.models import CustomerProfile, TransactionRequest, TransactionStatus
from utils.kst import KST


@dataclass(frozen=True)
class ProcessedRemittances:
    """당행에서 올해 처리 완료한 같은 고객의 송금 요약."""

    cumulative_usd: Decimal = Decimal("0")
    """무증빙으로 처리해 연간 누계에 더한 금액 합계(USD)."""

    small_amount_exception_count: int = 0
    """건당 미화 5천불 이하 예외로 처리한 횟수."""


def _key(value: str | None) -> str:
    return (value or "").strip()


def _in_this_year(value: datetime | None, year: int) -> bool:
    if value is None:
        return False
    if value.tzinfo is None:  # SQLite는 시간대 없는 UTC 값을 돌려준다.
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(KST).year == year


def _completed_rows(session) -> list[tuple[str, str, Decimal | None, bool | None, datetime | None]]:
    """올해 누계에 영향을 주는 완료 거래(무증빙 금액이나 예외 표시가 있는 것)."""

    stmt = (
        select(
            CustomerProfile.identification_no,
            CustomerProfile.account_number,
            TransactionRequest.cumulative_usd,
            TransactionRequest.small_amount_exception,
            TransactionRequest.updated_at,
        )
        .join(CustomerProfile, TransactionRequest.customer_id == CustomerProfile.id)
        .where(TransactionRequest.status == TransactionStatus.COMPLETED)
        .where(
            (TransactionRequest.cumulative_usd.is_not(None))
            | (TransactionRequest.small_amount_exception.is_(True))
        )
    )
    year = datetime.now(KST).year
    return [
        (_key(i), _key(a), usd, exc, at)
        for i, a, usd, exc, at in session.execute(stmt).all()
        if _in_this_year(at, year)
    ]


def _summarize(rows) -> ProcessedRemittances:
    total = sum((usd or Decimal("0") for _, _, usd, _, _ in rows), Decimal("0"))
    return ProcessedRemittances(total, sum(1 for *_, exc, _ in rows if exc))


def processed_remittances(identification_no: str | None, account_number: str | None) -> ProcessedRemittances:
    """같은 고객이 당행에서 올해 처리 완료한 송금 요약. 고객을 특정할 수 없으면 0."""

    ident, account = _key(identification_no), _key(account_number)
    if not ident and not account:
        return ProcessedRemittances()
    with get_session() as session:
        rows = _completed_rows(session)
    if ident:
        mine = [r for r in rows if r[0] == ident]
    else:
        mine = [r for r in rows if not r[0] and r[1] == account]
    return _summarize(mine)


def processed_by_identification() -> dict[str, ProcessedRemittances]:
    """식별번호별 올해 처리 완료 송금 요약(⑧ 고객 데이터 목록에 누계를 반영할 때 쓴다)."""

    with get_session() as session:
        rows = _completed_rows(session)
    grouped: dict[str, list] = {}
    for row in rows:
        if row[0]:
            grouped.setdefault(row[0], []).append(row)
    return {ident: _summarize(items) for ident, items in grouped.items()}
