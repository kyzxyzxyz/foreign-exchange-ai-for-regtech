"""수취 국가 확인(⑤ SWIFT 조회).

SWIFT 마스터의 제재 표시는 은행 단위다. 나라 전체가 제재 대상이면 수취은행이 목록에 없어도
걸러야 하고, 수취 국가와 수취은행 국가가 다르면 확인이 필요한 신호라 경고를 만든다.
자동으로 거절하지 않고 은행원 확인 체크를 받는다.

국가 단위 제재 목록(``data/sanctioned_countries.csv``)은 시연용 기준이다. 실제 업무는 은행
컴플라이언스 부서가 관리하는 최신 목록을 따른다.
"""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

from utils.countries import country_name

_CSV = Path(__file__).resolve().parents[2] / "data" / "sanctioned_countries.csv"


@lru_cache(maxsize=1)
def sanctioned_countries() -> dict[str, str]:
    """국가 코드 → 제재 사유."""

    with _CSV.open(encoding="utf-8", newline="") as f:
        return {row["code"]: row["reason"] for row in csv.DictReader(f)}


def _label(code: str) -> str:
    return f"{country_name(code) or code}({code})"


def country_warnings(recipient_country: str | None, bank_country: str | None) -> list[str]:
    recipient = (recipient_country or "").strip().upper()
    bank = (bank_country or "").strip().upper()
    sanctioned = sanctioned_countries()
    warnings: list[str] = []
    if recipient in sanctioned:
        warnings.append(f"수취 국가가 국가 단위 제재 대상입니다 — {_label(recipient)}: {sanctioned[recipient]}")
    if bank in sanctioned and bank != recipient:
        warnings.append(f"수취은행 국가가 국가 단위 제재 대상입니다 — {_label(bank)}: {sanctioned[bank]}")
    if recipient and bank and recipient != bank:
        warnings.append(
            f"수취 국가와 수취은행 국가가 다릅니다 — 수취 국가 {_label(recipient)}, 수취은행 국가 {_label(bank)}. "
            "수취인 정보와 수취은행을 확인하세요."
        )
    return warnings
