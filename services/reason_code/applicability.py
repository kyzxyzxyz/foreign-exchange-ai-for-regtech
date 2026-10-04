"""필요서류 적용 판단: 법령 원문에서 찾은 서류 후보가 이 거래에 해당하는지 LLM이 판단한다.

필요서류는 먼저 규칙으로 법령 원문에서 찾는다(``mapper.build_required_documents_result``).
규칙은 원문에 있는 서류 이름만 뽑을 수 있어 서류를 지어내지 않지만, 원문을 이해하지는 못한다.
그래서 다음과 같은 조건을 구분하지 못한다.

- 단서: "다만, 해외유학생은 … 재학증명서" → 해외출장 체재비에는 해당 없음
- 괄호: "차입(외화증권 발행을 포함하며 …)" → 일반 대출에는 증권발행신고서 해당 없음
- 거래 방향: 취득 신고 조문 → 처분대금 회수에는 취득 신고서 해당 없음

이 단계에서 LLM은 **후보 안에서만** 해당 / 조건부 / 해당 없음을 고르고, 근거를 원문 표현으로
적는다. 새 서류를 더하지 않는다. 사유코드마다 정답 서류를 코드에 적어 두지 않는다.

- 처리 순서는 거래 문맥 분석과 같다(1순위 Ollama Cloud → 2순위 로컬 Ollama). Mock 규칙으로는
  판단하지 않고, 판단하지 못하면 후보를 모두 그대로 보여 주며 안내를 붙인다.
- 제4-2조제1항의 "지급등의 사유와 금액을 입증하는 서류"는 증빙 거래 전체에 적용되는 일반 원칙이라
  해당 없음으로 빼지 않는다. 판단 뒤 필수 서류가 하나도 남지 않으면 검색된 제4-2조에서 이 서류를 붙인다.
- 개인정보가 섞일 수 있는 송금 목적 원문·수취인명은 보내지 않고, 사유코드와 거래 분석 결과만 보낸다.
- 서식 첨부서류는 따로 판단하지 않고 그 신고서를 따르지만, 이름 자체에 조건이 적힌 첨부서류("○○인 경우
  △△계약서")는 LLM이 그 조건 부분을 이름에서 그대로 옮겨 적게 한다. 옮긴 문구가 실제로 서류 이름에 있을 때만
  조건부로 바꾼다(문구 목록을 코드에 두지 않는다). 첨부서류가 아닌 후보는 원문 구절로 조건부를 판단한다.
- 조문이 거래 유형별 신고서 서식을 목록으로 정한 경우(제7-4조), 이 거래의 유형도 LLM이 목록 안에서 고른다
  (``choose_listed_form``). 사유코드 이름의 단어로 고르지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections import OrderedDict
from collections.abc import Callable
from difflib import SequenceMatcher
from typing import Any

from config.settings import get_settings
from schemas.analysis import RegulationMatch, RequiredDocumentItem, RequiredDocumentsResult
from schemas.reason_code import ReasonCode
from services import fallback
from utils.logging import get_logger

logger = get_logger(__name__)

_SYSTEM_PROMPT = """\
당신은 은행 외환 창구 업무를 돕는 보조 도구입니다.
거래 정보와 법령 원문, 그리고 그 원문에서 찾은 필요서류 후보 목록을 받습니다.
각 후보가 이 거래에 필요한지 법령 원문만 근거로 판단하세요. 법률적 최종 판단은 은행원이 합니다.

판단 기준:
- required: 이 거래에 그대로 적용되는 서류
- conditional: 원문에 조건 문구("…하는 경우", "다만, …은", "…에 한하여", "요구 시" 등)가 있어
  그 조건을 충족할 때만 필요한 서류. 거래 정보만으로 조건 충족 여부를 알 수 없으면 conditional로 하고
  조건을 적습니다. 법령이 조건 없이 요구하는 서류(예: "다음 각 호의 서류"의 각 호)는 거래 정보가
  부족해도 required입니다.
