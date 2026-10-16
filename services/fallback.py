"""1순위 API → 2순위 로컬 Ollama → 3순위 Mock 순서로 시도하는 공용 도구.

LLM·OCR·임베딩·RAG가 같은 규칙을 쓴다.

- 모드가 ``auto``면 세 순위를 차례로 쓰고, ``api``/``local``/``mock``이면 그 순위만 쓴다.
- 키가 없거나 로컬 Ollama·모델이 없어 쓸 수 없는 순위는 건너뛴다(``available``).
- 호출이 실패하면 그 요청만 다음 순위로 다시 시도한다.
- 1순위가 아닌 결과에는 어느 순위로 대체됐는지 알 수 있게 ``Attempt``를 함께 돌려준다.
- 기능마다 가장 최근 호출 결과를 기억해, 화면의 실행 환경 표시가 키가 있는지만이 아니라 실제로 호출이
  실패해 대체됐는지도 보여 주게 한다(``recent``). 키가 만료되면 설정에는 키가 남아 있어도 호출은 실패한다.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Generic, TypeVar

from utils.logging import get_logger

logger = get_logger(__name__)

T = TypeVar("T")
R = TypeVar("R")


@dataclass(frozen=True)
class Tier(Generic[T]):
    key: str
    """``api`` / ``local`` / ``mock``"""
    label: str
    """화면에 보여 줄 이름(예: ``gpt-oss:120b-cloud (Ollama Cloud)``)"""
    available: Callable[[], bool]
    build: Callable[[], T]


@dataclass(frozen=True)
class Attempt:
    tier: Tier
    skipped: tuple[str, ...]
    """앞 순위를 건너뛰거나 실패한 이유(화면 안내·로그용)"""

    @property
    def fell_back(self) -> bool:
        return bool(self.skipped)


@dataclass(frozen=True)
class Recent:
    """기능별 가장 최근 호출 결과(화면의 실행 환경 표시용)."""

    tier: Tier | None
    """실제로 결과를 낸 순위. 모든 순위가 실패했으면 None"""
    failed: tuple[str, ...]
    """호출했지만 오류가 난 순위 이름(키가 없어 건너뛴 순위는 넣지 않음)"""
    at: float = field(default_factory=time.time)


_recent: dict[str, Recent] = {}


def recent(whats: tuple[str, ...]) -> Recent | None:
    """``whats`` 기능 중 가장 최근 호출 결과. 서버가 켜진 뒤 호출이 없었으면 None."""

    records = [_recent[w] for w in whats if w in _recent]
    return max(records, key=lambda r: r.at) if records else None


class AllTiersFailed(Exception):
    """쓸 수 있는 순위가 없거나 모두 실패했다."""

    def __init__(self, reasons: list[str]):
        self.reasons = reasons
        super().__init__(" / ".join(reasons) or "사용할 수 있는 처리 방식이 없습니다.")


def select_tiers(mode: str, tiers: list[Tier[T]]) -> list[Tier[T]]:
    if mode == "auto":
        return tiers
    return [t for t in tiers if t.key == mode]


def first_available(mode: str, tiers: list[Tier[T]]) -> Tier[T] | None:
    """지금 쓸 수 있는 첫 순위(화면의 실행 환경 표시용)."""

    for tier in select_tiers(mode, tiers):
        if tier.available():
            return tier
    return None


def run(mode: str, tiers: list[Tier[T]], call: Callable[[T], R], *, what: str) -> tuple[R, Attempt]:
    """쓸 수 있는 순위부터 ``call``을 실행하고, 실패하면 다음 순위로 넘어간다."""

    reasons: list[str] = []
    failed: list[str] = []
    for tier in select_tiers(mode, tiers):
        if not tier.available():
            reasons.append(f"{tier.label}: 사용할 수 없음")
            continue
        try:
            result = call(tier.build())
        except Exception as exc:  # noqa: BLE001 - 어떤 실패든 다음 순위로 넘긴다
            logger.warning("%s %s 실패 - 다음 순위로 넘어갑니다: %s", what, tier.label, exc)
            reasons.append(f"{tier.label}: {exc}")
            failed.append(tier.label)
            continue
        if reasons:
            logger.info("%s: 대체해서 처리했습니다 - 사용: %s (%s)", what, tier.label, " / ".join(reasons))
        _recent[what] = Recent(tier, tuple(failed))
        return result, Attempt(tier, tuple(reasons))
    _recent[what] = Recent(None, tuple(failed))
    raise AllTiersFailed(reasons)


def fallback_notice(attempt: Attempt, what: str) -> str | None:
    """대체됐을 때 화면에 붙일 안내 문구. 1순위로 처리했으면 None."""

    if attempt.tier.key == "mock":
        return f"⚠️ Mock 결과입니다. API와 로컬 Ollama를 쓸 수 없어 {what} 결과를 예시 규칙으로 만들었으니 참고만 하세요."
    if attempt.fell_back:
        return f"API를 쓸 수 없어 대체한 {what} 결과입니다(사용: {attempt.tier.label})."
    return None
