"""화면에 보여줄 일시를 한국 시간(KST)으로 맞춘다.

DB에는 UTC로 저장한다(``database.models._utcnow``). PostgreSQL은 시간대가 붙은 값을,
SQLite는 시간대 없는 UTC 값을 돌려주므로 둘 다 UTC로 보고 한국 시간으로 바꾼다.
서버 시간대(Render는 UTC)에 따라 표시가 달라지지 않게 ``astimezone()``을 인자 없이
쓰지 않는다.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")


def format_kst(value: datetime | None, fmt: str = "%Y-%m-%d %H:%M") -> str:
    """UTC 일시를 한국 시간 문자열로 바꾼다. 값이 없으면 "-"."""

    if value is None:
        return "-"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(KST).strftime(fmt)