- not_applicable: 원문의 단서·괄호·대상 한정 때문에 이 거래에는 해당하지 않거나,
  원문이 정한 행위(예: 취득·신규 투자·발행)와 이 거래의 행위(예: 처분대금 회수·대출 상환)가 달라
  해당하지 않는 서류

규칙:
- 후보 목록에 없는 서류를 새로 만들지 마세요.
- 모든 후보에 대해 판단하고, id는 후보의 id를 그대로 씁니다.
- article에는 근거 조문 번호를 법령 원문 머리글([법령명 조문])에 적힌 그대로 씁니다(예: 제4-5조).
- quote에는 그 조문 원문에서 판단 근거가 되는 구절을 글자 그대로 복사합니다(20~80자, 고쳐 쓰지 않음).
  conditional·not_applicable이면 서류 이름이 아니라 조건·대상·행위를 정한 구절을 인용합니다.
- reason에는 판단 이유를 한국어 한 문장으로 짧게 적습니다. 조건부면 조건을 적습니다.
- 서식 첨부서류(id가 a0, a1 …)는 그 서식으로 내는 서류를 따르므로 applicability를 판단하지 않고,
  attachments에 첨부서류 id마다 name_condition만 적습니다. name_condition에는 첨부서류 이름 자체에
  그 서류를 낼지 말지를 가르는 조건이 적혀 있을 때(예: "○○인 경우 △△계약서"의 "○○인 경우") 그 조건
  부분을 서류 이름에서 글자 그대로 복사합니다. 조건이 없으면 빈 문자열입니다. 다음은 조건이 아닙니다.
  - 서류가 무엇을 입증하거나 담는지 설명하는 말(예: "○○을 입증할 수 있는 서류"의 "○○을 입증할 수 있는")
  - 괄호 안에서 서류 내용을 설명하는 문구(예: "△△보고서(○○의 경우 □□를 포함한다)")
  - 서류를 내는 시점(예: "… 후 즉시")
- 설명이나 코드블록 없이 아래 형식의 JSON 객체 하나만 출력하세요.

{"documents": [{"id": 0, "applicability": "required|conditional|not_applicable", "article": "제4-5조", "quote": "원문 구절", "reason": "판단 이유 한 문장"}],
 "attachments": [{"id": "a0", "name_condition": ""}]}
