"""사유와 외국환거래규정 조문의 적용범위를 비교한다.

사유코드를 특정 조문번호나 정답서류에 연결하지 않는다. 거래영역·주체·행위와
조문의 제목·본문을 비교해 의미가 비슷할 뿐 적용대상이 다른 조문을 제거한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

UNKNOWN = "UNKNOWN"
PAYMENT_GENERAL = "PAYMENT_GENERAL"
PAYMENT_INSTRUMENT = "PAYMENT_INSTRUMENT"
REMITTANCE_OPERATOR = "REMITTANCE_OPERATOR"
MONEY_CHANGER_OPERATOR = "MONEY_CHANGER_OPERATOR"
OTHER_FX_OPERATOR = "OTHER_FX_OPERATOR"

_OPERATOR_DOMAINS = {REMITTANCE_OPERATOR, MONEY_CHANGER_OPERATOR, OTHER_FX_OPERATOR}

_TAG_TO_DOMAIN = {
    "FDI": "FDI", "REAL_ESTATE": "REAL_ESTATE", "STUDY_ABROAD": "STUDY_ABROAD",
    "TRAVEL": "TRAVEL", "TRADE": "TRADE", "SERVICE": "SERVICE",
    "IP_ROYALTY": "IP_ROYALTY", "FINANCE_COST": "FINANCE_COST",
    "INVESTMENT_INCOME": "INVESTMENT_INCOME", "PERSONAL": "PERSONAL_TRANSFER",
    "IMMIGRATION_GIFT_INHERITANCE": "PERSONAL_TRANSFER", "BRANCH": "BRANCH",
    "SECURITIES_INVESTMENT": "SECURITIES", "LOAN": "LOAN", "WAGE_OTHER": "WAGE",
}

_DOMAIN_PATTERNS: dict[str, tuple[str, ...]] = {
    REMITTANCE_OPERATOR: ("소액해외송금업", "소액 해외송금업"),
    MONEY_CHANGER_OPERATOR: ("환전영업자", "환전업무"),
    OTHER_FX_OPERATOR: ("기타전문외국환업무", "기타 전문외국환업무"),
    "REAL_ESTATE": ("부동산", "임차권", "부동산취득"),
    "FDI": ("해외직접투자", "직접투자", "현지법인"),
    # 해외지사(해외지점·해외사무소)는 외국환거래규정 제9장 제2절(제9-17조~)로 해외직접투자 신고와 다르다.
    "BRANCH": ("해외지사", "해외지점", "해외사무소"),
    "STUDY_ABROAD": ("해외유학", "해외유학생", "유학경비", "재학증명"),
    "TRAVEL": ("해외여행", "여행경비", "해외체재자"),
    "TRADE": ("중계무역", "수출입대금", "수입대금", "수출대금", "물품대금"),
    "SERVICE": ("용역대가", "용역계약", "컨설팅", "통번역료", "자문수수료"),
    "IP_ROYALTY": ("저작권", "지식재산권", "사용권", "라이선스", "로열티"),
    "FINANCE_COST": ("차입이자", "이자지급", "보증수수료", "금융비용", "환가료"),
    "INVESTMENT_INCOME": ("배당금", "투자수익", "이자수취"),
    "SECURITIES": ("증권발행", "유가증권", "증권을 발행"),
    "LOAN": ("금전대차", "금전의 대차", "대여", "차입"),
    "PERSONAL_TRANSFER": ("위자료", "양육비", "개인간", "가족 생활비", "해외이주", "재외동포", "증여", "상속"),
    "WAGE": ("근로자 급여", "급여송금", "임금", "프리랜서", "근로계약"),
    PAYMENT_INSTRUMENT: ("지급수단", "휴대수출", "휴대수입", "수출입하고자"),
    PAYMENT_GENERAL: ("지급등의 절차", "지급등의 사유와 금액을 입증", "지급등의 증빙서류"),
}

_SPECIALIZED = set(_DOMAIN_PATTERNS) - {PAYMENT_GENERAL}


@dataclass(frozen=True)
class QueryScope:
    domains: frozenset[str]
    operator_requested: bool
    payment_instrument_requested: bool


@dataclass(frozen=True)
class ArticleScope:
    primary_domain: str
    domains: frozenset[str]
    operator_only: bool
    payment_instrument: bool


@dataclass(frozen=True)
class ScopeDecision:
    accepted: bool
    bonus: float = 0.0


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", str(value or ""))


def infer_query_scope(*, regulation_tags: list[str] | None, query_text: str,
                      focus_terms: list[str] | None = None,
                      action_terms: list[str] | None = None) -> QueryScope:
    tags = {str(tag or "").strip().upper() for tag in regulation_tags or []}
    domains = {_TAG_TO_DOMAIN[tag] for tag in tags if tag in _TAG_TO_DOMAIN}
    joined = _compact(" ".join([query_text, *(focus_terms or []), *(action_terms or [])]))
    if not domains:
        for domain, patterns in _DOMAIN_PATTERNS.items():
            if any(_compact(pattern) in joined for pattern in patterns):
                domains.add(domain)
    return QueryScope(
        domains=frozenset(domains),
        operator_requested=bool(domains & _OPERATOR_DOMAINS),
        payment_instrument_requested=(PAYMENT_INSTRUMENT in domains or any(
            cue in joined for cue in ("지급수단", "휴대수출", "휴대수입", "현금반출")
        )),
    )


def classify_article_scope(*, text: str, title: str = "", chapter: str = "",
                           section: str = "") -> ArticleScope:
    body = _compact(text)
    header = _compact(" ".join((section, title, str(text or "")[:180])))
    # 장 제목(예: "제9장 직접투자 및 부동산 취득")은 장 전체를 아우르는 이름이라 절·조 제목보다 약하게 본다.
    # 같은 무게로 보면 해외지사 절(제9-18조)이 장 제목의 "부동산 취득" 때문에 부동산으로 분류된다.
    chapter_header = _compact(chapter)
    scores: dict[str, int] = {}
    for domain, patterns in _DOMAIN_PATTERNS.items():
        score = sum(min(5, body.count(_compact(pattern))) for pattern in patterns)
        score += sum(4 for pattern in patterns if _compact(pattern) in header)
        score += sum(1 for pattern in patterns if _compact(pattern) in chapter_header)
        if score:
            scores[domain] = score
    for domain in _OPERATOR_DOMAINS:
        if domain in scores and any(cue in header for cue in ("등록", "업무", "영위", "변경", "폐지")):
            scores[domain] += 8
    primary = max(scores, key=scores.get) if scores else UNKNOWN
    domains = {primary} if primary != UNKNOWN else set()
    # 제4-5조제2항처럼 해외체재자와 해외유학생을 함께 정한 조문은 두 영역 모두에 해당한다.
    if primary == "TRAVEL" and "해외유학생" in body:
        domains.add("STUDY_ABROAD")
    if primary == "STUDY_ABROAD" and "해외체재자" in body:
        domains.add("TRAVEL")
    return ArticleScope(primary, frozenset(domains), primary in _OPERATOR_DOMAINS,
                        primary == PAYMENT_INSTRUMENT)


def assess_scope(query: QueryScope, article: ArticleScope) -> ScopeDecision:
    if article.operator_only and not query.operator_requested:
        return ScopeDecision(False)
    if article.payment_instrument and not query.payment_instrument_requested:
        return ScopeDecision(False)
    if not query.domains:
        return ScopeDecision(True)
    if article.primary_domain == PAYMENT_GENERAL:
        return ScopeDecision(True, -0.03)
    if article.primary_domain == UNKNOWN:
        return ScopeDecision(False)
    if article.domains & query.domains:
        return ScopeDecision(True, 0.22 if article.primary_domain in query.domains else 0.12)
    if article.primary_domain in _SPECIALIZED:
        return ScopeDecision(False)
    return ScopeDecision(True)


def derive_regulation_tags(*, text: str, title: str = "", chapter: str = "",
                           section: str = "") -> list[str]:
    scope = classify_article_scope(text=text, title=title, chapter=chapter, section=section)
    return sorted(domain for domain in scope.domains if domain != UNKNOWN)
