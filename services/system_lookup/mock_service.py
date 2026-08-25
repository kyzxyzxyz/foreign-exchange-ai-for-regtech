"""Mock System Lookup Service.

실제 금융결제원 / 은행 Core DB / 신용정보원 연동 없이, 고객 식별정보를
해시하여 결정론적인(같은 고객이면 항상 같은 값) Mock 데이터를 생성한다.
프로토타입 시연용으로 다양한 케이스(지정 은행 여부, 체납 여부 등)를
확인할 수 있도록 값에 변화를 준다.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal

from schemas.system_lookup import SystemLookupData
from services.system_lookup.base import SystemLookupService
from utils.logging import get_logger

logger = get_logger(__name__)

_ACCUMULATED_BUCKETS = [Decimal("0"), Decimal("8000"), Decimal("22000"), Decimal("35000"), Decimal("55000")]
_DESIGNATED_PURPOSE_POOL = ["411", "412", "421", None]


def _seed(identification_no: str | None, account_number: str | None) -> int:
    key = f"{identification_no or ''}|{account_number or ''}" or "unknown"
    digest = hashlib.md5(key.encode("utf-8")).hexdigest()
    return int(digest, 16)


class MockSystemLookupService(SystemLookupService):
    def get_customer_data(
        self, identification_no: str | None, account_number: str | None
    ) -> SystemLookupData:
        seed = _seed(identification_no, account_number)

        annual_accumulated_usd = _ACCUMULATED_BUCKETS[seed % len(_ACCUMULATED_BUCKETS)]
        is_bank_designated = (seed // 10) % 2 == 0
        designated_purpose = (
            _DESIGNATED_PURPOSE_POOL[(seed // 100) % len(_DESIGNATED_PURPOSE_POOL)]
            if is_bank_designated
            else None
        )
        is_delinquent_borrower = (seed // 1000) % 7 == 0

        logger.info(
            "Mock System Lookup: id=%s -> designated=%s, accumulated=%s, delinquent=%s",
            identification_no,
            is_bank_designated,
            annual_accumulated_usd,
            is_delinquent_borrower,
        )

        return SystemLookupData(
            annual_accumulated_usd=annual_accumulated_usd,
            is_bank_designated=is_bank_designated,
            designated_purpose=designated_purpose,
            is_delinquent_borrower=is_delinquent_borrower,
        )