"""

_UNVERIFIED_LOOSENING = "AI 판단 근거 구절을 법령 원문에서 확인하지 못해 원래대로 둡니다. 원문과 대조하세요."
_REQUESTED_NOTE = "서류 이름에 적힌 대로 요구할 때만 냅니다."

_MAX_ARTICLE_CHARS = 4000
_MAX_TOTAL_CHARS = 10000
_VALID = {"required", "conditional", "not_applicable"}

_GENERIC_NAME = "지급등의 사유와 금액을 입증하는 서류"
_GENERIC_ARTICLE = "제4-2조"

_NOT_JUDGED_NOTICE = (
    "AI 적용 판단을 하지 못해 법령 원문에서 찾은 서류 후보를 모두 표시합니다. "
    "단서·조건이 이 거래에 해당하는지 원문과 대조하세요."
)

_CACHE_SIZE = 256
_Decisions = dict[int, tuple[str, str | None]]
_cache: OrderedDict[str, tuple[_Decisions, dict[str, str], str]] = OrderedDict()
_cache_lock = threading.Lock()


def _is_generic(name: str) -> bool:
    return name.replace(" ", "") == _GENERIC_NAME.replace(" ", "")


def _judge_tiers() -> list[fallback.Tier]:
    """거래 문맥 분석과 같은 순위에서 Mock만 뺀다(규칙으로는 적용 여부를 판단하지 않는다)."""

    from services.llm import llm_tiers

    return [tier for tier in llm_tiers() if tier.key != "mock"]


ArticleLookup = Callable[[str, "str | None"], "str | None"]


def _full_text(match: RegulationMatch, article_lookup: ArticleLookup | None) -> str:
    """검색 결과는 조문 일부일 수 있어(예: 제9-39조 제2항 제1호까지만) 가능하면 조문 전문을 쓴다."""

    if article_lookup is not None:
        try:
            full = article_lookup(match.law_name, match.article)
        except Exception:  # noqa: BLE001 - 전문을 못 찾으면 검색 결과로 판단한다
            logger.warning("조문 전문을 찾지 못했습니다: %s %s", match.law_name, match.article, exc_info=True)
            full = None
        if full and len(full) >= len(match.content):
            return full
    return match.content


def _article_texts(matches: list[RegulationMatch], article_lookup: ArticleLookup | None = None) -> dict[str, str]:
    """조문 번호 → 원문(인용 구절 확인용)."""

    texts: dict[str, str] = {}
    for match in matches:
        if match.article and match.source_role in {"regulation_article", "sample"}:
            texts[match.article] = texts.get(match.article, "") + _full_text(match, article_lookup)
    return texts


def _law_texts(matches: list[RegulationMatch], article_lookup: ArticleLookup | None = None) -> str:
    seen: set[tuple[str, str | None]] = set()
    parts: list[str] = []
    total = 0
    for match in matches:
        key = (match.law_name, match.article)
        if key in seen or match.source_role not in {"regulation_article", "sample"}:
            continue
        seen.add(key)
        text = _full_text(match, article_lookup).strip()[:_MAX_ARTICLE_CHARS]
        if total + len(text) > _MAX_TOTAL_CHARS:
            break
        total += len(text)
        parts.append(f"[{match.law_name} {match.article or ''}]\n{text}")
    return "\n\n".join(parts)


def _build_user_prompt(
    reason_code: ReasonCode,
    analysis: dict[str, Any] | None,
    items: list[RequiredDocumentItem],
    matches: list[RegulationMatch],
    attachments: list[RequiredDocumentItem] = (),
    article_lookup: ArticleLookup | None = None,
) -> str:
    analysis = analysis or {}
    transaction = {
        "사유코드": f"{reason_code.code} {reason_code.name}",
        "사유코드 구분": reason_code.category,
        "사유코드 설명": reason_code.description,
        "거래 유형": analysis.get("transaction_category"),
        "거래 행위": analysis.get("transaction_action"),
        "거래 성격": analysis.get("transaction_nature"),
        "정규화 목적": analysis.get("normalized_purpose"),
    }
    candidates = []
    for i, item in enumerate(items):
        candidate = {"id": i, "name": item.name, "source": f"{item.source_law_name or ''} {item.source_article or ''}".strip()}
        attached = [
            {"id": f"a{j}", "name": a.name} for j, a in enumerate(attachments) if a.attachment_of == item.name
        ]
        if attached:
            candidate["서식 첨부서류(이 서류를 낼 때 함께 냄)"] = attached
        candidates.append(candidate)
    return (
        "거래 정보:\n" + json.dumps({k: v for k, v in transaction.items() if v}, ensure_ascii=False)
        + "\n\n필요서류 후보:\n" + json.dumps(candidates, ensure_ascii=False)
        + "\n\n법령 원문:\n" + _law_texts(matches, article_lookup)
    )


def _cache_key(user_prompt: str, model_labels: list[str]) -> str:
    return hashlib.sha256((user_prompt + "|" + "|".join(model_labels)).encode("utf-8")).hexdigest()


def _compact(text: str) -> str:
    return "".join(str(text or "").split())


def _letters(text: str) -> str:
    """한글·영문·숫자만 남긴다(따옴표·괄호·가운뎃점 표기 차이를 무시하고 구절을 비교)."""

    return re.sub(r"[^0-9A-Za-z가-힣]", "", str(text or ""))


def _quote_in(quote: str, text: str) -> bool:
    """인용 구절이 원문에 있는지. 몇 글자 다르게 옮겨도 대부분(80%)이 이어서 같으면 인정한다."""

    q, t = _letters(quote), _letters(text)
    if len(q) < 6:
        return False
    if q in t:
        return True
    longest = SequenceMatcher(None, q, t, autojunk=False).find_longest_match(0, len(q), 0, len(t)).size
    return longest >= max(10, int(len(q) * 0.8))


def _quotes_only_the_name(quote: str, name: str) -> bool:
    """인용 구절이 서류 이름을 옮긴 것뿐이면 조건·대상의 근거가 될 수 없다."""

    q = _compact(quote).lstrip("0123456789.)")
    n = _compact(name).replace("(요구시)", "")
    return bool(q) and (q in n or (n in q and len(q) - len(n) < 8))


def _verified_note(row: dict, articles: dict[str, str]) -> tuple[str | None, bool]:
    """근거 구절이 실제 원문에 있으면 조문과 함께 적은 문구를, 없으면 이유만 돌려준다.

    LLM이 조문 번호를 잘못 적는 경우가 있어, 인용 구절이 실제로 들어 있는 조문을 원문에서 찾아 쓴다.
    """

    reason = str(row.get("reason") or row.get("note") or "").strip()
    quote = str(row.get("quote") or "").strip().strip("\"'“”‘’")
    found: str | None = None
    if len(_compact(quote)) >= 6:
        claimed = str(row.get("article") or "").strip()
        order = ([claimed] if claimed in articles else []) + [a for a in articles if a != claimed]
        found = next((a for a in order if _quote_in(quote, articles[a])), None)
    if found:
        note = f"{reason} (근거: {found} “{quote}”)" if reason else f"근거: {found} “{quote}”"
        return note, True
    # 근거 구절을 확인하지 못하면 조문 번호는 믿을 수 없으므로 이유 문장만 남긴다.
    return (reason or None), False


def _name_condition(row: dict, name: str) -> str | None:
    """LLM이 서류 이름에서 옮긴 조건 문구가 실제로 이름 안에 있을 때만 돌려준다.

    이름에 없는 문구를 지어냈거나 이름 전체를 옮긴 경우는 조건으로 보지 않는다.
    """

    condition = str(row.get("name_condition") or "").strip().strip("\"'“”‘’")
    wanted, whole = _letters(condition), _letters(name)
    if len(wanted) < 2 or wanted not in whole or wanted == whole:
        return None
    return condition


def _parse(
    payload: dict, names: list[str], articles: dict[str, str], attachment_names: list[str] = ()
) -> tuple[_Decisions, dict[str, str]]:
    """판단 결과와, 이름에 조건이 적힌 서식 첨부서류(이름 → 이름에서 옮긴 조건 문구)를 돌려준다."""

    count = len(names)
    conditions: dict[str, str] = {}
    rows = payload.get("documents")
    if not isinstance(rows, list):
        raise ValueError("documents 목록이 없습니다.")
    decisions: dict[int, tuple[str, str | None]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            index = int(row.get("id"))
        except (TypeError, ValueError):
            continue
        value = str(row.get("applicability") or "").strip()
        if 0 <= index < count and value in _VALID:
            note, verified = _verified_note(row, articles)
            if verified and value != "required" and _quotes_only_the_name(str(row.get("quote") or ""), names[index]):
                verified = False
            if value != "required" and not verified:
                # 필수 서류를 조건부로 낮추거나 빼는 판단은 원문 근거 구절을 확인했을 때만 따른다.
                # 따르지 않은 판단과 이유는 은행원이 "해당 없음" 처리를 판단할 때 참고하도록 남긴다.
                decisions[index] = (f"unverified:{value}", note)
                continue
            decisions[index] = (value, note)
    if not decisions:
        raise ValueError("판단 결과가 비어 있습니다.")
    for row in payload.get("attachments") or []:
        if not isinstance(row, dict):
            continue
        match = re.fullmatch(r"a(\d+)", str(row.get("id") or "").strip())
        if match and int(match.group(1)) < len(attachment_names):
            name = attachment_names[int(match.group(1))]
            if condition := _name_condition(row, name):
                conditions[name] = condition
    return decisions, conditions


def _generic_item(matches: list[RegulationMatch]) -> RequiredDocumentItem | None:
    """검색된 제4-2조에 일반 증빙 문구가 있으면 그 서류를 만든다(원문 근거가 있을 때만)."""

    for match in matches:
        compact = "".join(match.content.split())
        if match.article == _GENERIC_ARTICLE and _GENERIC_NAME.replace(" ", "") in compact:
            return RequiredDocumentItem(
                name=_GENERIC_NAME,
                source_article=_GENERIC_ARTICLE,
                source_law_name=match.law_name,
                applicability="required",
                applicability_note="외국환거래규정 제4-2조제1항: 지급등을 하려는 자는 지급등의 증빙서류를 제출해야 합니다.",
            )
    return None


def _named_condition_note(condition: str) -> str:
    return f"서류 이름에 적힌 조건(“{condition}”)에 해당할 때만 냅니다."


def judge_required_documents(
    result: RequiredDocumentsResult,
    *,
    reason_code: ReasonCode,
    regulation_matches: list[RegulationMatch] | None,
    analysis: dict[str, Any] | None = None,
    article_lookup: ArticleLookup | None = None,
) -> RequiredDocumentsResult:
    """서류 후보마다 해당 / 조건부 / 해당 없음을 판단해 결과를 고친다. 판단 못 하면 그대로 두고 안내한다."""

    items = list(result.items)
    matches = list(regulation_matches or [])
    if not items:
        return result

    mode = get_settings().llm_mode
    tiers = _judge_tiers()
    if mode == "mock" or not fallback.select_tiers(mode, tiers):
        return result.model_copy(update={"judge_notice": _NOT_JUDGED_NOTICE})

    # 서식 첨부서류는 AI가 서식 본문을 보지 못해 따로 판단하지 않고, 그 서식으로 내는 신고서를 따른다.
    judged_items = [item for item in items if not item.attachment_of]
    attachments = [item for item in items if item.attachment_of]
    if not judged_items:
        return result
    user_prompt = _build_user_prompt(reason_code, analysis, judged_items, matches, attachments, article_lookup)
    articles = _article_texts(matches, article_lookup)
    key = _cache_key(user_prompt, [t.label for t in fallback.select_tiers(mode, tiers)])
    with _cache_lock:
        cached = _cache.get(key)
        if cached is not None:
            _cache.move_to_end(key)
    judged_by: str | None = None
    notice: str | None = None
    if cached is None:
        try:
            (decisions, conditions), attempt = fallback.run(
                mode,
                tiers,
                lambda svc: _parse(
                    svc.chat_json(_SYSTEM_PROMPT, user_prompt), [item.name for item in judged_items], articles,
                    [item.name for item in attachments],
                ),
                what="필요서류 적용 판단",
            )
        except fallback.AllTiersFailed as exc:
            logger.warning("필요서류 적용 판단 실패 - 후보를 그대로 표시합니다: %s", exc)
            return result.model_copy(update={"judge_notice": _NOT_JUDGED_NOTICE})
        judged_by = attempt.tier.label
        notice = fallback.fallback_notice(attempt, "필요서류 적용 판단")
        with _cache_lock:
            _cache[key] = (decisions, conditions, judged_by)
            _cache.move_to_end(key)
            while len(_cache) > _CACHE_SIZE:
                _cache.popitem(last=False)
    else:
        decisions, conditions, judged_by = cached

    by_name: dict[str, tuple[str, str | None]] = {}
    for index, item in enumerate(judged_items):
        if index in decisions:
            value, note = decisions[index]
            # 제4-2조제1항의 일반 증빙서류는 증빙 거래 전체에 적용되므로 빼거나 조건부로 낮추지 않는다.
            # 무증빙 처리(제4-3조) 여부는 지급절차 판정이 정한다.
            if _is_generic(item.name) and value != "required":
                value, note = "required", None
            by_name[item.name] = (value, note)

    kept: list[RequiredDocumentItem] = []
    excluded: list[RequiredDocumentItem] = []
    for item in items:
        if item.attachment_of:
            parent = by_name.get(item.attachment_of)
            condition = conditions.get(item.name)
            if parent is None or parent[0].startswith("unverified"):
                if condition:
                    item = item.model_copy(update={
                        "applicability": "conditional", "is_conditional": True,
                        "applicability_note": _named_condition_note(condition),
                    })
                kept.append(item)
                continue
            value = parent[0]
            note = (
                f"{item.attachment_of}이(가) 이 거래에 해당하지 않아 그 서식의 첨부서류도 함께 뺐습니다."
                if value == "not_applicable"
                else f"{item.attachment_of}의 서식({item.form_reference or '별지 서식'}) 첨부서류입니다."
                + (f" 조건: {parent[1]}" if value == "conditional" and parent[1] else "")
            )
            # 신고서가 필요해도, 이름에 조건이 적힌 첨부서류("○○인 경우 …")와 '(요구 시)' 서류는
            # 그 경우에만 내는 조건부 서류로 둔다. 이름의 조건은 AI가 이름에서 옮긴 문구로 확인한다.
            if value == "required" and condition:
                value = "conditional"
                note = _named_condition_note(condition) + " " + note
            elif value == "required" and item.is_conditional:
                value = "conditional"
                note = "서류 이름에 적힌 경우에만 냅니다. " + note
        elif item.name not in by_name:
            # AI가 판단하지 않고 빠뜨린 후보는 그대로 둔다(판단 결과 없음).
            kept.append(item)
            continue
        else:
            value, note = by_name[item.name]
            if value == "unverified:conditional" and item.is_conditional:
                # 이미 조건부('(요구 시)')인 서류를 AI도 조건부라 하면 바뀌는 것이 없으므로 근거 구절 확인 없이
                # 조건부로 두고, 같은 말을 "근거 미확인" 안내로 한 번 더 보여 주지 않는다.
                value, note = "conditional", _REQUESTED_NOTE
            elif value.startswith("unverified"):
                kept.append(
                    item.model_copy(
                        update={
                            "applicability_note": _UNVERIFIED_LOOSENING,
                            "ai_suggestion": value.split(":", 1)[1],
                            "ai_reason": note,
                        }
                    )
                )
                continue
        updated = item.model_copy(
            update={
                "applicability": value,
                "applicability_note": note,
                "is_conditional": item.is_conditional or value == "conditional",
            }
        )
        (excluded if value == "not_applicable" else kept).append(updated)

    if not any(not item.is_conditional for item in kept):
        generic = _generic_item(matches)
        if generic is not None and not any(_is_generic(item.name) for item in kept):
            kept.insert(0, generic)

    # 필수 서류를 앞에, 조건부 서류를 뒤에 둔다(안정 정렬).
    kept.sort(key=lambda item: item.is_conditional)
    return result.model_copy(
        update={"items": kept, "excluded_items": excluded, "judged_by": judged_by, "judge_notice": notice}
    )


_FORM_CHOICE_PROMPT = """\
당신은 은행 외환 창구 업무를 돕는 보조 도구입니다.
법령 조문이 거래 유형별로 내야 할 신고서 서식을 목록으로 정해 두었습니다. 거래 정보와 그 목록을 받습니다.
이 거래가 목록의 어느 거래 유형에 해당하는지 법령 문구와 거래 정보만 보고 하나를 고르세요.
법률적 최종 판단은 은행원이 합니다.

