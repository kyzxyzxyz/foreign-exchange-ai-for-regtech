"""고객 기본정보 스키마 (섹션 4.1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from database.models import CustomerType, ResidenceStatus


class CustomerProfile(BaseModel):
    """고객 자체의 기본정보. OCR 및 은행원 수정을 거쳐 확정된다."""

    model_config = ConfigDict(use_enum_values=False)

    # OCR이 인식하지 못했을 때 "INDIVIDUAL"/"RESIDENT"로 조용히 기본값이
    # 채워지면, 실제로는 아무것도 인식 못 한 걸 마치 OCR이 그렇게 판단한
    # 것처럼 취급하게 된다(② 화면 필수 선택 검증과 ⑦ 처리 로그의 OCR 수정
    # 내역이 오염됨). 그래서 기본값을 두지 않고 None(=미인식)을 그대로
    # 남긴다 - 최종 확정 전에는 반드시 은행원이 직접 선택해야 한다.
    customer_type: CustomerType | None = None
    residence_status: ResidenceStatus | None = None
    name_ko: str | None = None
    name_eng: str | None = None
    identification_no: str | None = None
    account_number: str | None = None


class RegisteredCustomer(BaseModel):
    """당행에 이미 등록되어 있는 고객 마스터 정보.

    신청서 OCR로 매번 새로 생기는 ``CustomerProfile``과는 완전히 별개다 -
    이건 은행이 사전에 보유한 고정된 기존 고객 데이터(Mock)로, ②단계에서
    거래정보를 확정할 때 신청서의 식별번호와 대조해 신용도/송금한도를
    참고하는 데 쓰인다(``services/system_lookup``). 신청서를 낸 사람이
    항상 이 목록에 있는 건 아니다 - 당행 미등록/신규 고객일 수도 있고,
    그 경우 신용도 조회 자체가 안 되는 게 현실적이다.
    """

    model_config = ConfigDict(use_enum_values=False)

    identification_no: str
    name_ko: str
    name_eng: str | None = None
    account_number: str = Field(description="당행(하나은행) 계좌번호 - 보내는분(송금인) 계좌")
    customer_type: CustomerType = Field(default=CustomerType.INDIVIDUAL)
    residence_status: ResidenceStatus = Field(default=ResidenceStatus.RESIDENT)
    credit_rating: int = Field(description="신용등급 1(최우량)~10(최저)")
    annual_remittance_limit_usd: Decimal = Field(description="연간 송금 한도(USD)")
    annual_accumulated_usd: Decimal = Field(
        default=Decimal("0"), description="당해연도 누적 송금액(USD) - 한도 대비 사용량"
    )
    designated_bank_status: str = Field(
        default="NONE", description="거래외국환은행 지정 상태 - 'SELF'/'OTHER'/'NONE'"
    )
    designated_purpose: str | None = Field(default=None, description="기존 지정 거래목적 사유코드")
    is_delinquent_borrower: bool = Field(default=False, description="신용불량/채무 체납 여부")
    registered_since: date = Field(description="당행 고객 등록일")
