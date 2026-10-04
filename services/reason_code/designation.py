"""거래외국환은행 지정 대상 판단: 외국환거래규정 제10-11조제1항의 원문 참조 관계로 찾는다(AI를 쓰지 않는다).

지급절차 판정(services/payment_procedure.py)은 거래외국환은행을 지정해야 하는 거래인데 당행이 지정은행이
아니면 처리할 수 없다고 판정한다(제10-9조제1항). 예전에는 사유코드 구분이 "자본거래"인지로 이를 대신했지만,
제10-11조제1항은 해외유학·해외체재 경비(제4호, 제4-5조) 같은 경상거래도 열거하고, 자본거래라도 열거되지 않은
거래(증권 취득, 대여 등)가 있어 양쪽으로 틀렸다.

1. 제10-11조 원문(색인에 저장한 조문 전문)에서 제1항의 각 호를 뽑는다. 호마다 근거 조문("제4-5조 제2항")이나
   장·절("제9장제2절")이 적혀 있다.
2. ④에서 RAG가 이 거래의 근거로 찾은 조문이 그 호가 적은 조문이거나 그 장·절에 속하면 그 호를 후보로 둔다
   (조문이 속한 장·절은 법령 원문 PDF의 장·절 제목 순서로 계산한다).
3. 후보 호가 있으면 "지정 대상일 수 있는 거래"로 판정하고 호 원문을 근거로 보여 준다. 그 호의 대상·행위(예:
   부동산 취득인지 처분대금 회수인지)에 해당하는지는 은행원이 근거를 보고 판단한다.

AI가 후보 호의 조건까지 판단하게 했더니(#86~#89) 같은 근거 조문을 받고도 실행마다 해외유학·해외부동산 취득을
맞혔다 틀렸다 해서, 결론 대신 근거를 제시하도록 바꿨다(41.124).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from config.settings import get_settings
from rag.document_loader import load_all_regulation_pdfs
from schemas.analysis import RegulationMatch
from services.reason_code.applicability import ArticleLookup
from utils.logging import get_logger

logger = get_logger(__name__)

LAW_NAME = "외국환거래규정"
ARTICLE = "제10-11조"

NOT_FOUND_NOTICE = (
    "외국환거래규정 제10-11조 원문을 찾지 못해 거래외국환은행 지정 대상인지 확인하지 못했습니다. "
    "해외유학·해외체재 경비, 해외직접투자, 해외부동산 취득, 자금 차입 등 지정 대상 거래인지 원문과 대조하세요."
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

@dataclass(frozen=True)
class DesignationResult:
    """``required``가 True면 지정 대상일 수 있는 거래(후보 호 있음), None이면 원문을 찾지 못한 것이다."""

    required: bool | None
    items: tuple[int, ...] = ()
    item_texts: tuple[str, ...] = ()
    reason: str | None = None
    notice: str | None = None

    @property
    def item(self) -> int | None:
        return self.items[0] if self.items else None

    @property
    def basis(self) -> str | None:
        """판정 문구에 넣는 근거("외국환거래규정 제10-11조제1항제15호: 제9-39조제2항의 … 취득하고자 하는 자")."""

        if not self.required or not self.items:
            return None
        return " / ".join(
            f"{LAW_NAME} {ARTICLE}제1항제{number}호: {text}" for number, text in zip(self.items, self.item_texts)
        )

    def as_dict(self) -> dict[str, Any]:
        return {"required": self.required, "item": self.item, "items": list(self.items),
                "item_texts": list(self.item_texts), "reason": self.reason, "notice": self.notice, "basis": self.basis}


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


def judge_designation(
    *,
    regulation_matches: list[RegulationMatch] | None,
    article_lookup: ArticleLookup | None = None,
    locations: dict[str, tuple[int | None, int | None]] | None = None,
) -> DesignationResult:
    """이 거래의 근거 조문이 제10-11조제1항 어느 호의 근거 조문·장·절인지 원문 참조 관계로 찾는다."""

    article_text = article_lookup(LAW_NAME, ARTICLE) if article_lookup else None
    items = parse_items(article_text or "")
    if not items:
        return DesignationResult(required=None, notice=NOT_FOUND_NOTICE)
    articles = list(dict.fromkeys(
        m.article for m in (regulation_matches or []) if m.article and m.law_name == LAW_NAME
    ))
    candidates = candidate_items(items, articles, article_locations() if locations is None else locations)
    joined = ", ".join(articles) or "없음"
    if not candidates:
        return DesignationResult(
            required=False, reason=f"근거 조문({joined})이 제10-11조제1항 각 호가 정한 조문·절에 없습니다.",
        )
    numbers = ", ".join(f"제{n}호" for n in candidates)
    return DesignationResult(
        required=True,
        items=tuple(candidates),
        item_texts=tuple(items[n] for n in candidates),
        reason=(
            f"근거 조문({joined})이 제10-11조제1항 {numbers}가 정한 조문입니다. "
            "이 거래가 그 호의 대상·행위(예: 취득인지 처분대금 회수인지)에 해당하는지 확인하세요."
        ),
    )
