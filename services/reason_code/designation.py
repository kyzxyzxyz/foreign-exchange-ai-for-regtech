"""거래외국환은행 지정 대상 판단: 외국환거래규정 제10-11조제1항의 어느 호에 해당하는지 LLM이 고른다.

지급절차 판정(services/payment_procedure.py)은 거래외국환은행을 지정해야 하는 거래인데 당행이 지정은행이
아니면 처리할 수 없다고 판정한다(제10-9조제1항). 예전에는 사유코드 구분이 "자본거래"인지로 이를 대신했지만,
제10-11조제1항은 해외유학·해외체재 경비(제4호, 제4-5조) 같은 경상거래도 열거하고, 자본거래라도 열거되지 않은
거래가 있어 양쪽으로 틀렸다.

- 제10-11조 원문(색인에 저장한 조문 전문)에서 제1항의 각 호를 뽑는다. 호마다 근거 조문("제4-5조 제2항")이나
  장·절("제9장제2절")이 적혀 있다.
- 후보 호: ④에서 이 거래의 근거로 찾은 조문이 그 호가 적은 조문이거나 그 장·절에 속하는 호만 후보로 둔다
  (조문이 속한 장·절은 법령 원문 PDF의 장·절 제목 순서로 계산한다). 후보가 없으면 AI에 묻지 않고 지정 대상이
  아니다. 20개 호를 모두 보여 주면 AI가 관계없는 호(제4-3조 지급 등)를 고르는 일이 많았다.
- AI는 후보 호의 대상(항이 정한 대상, 취득·차입처럼 호가 적은 행위)에 이 거래가 해당하는지만 판단해 고르고,
  호나 근거 조문의 원문 구절을 그대로 인용해야 한다. 인용이 그 원문에 있을 때만 따른다.
- 판단하지 못하면 지정 대상으로 보지 않고, 어느 호의 후보였는지 안내를 붙인다(Mock 규칙으로 짐작하지 않는다).
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from config.settings import get_settings
from rag.document_loader import load_all_regulation_pdfs
from schemas.analysis import RegulationMatch
from schemas.reason_code import ReasonCode
from services import fallback
from services.reason_code.applicability import ArticleLookup, _judge_tiers, _quote_in
from utils.labels import CUSTOMER_TYPE_LABELS, RESIDENCE_STATUS_LABELS, label
from utils.logging import get_logger

logger = get_logger(__name__)

LAW_NAME = "외국환거래규정"
ARTICLE = "제10-11조"

_SYSTEM_PROMPT = """\
당신은 은행 외환 창구 업무를 돕는 보조 도구입니다.
외국환거래규정 제10-11조제1항은 거래외국환은행을 지정해야 하는 거래당사자를 호별로 정합니다.
이 거래의 근거 조문과 관련된 후보 호, 거래 정보, 후보 호가 가리키는 조문·항 원문을 받습니다. 이 거래의 고객이 후보 호의
대상에 해당하는지 법령 원문만 근거로 판단하세요. 법률적 최종 판단은 은행원이 합니다.

규칙:
- 호에 항이 적혀 있으면(예: "제4-5조 제2항") 그 항이 정한 대상(예: 해외체재자·해외유학생)에 이 거래가
  해당할 때만 고릅니다. 근거 조문의 다른 항(예: 제1항)에 나오는 대상이나 경비(예: 일반 해외여행자의 경비,
  외국에서의 치료비)이면 고르지 않습니다.
- 호가 정한 행위(예: 차입, 부동산 취득, 해외직접투자, 지사 설치·운영)를 이 거래의 고객이 할 때만 고릅니다.
  반대 방향의 거래(예: 차입금 상환, 처분대금 회수, 청산대금 회수)나 그 행위에 딸린 비용 지급이면 고르지 않습니다.
- 거래 정보의 고객 유형·거주자 구분은 은행원이 확정한 사실이니 그대로 씁니다. 그 밖의 세부 사항(예: 법인의
  종류, 체재 기간)을 알 수 없다는 이유만으로 빼지 말고, 호가 정한 대상·행위에 해당하는 거래인지로 판단합니다.
  세부 요건은 은행원이 확인합니다.
