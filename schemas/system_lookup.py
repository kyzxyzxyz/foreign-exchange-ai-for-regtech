"""은행 내부/외부 시스템 조회 데이터 스키마 (섹션 5).

고객이 신청서에 작성하는 값이 아니라 Mock System Lookup Service 가
채워주는 값이다.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field


class SystemLookupData(BaseModel):
    annual_accumulated_usd: Decimal = Field(
        default=Decimal("0"),
        description="금융결제원 연동을 가정한 당해연도 전 금융기관 누적 증빙미제출 송금액",
    )
    is_bank_designated: bool = Field(
        default=False, description="거래외국환은행 지정 등록 여부 (은행 Core DB)"
    )
    designated_purpose: str | None = Field(
        default=None, description="기존 지정 거래 목적 사유코드 (없으면 None)"
    )
    is_delinquent_borrower: bool = Field(
        default=False,
        description="신용정보원 연동을 가정한 신용불량/채무 체납 여부 (자본거래 제외)",
    )