규칙:
- 송금을 신청한 고객이 하는 행위를 기준으로 고릅니다. 예를 들어 고객이 다른 회사가 발행·모집하는 증권을
  사거나 청약하면 고객에게는 증권을 발행하는 거래가 아니라 증권을 취득하는 거래입니다.
- 이 거래 자체가 그 유형의 거래일 때만 고릅니다. 해당하는 유형이 없거나 확실하지 않으면 id를 null로 둡니다.
- 목록에 없는 유형을 새로 만들지 마세요. id는 목록의 id를 그대로 씁니다.
- reason에는 고른 이유를 한국어 한 문장으로 짧게 적습니다.
- 설명이나 코드블록 없이 아래 형식의 JSON 객체 하나만 출력하세요.

{"id": 0, "reason": "고른 이유 한 문장"}
"""

_form_cache: OrderedDict[str, int] = OrderedDict()


def _parse_form_choice(payload: dict, count: int) -> int:
    """고른 목록 번호를 돌려준다. 해당 유형이 없다고 답하면 -1."""

    if not isinstance(payload, dict) or "id" not in payload:
        raise ValueError("id가 없습니다.")
    value = payload.get("id")
    if value is None or str(value).strip().lower() in {"", "null", "none"}:
        return -1
    try:
        index = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"id가 숫자가 아닙니다: {value!r}") from exc
    if not 0 <= index < count:
        raise ValueError(f"목록에 없는 id입니다: {index}")
    return index


def choose_listed_form(
    labels: list[str], *, reason_code: ReasonCode | None, law_name: str = "", article: str | None = None,
) -> int | None:
    """조문의 거래 유형별 신고서 목록(예: 제7-4조)에서 이 거래의 유형을 LLM이 고른다.

    사유코드 이름의 단어로 고르지 않는다. 판단하지 못하거나 해당 유형이 없다고 하면 None을 돌려주고,
    그 조문에서는 신고서를 뽑지 않는다(Mock 규칙으로 짐작하지 않는다).
    """

    if not labels or reason_code is None:
        return None
    mode = get_settings().llm_mode
    tiers = _judge_tiers()
    selected = fallback.select_tiers(mode, tiers)
    if mode == "mock" or not selected:
        return None
    transaction = {
        "사유코드": f"{reason_code.code} {reason_code.name}",
        "사유코드 구분": reason_code.category,
        "사유코드 설명": reason_code.description,
    }
    user_prompt = (
        "거래 정보:\n" + json.dumps({k: v for k, v in transaction.items() if v}, ensure_ascii=False)
        + f"\n\n신고서 서식 목록({law_name} {article or ''}):\n"
        + json.dumps([{"id": i, "거래 유형": label} for i, label in enumerate(labels)], ensure_ascii=False)
    )
    key = _cache_key("form|" + user_prompt, [t.label for t in selected])
    with _cache_lock:
        cached = _form_cache.get(key)
        if cached is not None:
            _form_cache.move_to_end(key)
    if cached is None:
        try:
            cached, _ = fallback.run(
                mode, tiers,
                lambda svc: _parse_form_choice(svc.chat_json(_FORM_CHOICE_PROMPT, user_prompt), len(labels)),
                what="신고서 서식 선택",
            )
        except fallback.AllTiersFailed as exc:
            logger.warning("신고서 서식 선택 실패 - 이 조문에서는 신고서를 뽑지 않습니다: %s", exc)
            return None
        with _cache_lock:
            _form_cache[key] = cached
            _form_cache.move_to_end(key)
            while len(_form_cache) > _CACHE_SIZE:
                _form_cache.popitem(last=False)
    return None if cached < 0 else cached


def reset_cache() -> None:
    with _cache_lock:
        _cache.clear()
        _form_cache.clear()