- 후보 호에 해당하지 않으면 item을 null로 둡니다. 후보에 없는 호는 고르지 마세요.
- quote에는 판단 근거가 되는 구절을 고른 호 또는 근거 조문 원문에서 글자 그대로 복사합니다(10~60자).
- reason에는 판단 이유를 한국어 한 문장으로 짧게 적습니다.
- 설명이나 코드블록 없이 아래 형식의 JSON 객체 하나만 출력하세요.

{"item": 4, "quote": "호 원문 구절", "reason": "판단 이유 한 문장"}
"""

NOT_JUDGED_NOTICE = (
    "거래외국환은행 지정 대상(제10-11조제1항)인지 AI가 판단하지 못해 지정 대상이 아닌 것으로 판정했습니다. "
    "해외유학·해외체재 경비, 해외직접투자, 해외부동산 취득, 자금 차입 등 지정 대상 거래인지 원문과 대조하세요."
)


def _candidate_notice(candidates: list[int]) -> str:
    numbers = ", ".join(f"제{n}호" for n in candidates)
    return (
        f"거래외국환은행 지정 대상일 수 있습니다(외국환거래규정 제10-11조제1항 {numbers}). AI가 해당 여부를 판단하지 못해 "
        "지정 대상이 아닌 것으로 판정했습니다. 원문과 대조하세요."
    )

_DELETED_RE = re.compile(r"<\s*삭\s*제\s*>")
# 개정 표시("<기획재정부고시 제2025-57호, 2025. 12. 29. 개정>")는 줄이 바뀌어 있기도 해서 꺾쇠 묶음을 통째로 지운다.
_AMENDMENT_RE = re.compile(r"<[^<>]{0,160}>")
_ITEM_RE = re.compile(r"(?m)^\s*(\d{1,2})\.\s*(.+?)(?=^\s*\d{1,2}\.\s|\Z)", re.DOTALL)
_PAGE_FOOTER_RE = re.compile(r"법제처\s+\d+\s+국가법령정보센터\s*외국환거래규정")
_ARTICLE_REF_RE = re.compile(r"제\d+-\d+조(?:의\d+)?")
_SECTION_REF_RE = re.compile(r"제(\d+)장\s*제(\d+)절")
# 법령 원문의 장·절 제목과 조문 머리글("제9-18조(해외지사의 설치)")을 순서대로 읽는다.
_HEADING_RE = re.compile(r"(?m)^\s*제(\d+)장\s|^\s*제(\d+)절\s|^\s*(제\d+-\d+조(?:의\d+)?)\(")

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


@lru_cache(maxsize=1)
def article_locations() -> dict[str, tuple[int | None, int | None]]:
    """외국환거래규정 조문 → (장, 절). 법령 원문 PDF의 장·절 제목 순서로 계산한다.

    색인에 저장한 장·절 정보는 일부 조문(제9-18조 등)이 틀려 있어 원문을 다시 읽는다. 읽지 못하면 비워 두고,
    장은 조문 번호 앞자리로 대신한다(``_location``).
    """

    try:
        pages = load_all_regulation_pdfs(get_settings().regulation_pdf_dir)
    except Exception:  # 원문을 못 읽으면 조문 번호로만 비교한다
        logger.warning("거래외국환은행 지정 대상 판단용 법령 원문을 읽지 못했습니다.", exc_info=True)
        return {}
    text = "\n".join(page.text for page in pages if LAW_NAME in page.file_name and "시행령" not in page.file_name)
    chapter = section = None
    locations: dict[str, tuple[int | None, int | None]] = {}
    for match in _HEADING_RE.finditer(text):
        if match.group(1):
            chapter, section = int(match.group(1)), None
        elif match.group(2):
            section = int(match.group(2))
        else:
            locations.setdefault(match.group(3), (chapter, section))
    return locations


def _location(article: str, locations: dict[str, tuple[int | None, int | None]]) -> tuple[int | None, int | None]:
    if article in locations:
        return locations[article]
    number = re.match(r"제(\d+)-", article)
    return (int(number.group(1)) if number else None), None


def candidate_items(
    items: dict[int, str], articles: list[str], locations: dict[str, tuple[int | None, int | None]],
) -> list[int]:
    """근거 조문이 그 호가 적은 조문이거나, 그 호가 적은 장·절("제9장제2절")에 속하면 후보로 둔다."""

    candidates: list[int] = []
    for number, text in items.items():
        refs = set(_ARTICLE_REF_RE.findall(text))
        sections = {(int(c), int(s)) for c, s in _SECTION_REF_RE.findall(text)}
        if any(article in refs or _location(article, locations) in sections for article in articles):
            candidates.append(number)
    return candidates


_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
# "제4-5조 제2항 및 제6항", "제9-39조제2항", "제9-5조제1항 및 제2항", "제7-14조 및 제7-15조"
_PARAGRAPH_REF_RE = re.compile(r"(제\d+-\d+조(?:의\d+)?)((?:\s*(?:및|,)?\s*제\d+항)*)")
_MAX_PARAGRAPH_CHARS = 2500


def _paragraphs(article_text: str) -> dict[int, str]:
    """조문 전문을 항(①, ②, …)별로 나눈다. 항 표시가 없으면 비운다."""

    text = _AMENDMENT_RE.sub(" ", _PAGE_FOOTER_RE.sub(" ", article_text or ""))
    positions: list[tuple[int, int]] = []
    start = 0
    for number, mark in enumerate(_CIRCLED, start=1):
        found = text.find(mark, start)
        if found < 0:
            continue  # 삭제되어 빠진 항이 있어도 다음 항을 찾는다
        positions.append((number, found))
        start = found + 1
    return {
        number: re.sub(r"\s+", " ", text[pos:(positions[i + 1][1] if i + 1 < len(positions) else len(text))]).strip()
        for i, (number, pos) in enumerate(positions)
    }


def _referenced_text(
    candidate_text: dict[int, str], matches: list[RegulationMatch], article_lookup: ArticleLookup | None,
    locations: dict[str, tuple[int | None, int | None]],
) -> str:
    """후보 호가 가리키는 조문·항의 원문만 잘라 보낸다.

    조문 전체를 앞에서부터 잘라 보내면 긴 조문(제9-39조)은 정작 지정 근거인 항이 빠지거나 제1항의 예외 목록과
    헷갈렸다. 항이 적혀 있으면 그 항만, 항 없이 조문만 적혀 있으면 조문 앞부분을, 장·절만 적혀 있으면 그 장·절에
    속하는 근거 조문의 앞부분을 보낸다.
    """

    if article_lookup is None:
        return ""
    matched = list(dict.fromkeys(m.article for m in matches if m.article))
    pieces: list[str] = []
    seen: set[str] = set()

    def add(label: str, text: str) -> None:
        if label not in seen and text:
            seen.add(label)
            pieces.append(f"[{LAW_NAME} {label}]\n{text[:_MAX_PARAGRAPH_CHARS]}")

    for item_text in candidate_text.values():
        for article, paragraph_refs in _PARAGRAPH_REF_RE.findall(item_text):
            if article not in matched:
                continue
            full = article_lookup(LAW_NAME, article) or ""
            numbers = [int(n) for n in re.findall(r"제(\d+)항", paragraph_refs)]
            paragraphs = _paragraphs(full)
            if numbers and paragraphs:
                for number in numbers:
                    add(f"{article} 제{number}항", paragraphs.get(number, ""))
            else:
                add(article, re.sub(r"\s+", " ", _AMENDMENT_RE.sub(" ", full)).strip())
        for chapter, section in _SECTION_REF_RE.findall(item_text):
            for article in matched:
                if _location(article, locations) == (int(chapter), int(section)):
                    add(article, re.sub(r"\s+", " ", _AMENDMENT_RE.sub(" ", article_lookup(LAW_NAME, article) or "")).strip())
    return "\n\n".join(pieces)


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


def _parse(payload: dict, items: dict[int, str], context: str = "") -> tuple[int | None, str | None]:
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
        raise ValueError(f"후보에 없는 호입니다: {number}")
    quote = str(payload.get("quote") or "").strip().strip("\"'“”‘’")
    if not (_quote_in(quote, items[number]) or _quote_in(quote, context)):
        raise ValueError("인용 구절이 고른 호나 근거 조문 원문에 없습니다.")
    return number, reason


def judge_designation(
    reason_code: ReasonCode,
    *,
    regulation_matches: list[RegulationMatch] | None,
    analysis: dict[str, Any] | None = None,
    article_lookup: ArticleLookup | None = None,
    locations: dict[str, tuple[int | None, int | None]] | None = None,
    customer: dict[str, Any] | None = None,
) -> DesignationResult:
    """이 거래가 제10-11조제1항의 어느 호(거래외국환은행 지정 대상)에 해당하는지 판단한다.

    ``customer``는 ②에서 확정한 고객 유형·거주자 구분(``customer_type``·``residence_status``)이다.
    """

    article_text = article_lookup(LAW_NAME, ARTICLE) if article_lookup else None
    items = parse_items(article_text or "")
    if not items:
        return DesignationResult(required=None, notice=NOT_JUDGED_NOTICE)
    matches = [m for m in (regulation_matches or []) if m.article and m.law_name == LAW_NAME]
    articles = list(dict.fromkeys(m.article for m in matches))
    candidates = candidate_items(items, articles, article_locations() if locations is None else locations)
    if not candidates:
        return DesignationResult(
            required=False,
            reason=f"근거 조문({', '.join(articles) or '없음'})이 제10-11조제1항 각 호가 정한 조문·절에 없습니다.",
        )
    candidate_text = {n: items[n] for n in candidates}
    mode = get_settings().llm_mode
    tiers = _judge_tiers()
    selected = fallback.select_tiers(mode, tiers)
    if mode == "mock" or not selected:
        return DesignationResult(required=None, notice=_candidate_notice(candidates))

    analysis = analysis or {}
    # AI에는 후보 호가 가리키는 항의 원문을 보내고, 인용 확인은 근거 조문 전체로도 한다.
    referenced = _referenced_text(
        candidate_text, matches, article_lookup, article_locations() if locations is None else locations
    )
    context = referenced or _context(matches, article_lookup)
    quote_context = referenced + "\n\n" + _context(matches, article_lookup)
    transaction = {
        "사유코드": f"{reason_code.code} {reason_code.name}",
        "사유코드 구분": reason_code.category,
        "사유코드 설명": reason_code.description,
        "거래 유형": analysis.get("transaction_category"),
        "거래 행위": analysis.get("transaction_action"),
        "정규화 목적": analysis.get("normalized_purpose"),
        "고객 유형": label(CUSTOMER_TYPE_LABELS, (customer or {}).get("customer_type")) if (customer or {}).get("customer_type") else None,
        "거주자 구분": label(RESIDENCE_STATUS_LABELS, (customer or {}).get("residence_status")) if (customer or {}).get("residence_status") else None,
    }
    user_prompt = (
        "거래 정보:\n" + json.dumps({k: v for k, v in transaction.items() if v}, ensure_ascii=False)
        + f"\n\n{LAW_NAME} {ARTICLE}제1항 후보 호:\n"
        + json.dumps([{"item": n, "text": t} for n, t in candidate_text.items()], ensure_ascii=False)
        + "\n\n후보 호가 가리키는 조문·항 원문:\n" + (context or "(없음)")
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
                lambda svc: _parse(svc.chat_json(_SYSTEM_PROMPT, user_prompt), candidate_text, quote_context),
                what="거래외국환은행 지정 대상 판단",
            )
        except fallback.AllTiersFailed as exc:
            logger.warning("거래외국환은행 지정 대상 판단 실패 - 지정 대상이 아닌 것으로 판정합니다: %s", exc)
            return DesignationResult(required=None, notice=_candidate_notice(candidates))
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
