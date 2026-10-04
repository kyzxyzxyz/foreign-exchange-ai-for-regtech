"""거래외국환은행 지정 대상 판단: 외국환거래규정 제10-11조제1항의 어느 호에 해당하는지 LLM이 고른다.

지급절차 판정(services/payment_procedure.py)은 거래외국환은행을 지정해야 하는 거래인데 당행이 지정은행이
아니면 처리할 수 없다고 판정한다(제10-9조제1항). 예전에는 사유코드 구분이 "자본거래"인지로 이를 대신했지만,
제10-11조제1항은 해외유학·해외체재 경비(제4호, 제4-5조) 같은 경상거래도 열거하고, 자본거래라도 열거되지 않은
거래가 있어 양쪽으로 틀렸다.

- 제10-11조 원문(색인에 저장한 조문 전문)에서 제1항의 각 호를 뽑는다. 호마다 근거 조문·항이 적혀 있다.
- LLM이 거래 정보와 이 거래의 근거로 검색된 조문 원문을 보고 해당하는 호를 고른다(없으면 null).
  고른 호의 원문 구절을 그대로 인용해야 하고, 인용이 그 호 원문에 있을 때만 따른다.
- 판단하지 못하면 지정 대상으로 보지 않고 안내를 붙인다(Mock 규칙으로 짐작하지 않는다).
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from config.settings import get_settings
from schemas.analysis import RegulationMatch
from schemas.reason_code import ReasonCode
from services import fallback
from services.reason_code.applicability import ArticleLookup, _judge_tiers, _quote_in
from utils.logging import get_logger

logger = get_logger(__name__)

LAW_NAME = "외국환거래규정"
ARTICLE = "제10-11조"

_SYSTEM_PROMPT = """\
당신은 은행 외환 창구 업무를 돕는 보조 도구입니다.
외국환거래규정 제10-11조제1항은 거래외국환은행을 지정해야 하는 거래당사자를 호별로 정합니다.
거래 정보와 그 호 목록, 이 거래의 근거로 검색된 조문 원문을 받습니다. 이 거래의 고객이 어느 호에
해당하는지 법령 원문만 근거로 고르세요. 법률적 최종 판단은 은행원이 합니다.

규칙:
- 거래 종류로 정해지는 호만 고릅니다. 고객의 거주자 구분이나 증빙 여부로 정해지는 지급(제4-3조, 제4-4조에
  따른 지급)은 지급절차 판정이 따로 확인하므로 고르지 않습니다.
- 호에 항이 적혀 있으면(예: "제4-5조 제2항") 그 항이 정한 대상에 이 거래가 해당할 때만 고릅니다.
  근거 조문 원문에서 그 항의 대상을 확인하세요.
- 해당하는 호가 없거나, "기타 … 필요하다고 인정하는 자"처럼 따로 정해야 알 수 있는 호뿐이면 item을 null로 둡니다.
- quote에는 고른 호의 원문 구절을 글자 그대로 복사합니다(10~60자).
- reason에는 판단 이유를 한국어 한 문장으로 짧게 적습니다.
- 설명이나 코드블록 없이 아래 형식의 JSON 객체 하나만 출력하세요.

