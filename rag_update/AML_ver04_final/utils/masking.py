"""화면에 보여 줄 식별번호·계좌번호 가림.

배포 화면 ② OCR 결과 확인(``netlify/js/app.js``의 ``maskSecret``)과 같은 규칙을 쓴다.

- 주민등록번호 형식은 생년월일과 성별 자리만 남긴다: ``980317-1234567`` → ``980317-1******``
- 그 밖의 식별번호(사업자번호·여권번호 등)는 앞 4자리만 남긴다.
- 계좌번호는 첫 묶음과 끝 2자리만 남긴다: ``123-456-7890`` → ``123-***-**90``
  (``-``가 없으면 앞 3자리와 끝 2자리)
"""

from __future__ import annotations

import re

_RRN = re.compile(r"^(\d{6})-?(\d)[\d*]{6}$")
_ALNUM = re.compile(r"[0-9A-Za-z]")


def _star_out(text: str) -> str:
    return _ALNUM.sub("*", text)


def mask_identification_no(value: str | None) -> str:
    if not value or not value.strip():
        return "-"
    v = value.strip()
    match = _RRN.match(v)
    if match:
        return f"{match.group(1)}-{match.group(2)}******"
    return v[:4] + _star_out(v[4:])


def mask_account_number(value: str | None) -> str:
    if not value or not value.strip():
        return "-"
    v = value.strip()
    parts = v.split("-")
    if len(parts) > 1:
        last = parts[-1]
        middle = [_star_out(p) for p in parts[1:-1]]
        return "-".join([parts[0], *middle, _star_out(last[:-2]) + last[-2:]])
    return v[:3] + _star_out(v[3:-2]) + v[-2:]
