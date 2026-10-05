"""고객 기본정보 스키마 (섹션 4.1)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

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
