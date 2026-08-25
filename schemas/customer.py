"""고객 기본정보 스키마 (섹션 4.1)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from database.models import CustomerType, ResidenceStatus


class CustomerProfile(BaseModel):
    """고객 자체의 기본정보. OCR 및 은행원 수정을 거쳐 확정된다."""

    model_config = ConfigDict(use_enum_values=False)

    customer_type: CustomerType = Field(default=CustomerType.INDIVIDUAL)
    residence_status: ResidenceStatus = Field(default=ResidenceStatus.RESIDENT)
    name_ko: str | None = None
    name_eng: str | None = None
    identification_no: str | None = None
    account_number: str | None = None