{"item": 4, "quote": "호 원문 구절", "reason": "판단 이유 한 문장"}
"""

NOT_JUDGED_NOTICE = (
    "거래외국환은행 지정 대상(제10-11조제1항)인지 AI가 판단하지 못해 지정 대상이 아닌 것으로 판정했습니다. "
    "해외유학·해외체재 경비, 해외직접투자, 해외부동산 취득, 자금 차입 등 지정 대상 거래인지 원문과 대조하세요."
)

_DELETED_RE = re.compile(r"<\s*삭\s*제\s*>")
# 개정 표시("<기획재정부고시 제2025-57호, 2025. 12. 29. 개정>")는 줄이 바뀌어 있기도 해서 꺾쇠 묶음을 통째로 지운다.
_AMENDMENT_RE = re.compile(r"<[^<>]{0,160}>")
_ITEM_RE = re.compile(r"(?m)^\s*(\d{1,2})\.\s*(.+?)(?=^\s*\d{1,2}\.\s|\Z)", re.DOTALL)
_PAGE_FOOTER_RE = re.compile(r"법제처\s+\d+\s+국가법령정보센터\s*외국환거래규정")

_MAX_CONTEXT_CHARS = 6000
_CACHE_SIZE = 256
_cache: OrderedDict[str, tuple[int | None, str | None, str]] = OrderedDict()
_cache_lock = threading.Lock()


@dataclass(frozen=True)
class DesignationResult:
    """``required``가 None이면 판단하지 못한 것이다(지정 대상이 아닌 것으로 판정하고 ``notice``를 붙인다)."""

    required: bool | None
    item: int | None = None
    item_text: str | None = None
    reason: str | None = None
    judged_by: str | None = None
    notice: str | None = None

    @property
    def basis(self) -> str | None:
        """판정 문구에 넣는 근거("외국환거래규정 제10-11조제1항제4호: 제4-5조 제2항 … 하는 자")."""

        if not self.required or self.item is None:
            return None
        return f"{LAW_NAME} {ARTICLE}제1항제{self.item}호: {self.item_text}"

    def as_dict(self) -> dict[str, Any]:
        return {"required": self.required, "item": self.item, "item_text": self.item_text, "reason": self.reason,
                "judged_by": self.judged_by, "notice": self.notice, "basis": self.basis}


def parse_items(article_text: str) -> dict[int, str]:
    """제10-11조 원문에서 제1항의 각 호(번호 → 원문)를 뽑는다. 삭제된 호와 개정 표시는 뺀다."""

    text = _PAGE_FOOTER_RE.sub(" ", str(article_text or ""))
    start = text.find("①")
    end = text.find("②", start + 1)
    first = text[start + 1:end if end > start else None] if start >= 0 else text
    first = _AMENDMENT_RE.sub(" ", _DELETED_RE.sub("[삭제]", first))
    items: dict[int, str] = {}
    for number, body in _ITEM_RE.findall(first):
        value = re.sub(r"\s+", " ", body).strip()
        if value and value != "[삭제]":
            items[int(number)] = value
    return items


def _context(matches: list[RegulationMatch], article_lookup: ArticleLookup | None) -> str:
    parts: list[str] = []
    total = 0
    for match in matches:
        if not match.article or match.article == ARTICLE:
            continue
        text = (article_lookup(match.law_name, match.article) if article_lookup else None) or match.content
        text = text.strip()[: _MAX_CONTEXT_CHARS - total]
        if not text:
            break
        parts.append(f"[{match.law_name} {match.article}]\n{text}")
        total += len(text)
    return "\n\n".join(parts)


def _parse(payload: dict, items: dict[int, str]) -> tuple[int | None, str | None]:
    if not isinstance(payload, dict) or "item" not in payload:
        raise ValueError("item이 없습니다.")
    value = payload.get("item")
    reason = str(payload.get("reason") or "").strip() or None
    if value is None or str(value).strip().lower() in {"", "null", "none"}:
        return None, reason
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"item이 숫자가 아닙니다: {value!r}") from exc
    if number not in items:
        raise ValueError(f"목록에 없는 호입니다: {number}")
    quote = str(payload.get("quote") or "").strip().strip("\"'“”‘’")
    if not _quote_in(quote, items[number]):
        raise ValueError("인용 구절이 고른 호의 원문에 없습니다.")
    return number, reason


def judge_designation(
    reason_code: ReasonCode,
    *,
    regulation_matches: list[RegulationMatch] | None,
    analysis: dict[str, Any] | None = None,
    article_lookup: ArticleLookup | None = None,
) -> DesignationResult:
    """이 거래가 제10-11조제1항의 어느 호(거래외국환은행 지정 대상)에 해당하는지 판단한다."""

    article_text = article_lookup(LAW_NAME, ARTICLE) if article_lookup else None
    items = parse_items(article_text or "")
    mode = get_settings().llm_mode
    tiers = _judge_tiers()
    selected = fallback.select_tiers(mode, tiers)
    if not items or mode == "mock" or not selected:
        return DesignationResult(required=None, notice=NOT_JUDGED_NOTICE)

    analysis = analysis or {}
    transaction = {
        "사유코드": f"{reason_code.code} {reason_code.name}",
        "사유코드 구분": reason_code.category,
        "사유코드 설명": reason_code.description,
        "거래 유형": analysis.get("transaction_category"),
        "거래 행위": analysis.get("transaction_action"),
        "정규화 목적": analysis.get("normalized_purpose"),
    }
    user_prompt = (
        "거래 정보:\n" + json.dumps({k: v for k, v in transaction.items() if v}, ensure_ascii=False)
        + f"\n\n{LAW_NAME} {ARTICLE}제1항 호 목록:\n"
        + json.dumps([{"item": n, "text": t} for n, t in items.items()], ensure_ascii=False)
        + "\n\n이 거래의 근거로 검색된 조문 원문:\n" + (_context(list(regulation_matches or []), article_lookup) or "(없음)")
    )
    key = hashlib.sha256((user_prompt + "|" + "|".join(t.label for t in selected)).encode("utf-8")).hexdigest()
    with _cache_lock:
        cached = _cache.get(key)
        if cached is not None:
            _cache.move_to_end(key)
    if cached is None:
        try:
            (number, reason), attempt = fallback.run(
                mode, tiers,
                lambda svc: _parse(svc.chat_json(_SYSTEM_PROMPT, user_prompt), items),
                what="거래외국환은행 지정 대상 판단",
            )
        except fallback.AllTiersFailed as exc:
            logger.warning("거래외국환은행 지정 대상 판단 실패 - 지정 대상이 아닌 것으로 판정합니다: %s", exc)
            return DesignationResult(required=None, notice=NOT_JUDGED_NOTICE)
        cached = (number, reason, attempt.tier.label)
        with _cache_lock:
            _cache[key] = cached
            _cache.move_to_end(key)
            while len(_cache) > _CACHE_SIZE:
                _cache.popitem(last=False)
    number, reason, judged_by = cached
    if number is None:
        return DesignationResult(required=False, reason=reason, judged_by=judged_by)
    return DesignationResult(required=True, item=number, item_text=items[number], reason=reason, judged_by=judged_by)


def reset_cache() -> None:
    with _cache_lock:
        _cache.clear()
