"""외국환거래규정 조문의 별지 참조를 공식 서식 본문과 연결한다."""

from __future__ import annotations

import re
from dataclasses import dataclass

from rag.law_api import is_valid_form_text

_REFERENCE_RE = re.compile(r"(?:별지|별표)?\s*제?\s*(\d+)\s*(?:[-의]\s*(\d+))?\s*호?")
_LIST_ITEM_RE = re.compile(r"^\s*(?:\d+\s*[.)]|[가-하]\s*[.)]|[①-⑳])\s*(.*)$")
_DOCUMENT_CUES = ("서", "증명", "계약", "감정", "등본", "사본", "원본", "명세", "내역", "자료")
# 첨부서류 목록이 끝났음을 뜻하는 표시. HWP 서식은 목록 바로 뒤에 "※ 유의사항"이나
# 다음 서식("[별지 제2-4호의 2 서식]")이 같은 줄로 이어지는 경우가 많다.
_ATTACHMENT_END_RE = re.compile(
    r"※|\[\s*별지|유\s*의\s*사\s*항|작\s*성\s*방\s*법|처\s*리\s*기\s*간"
)
_AMENDMENT_MARK_RE = re.compile(r"[〈<]\s*(?:신설|개정|삭제)[^〉>]{0,20}[〉>]")


@dataclass(frozen=True)
class ResolvedForm:
    reference: str
    law_name: str
    title: str
    text: str
    source_url: str
    attachment_documents: tuple[str, ...]


def normalize_form_reference(value: str, branch_number: str = "") -> str:
    raw = re.sub(r"\s+", "", str(value or ""))
    match = _REFERENCE_RE.search(raw)
    if match and ("-" in raw or "의" in raw or "별지" in raw or "별표" in raw):
        major = int(match.group(1))
        branch = int(match.group(2)) if match.group(2) else 0
        return f"{major}-{branch}" if branch else str(major)
    digits = re.sub(r"\D", "", raw)
    branch_digits = re.sub(r"\D", "", str(branch_number or ""))
    if not digits:
        return ""
    if branch_digits and int(branch_digits):
        return f"{int(digits)}-{int(branch_digits)}"
    if len(digits) == 6:
        major, branch = divmod(int(digits), 100)
        return f"{major}-{branch}" if branch else str(major)
    return str(int(digits))


def extract_attachment_documents(text: str) -> list[str]:
    if not is_valid_form_text(text):
        return []
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    anchor = re.search(r"(?:<\s*)?첨부\s*서류(?:\s*>)?", normalized)
    if not anchor:
        return []
    tail = re.sub(r"(?<![\d\n])(\d{1,2}\s*[.)])\s*", r"\n\1 ", normalized[anchor.end():])
    lines = [line.strip() for line in tail.splitlines() if line.strip()]
    documents: list[str] = []
    current: list[str] = []

    def flush() -> None:
        nonlocal current
        if not current:
            return
        value = re.sub(r"\s+", " ", " ".join(current)).strip(" ·,:;.-")
        current = []
        # "“양도가액”란에는 … 기재"처럼 번호가 붙은 작성요령 문장은 서류가 아니다.
        if re.search(r"란에는", value):
            return
        if value and len(value) <= 320 and any(cue in value for cue in _DOCUMENT_CUES):
            if value not in documents:
                documents.append(value)

    for line in lines:
        line = _AMENDMENT_MARK_RE.sub("", line).strip()
        match = _LIST_ITEM_RE.match(line)
        if match:
            flush()
            body = match.group(1).strip()
        elif current:
            if re.match(r"^(?:처리기간|신청인|신고인|유의사항|작성방법)", line):
                flush()
                break
            body = line
        else:
            continue
        end = _ATTACHMENT_END_RE.search(body)
        if end:
            current.append(body[: end.start()])
            flush()
            break
        current.append(body)
    flush()
    return documents


class FormResolver:
    def __init__(self, forms: list[dict] | None = None) -> None:
        self._forms = list(forms or [])

    def resolve(self, reference: str, *, law_name: str | None = None) -> list[ResolvedForm]:
        wanted = normalize_form_reference(reference)
        if not wanted:
            return []
        resolved: list[ResolvedForm] = []
        for form in self._forms:
            if law_name and form.get("law_name") != law_name:
                continue
            stored = normalize_form_reference(str(form.get("form_number") or ""),
                                              str(form.get("branch_number") or ""))
            text = str(form.get("text") or "")
            if stored != wanted or not is_valid_form_text(text):
                continue
            resolved.append(ResolvedForm(
                reference=re.sub(r"\s*서식\s*$", "", str(reference or "")).strip(),
                law_name=str(form.get("law_name") or law_name or ""),
                title=str(form.get("title") or ""), text=text,
                source_url=str(form.get("source_url") or ""),
                attachment_documents=tuple(extract_attachment_documents(text)),
            ))
        return resolved
