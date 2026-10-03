"""수취 국가 목록(ISO 3166-1 2자리 코드, ``data/countries.csv``).

화면에는 자주 쓰는 주요 국가(``major``)를 먼저, 나머지를 가나다순으로 보여 준다.
"""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

_CSV = Path(__file__).resolve().parent.parent / "data" / "countries.csv"


@lru_cache(maxsize=1)
def _rows() -> tuple[tuple[str, str, bool], ...]:
    with _CSV.open(encoding="utf-8", newline="") as f:
        return tuple((r["code"], r["name_ko"], r["major"] == "1") for r in csv.DictReader(f))


def countries() -> list[dict[str, object]]:
    """화면 표시 순서(주요 국가 → 가나다순) 그대로 돌려준다."""

    return [{"code": code, "name": name, "major": major} for code, name, major in _rows()]


def country_name(code: str | None) -> str | None:
    code = (code or "").strip().upper()
    return next((name for c, name, _ in _rows() if c == code), None)


def is_known_country(code: str | None) -> bool:
    return country_name(code) is not None


def country_label(code: str | None) -> str:
    """"미국 (US)"처럼 이름과 코드를 함께 보여 준다(모르는 코드는 코드만)."""

    code = (code or "").strip().upper()
    name = country_name(code)
    return f"{name} ({code})" if name else code or "-"
