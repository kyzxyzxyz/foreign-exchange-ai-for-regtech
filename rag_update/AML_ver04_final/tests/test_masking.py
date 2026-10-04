"""화면 표시용 식별번호·계좌번호 가림(utils/masking.py) - 배포 화면 ②와 같은 규칙."""

from __future__ import annotations

import pytest

from utils.masking import mask_account_number, mask_identification_no


@pytest.mark.parametrize(
    ("value", "masked"),
    [
        ("980317-1234567", "980317-1******"),
        ("9803171234567", "980317-1******"),
        ("850101-1******", "850101-1******"),  # 이미 가려진 OCR 값
        ("M12345678", "M123*****"),
        ("123-45-67890", "123-**-*****"),
        (None, "-"),
        ("", "-"),
    ],
)
def test_mask_identification_no(value, masked):
    assert mask_identification_no(value) == masked


@pytest.mark.parametrize(
    ("value", "masked"),
    [
        ("123-456-7890", "123-***-**90"),
        ("110-123-456789", "110-***-****89"),
        ("1234567890", "123*****90"),
        (None, "-"),
    ],
)
def test_mask_account_number(value, masked):
    assert mask_account_number(value) == masked
