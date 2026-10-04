"""ver04 평가용 구조화 법령 선별기.

이 모듈은 사유코드나 조문 번호를 정답표처럼 연결하지 않는다. 사유코드 설명과
선택적인 거래 사실에서 거래 목적ㆍ주체ㆍ대상ㆍ행위ㆍ자산/권리ㆍ법적 절차를
추출하고, 같은 방법으로 법령 조문을 구조화한 뒤 항목별 일치도와 모순을
검증한다. 고객 제출서류 질문에서는 ``고객 -> 은행/관계기관`` 의무와
``은행 -> 감독기관`` 보고의무를 별도로 분류한다.

Gold/정답 파일은 이 모듈에서 import하거나 읽지 않는다. 따라서 평가 정답이
검색 결과에 유입되지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from schemas.analysis import RegulationMatch


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def _normal(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def _contains(text: str, phrase: str) -> bool:
    return _compact(phrase) in _compact(text)


def _extract_signals(text: str, vocabulary: Mapping[str, Sequence[str]]) -> frozenset[str]:
    compact = _compact(text)
    return frozenset(
        label
        for label, patterns in vocabulary.items()
        if any(_compact(pattern) in compact for pattern in patterns)
    )


DOMAIN_PATTERNS: dict[str, tuple[str, ...]] = {
    "general_payment": ("지급등의절차", "지급등절차예외", "지급등의사유와금액", "지급증빙"),
    "securities": ("증권", "주식", "채권", "펀드", "etf", "공모주", "ipo"),
    "derivatives": ("파생상품", "선물", "옵션", "증거금"),
    "loan": ("금전대차", "금전의대차", "차입", "대여", "대출", "신디케이트론", "공동대출"),
    "guarantee": ("채무보증", "보증채무", "보증계약", "담보제공", "대지급"),
    "deposit_trust": ("외화예금", "예금거래", "외화신탁", "신탁거래", "예치"),
    "fdi": ("해외직접투자", "직접투자", "현지법인", "합작투자", "지분인수", "m&a"),
    "real_estate": ("부동산", "주택", "임차권", "보증금", "임대차"),
    "branch": ("해외지사", "해외지점", "해외사무소", "영업소"),
    "study": ("유학", "유학생", "등록금", "학비", "재학증명"),
    "travel": ("여행", "체재", "출장", "여행경비"),
    "trade": (
        "무역", "물품대금", "물품수입", "물품수출", "수입대금", "수출대금",
        "중계무역", "위탁가공", "재수출", "재수입", "선적",
    ),
    "payment_instrument": (
        "지급수단등", "지급수단의수출입", "대외지급수단", "휴대수출", "휴대수입",
        "송금수표", "여행자수표",
    ),
    "service": ("용역", "컨설팅", "자문", "통번역", "수수료", "서비스"),
    "royalty": ("로열티", "라이선스", "저작권", "지식재산권", "사용권"),
    "investment_income": ("배당", "투자수익", "이자수취"),
    "finance_cost": ("이자지급", "차입이자", "보증수수료", "금융비용"),
    "personal": ("생활비", "양육비", "위자료", "증여", "상속", "기부", "경조사"),
    "migration": ("해외이주", "이주비", "이민", "재외동포", "국내재산반출"),
    "wage": ("급여", "임금", "근로", "프리랜서"),
    "insurance": ("보험", "보험료"),
    "medical": ("의료", "치료", "병원비"),
}

OBJECT_PATTERNS: dict[str, tuple[str, ...]] = {
    "security": ("증권", "유가증권", "외화증권", "해외증권"),
    "stock": ("주식", "상장주식", "비상장주식", "공모주", "지분"),
    "bond": ("채권", "사채"),
    "fund": ("펀드", "집합투자증권", "etf"),
    "derivative": ("파생상품", "선물", "옵션"),
    "margin": ("증거금", "선급수수료", "옵션프레미엄"),
    "loan": ("차입금", "대여금", "대출금", "금전대차", "신디케이트론", "공동대출"),
    "guarantee": ("채무보증", "보증채무", "보증계약", "담보"),
    "real_estate": ("부동산", "주택", "토지", "임차권", "보증금"),
    "goods": ("물품", "수출대금", "수입대금"),
    "service": ("용역", "컨설팅", "자문", "통번역"),
    "royalty": ("로열티", "라이선스", "저작권", "지식재산권"),
    "tuition": ("등록금", "학비", "유학비"),
    "living_expense": ("생활비", "양육비", "체재비"),
    "migration_fund": ("해외이주비", "이주비", "정착지원금"),
    "gift": ("증여", "기부", "경조사"),
    "inheritance": ("상속", "유증"),
    "wage": ("급여", "임금", "보수"),
    "insurance_premium": ("보험료",),
    "medical_expense": ("의료비", "치료비", "병원비"),
}

PARTY_PATTERNS: dict[str, tuple[str, ...]] = {
    "resident": ("거주자", "국내법인", "국내기업", "국민인"),
    "nonresident": ("비거주자", "외국법인", "외국기업", "해외법인"),
    "individual": ("개인", "유학생", "여행자", "체재자", "근로자", "자녀", "가족"),
    "corporation": ("법인", "기업", "회사", "현지법인"),
    "financial_institution": ("금융기관", "은행", "투자매매업자", "투자중개업자"),
    "student": ("유학생", "학생", "자녀유학"),
    "migrant": ("해외이주자", "재외동포", "이민"),
}

ACTION_PATTERNS: dict[str, tuple[str, ...]] = {
    # "투자"는 증권ㆍ직접투자 등 거래영역을 뜻하는 포괄어라서 취득으로
    # 단정하지 않는다. 행위 판정에는 취득ㆍ매입ㆍ청약 등 구체 동사만 쓴다.
    "acquire": ("취득", "매입", "매수", "구매", "청약", "지분인수"),
    "issue": ("발행", "모집"),
    "sell": ("매각", "매도", "처분"),
    "recover": ("회수", "수령", "추심"),
    "borrow": ("차입", "자금도입", "차주", "신디케이트론참여", "공동대출"),
    "lend": ("대여", "대출", "대주"),
    "repay": ("상환", "변제"),
    "guarantee": ("보증", "담보제공", "대지급", "보증이행"),
    "establish": ("설립", "설치", "신설"),
    "operate": ("운영", "유지", "관리"),
    "liquidate": ("청산", "폐쇄", "철수"),
    "pay": ("지급", "송금", "납부"),
    "receive": ("수취", "수령", "회수", "입금"),
    "rent": ("임차", "임대"),
    "donate": ("증여", "기부"),
    "inherit": ("상속", "유증"),
    "report": ("신고", "보고"),
    "submit": ("제출", "첨부"),
}

PROCEDURE_PATTERNS: dict[str, tuple[str, ...]] = {
    "report": ("신고", "보고"),
    "approval": ("허가", "승인", "신고수리"),
    "submission": ("제출", "첨부", "구비서류", "증빙서류", "입증서류"),
    "bank_channel": ("외국환은행을통하여", "지정거래외국환은행", "외국환은행의장에게"),
    "exemption": ("신고를요하지아니", "신고등을요하지아니", "제외"),
    "post_management": ("사후관리", "사후보고", "변경보고", "청산보고"),
}

# 서로 다른 거래 단계를 같은 의미로 보지 않기 위한 대칭 충돌 집합이다.
ACTION_CONFLICTS: dict[str, frozenset[str]] = {
    "acquire": frozenset({"issue", "sell", "liquidate"}),
    "issue": frozenset({"acquire", "sell"}),
    "sell": frozenset({"acquire", "issue", "establish"}),
    "recover": frozenset({"acquire", "establish"}),
    "borrow": frozenset({"lend"}),
    "lend": frozenset({"borrow"}),
    "repay": frozenset({"borrow", "lend"}),
    "establish": frozenset({"liquidate", "sell"}),
    "liquidate": frozenset({"establish", "acquire"}),
    "pay": frozenset({"receive"}),
    "receive": frozenset({"pay"}),
}

DOCUMENT_CUES = (
    "다음 각 호의 서류", "다음 각호의 서류", "서류를 첨부", "첨부하여 제출",
    "신고서", "신청서", "증빙서류", "입증서류", "구비서류", "별지 제",
)

CUSTOMER_ACTOR_RE = re.compile(
    r"(?:거주자|비거주자|신고인|신청인|지급인|송금인|투자자|취득자|양수인|"
    r"양도인|해외여행자|해외유학생|해외체재자|수출자|수입자|보증하고자\s*하는\s*자)"
    r"(?:은|는|이|가)|(?:하고자\s*하는|하려는|신고하는|신청하는)\s*자(?:는|가)"
)
INSTITUTION_ACTOR_RE = re.compile(
    r"(?:외국환은행(?:의\s*장)?|지정거래외국환은행(?:의\s*장)?|한국은행(?:총재)?|"
    r"한국수출입은행(?:의\s*장)?|기획재정부장관|재정경제부장관|금융위원회|"
    r"금융감독원장|국세청장|관세청장|은행장)(?:은|는|이|가)"
)
BANK_RECIPIENT_RE = re.compile(
    r"(?:지정거래)?외국환은행(?:의\s*장)?에게|(?:지정거래)?외국환은행을\s*경유"
)
AUTHORITY_RECIPIENT_RE = re.compile(
    r"(?:한국은행총재|기획재정부장관|재정경제부장관|금융위원회|금융감독원장|"
    r"국세청장|관세청장)에게"
)
OBLIGATION_RE = re.compile(r"신고|보고|제출|첨부|신청")
TITLE_RE = re.compile(r"제\s*\d+(?:-\d+)?\s*조(?:의\s*\d+)?\s*\(([^)]+)\)")


@dataclass(frozen=True)
class TransactionProfile:
    source_text: str
    primary_domain: str = "unknown"
    domains: frozenset[str] = frozenset()
    parties: frozenset[str] = frozenset()
    objects: frozenset[str] = frozenset()
    actions: frozenset[str] = frozenset()
    procedures: frozenset[str] = frozenset()
    direction: str = "unknown"
    actor_residency: str = "unknown"
    transaction_class: str = "unknown"
    requester_intent: str = "customer_documents"

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        for key in ("domains", "parties", "objects", "actions", "procedures"):
            result[key] = sorted(result[key])
        return result


@dataclass(frozen=True)
class ArticleProfile:
    title: str
    primary_domain: str
    primary_actions: frozenset[str]
    actor_residency: str
    domains: frozenset[str]
    parties: frozenset[str]
    objects: frozenset[str]
    actions: frozenset[str]
    procedures: frozenset[str]
    relations: frozenset[str]
    has_document_evidence: bool
    role: str


@dataclass(frozen=True)
class ScoreBreakdown:
    semantic: float
    purpose: float
    party: float
    object_asset: float
    action: float
    legal_procedure: float
    actor_recipient: float
    document_evidence: float
    specificity: float
    directness: float
    conflict_penalty: float
    institution_penalty: float
    final_score: float
    matched: dict[str, list[str]] = field(default_factory=dict)
    conflicts: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RankedArticle:
    law_name: str
    article: str | None
    content: str
    file_name: str
    score: float
    source_role: str = "regulation_article"
    source_url: str | None = None
    parent_id: str = ""
    semantic_similarity: float = 0.0
    primary_domain: str = "unknown"
    role: str = "supplemental"
    relations: tuple[str, ...] = ()
    breakdown: ScoreBreakdown | None = None

    def as_regulation_match(self) -> RegulationMatch:
        return RegulationMatch(
            law_name=self.law_name,
            article=self.article,
            content=self.content,
            file_name=self.file_name,
            score=self.score,
            source_role=self.source_role,
            source_url=self.source_url,
        )


def build_transaction_profile(
    *,
    reason_name: str,
    category: str = "",
    description: str = "",
    keywords: Sequence[str] | None = None,
    transaction_facts: str = "",
    requester_intent: str = "customer_documents",
) -> TransactionProfile:
    """사유코드 의미와 선택적인 거래 사실을 구조화한다.

    거래 사실이 제공되면 사유코드의 모호한 표현보다 구체적 사실이 같은
    signal을 보강한다. 제공되지 않은 요소는 빈 집합으로 남겨 중립 처리한다.
    """

    source = " ".join(
        part for part in (reason_name, category, description, " ".join(keywords or ()), transaction_facts)
        if part
    )
    compact = _compact(source)
    category_compact = _compact(category)
    if "자본거래" in category_compact:
        transaction_class = "capital"
    elif "경상거래" in category_compact:
        transaction_class = "current"
    else:
        transaction_class = "other"
    domains = set(_extract_signals(source, DOMAIN_PATTERNS))
    action_source = " ".join(part for part in (reason_name, transaction_facts) if part)
    actions = set(_extract_signals(action_source, ACTION_PATTERNS))

    # 사유코드의 '해외 ... 투자'는 고객의 투자 진입/취득 의도로 해석한다.
    # 반면 조문 프로필의 '투자대상' 같은 제목은 ACTION_PATTERNS에서 투자라는
    # 단어를 제외했으므로 취득 조문으로 단정되지 않는다.
    if "투자" in _compact(action_source) or "청약" in _compact(action_source):
        actions.add("acquire")
    if "신디케이트론" in compact or "공동대출" in compact:
        # 사유명만으로 대주/차주가 불명확하면 양쪽을 확정하지 않는다. 다만
        # 사용자가 거래 사실에 차입/차주를 주면 borrow만 남는다.
        facts = _compact(transaction_facts)
        if any(token in facts for token in ("차입", "차주", "빌리")):
            actions.discard("lend")
            actions.add("borrow")
        elif any(token in facts for token in ("대여", "대주", "빌려주")):
            actions.discard("borrow")
            actions.add("lend")
    direction = "unknown"
    if any(token in compact for token in ("회수", "수취", "수령", "국내로송금", "국내반입")):
        direction = "inbound"
    elif any(token in compact for token in ("해외송금", "해외로", "지급", "납부", "반출")):
        direction = "outbound"
    if transaction_class == "current":
        domains.add("general_payment")
    elif transaction_class == "other" and (
        direction != "unknown" or bool(actions & {"pay", "receive"})
    ):
        domains.add("general_payment")

    actor_residency = "unknown"
    facts_compact = _compact(transaction_facts)
    if re.search(r"비거주자(?:인|가|는|의)", facts_compact):
        actor_residency = "nonresident"
    if re.search(r"거주자(?:인|가|는|의)", facts_compact) and not re.search(
        r"비거주자(?:인|가|는|의)", facts_compact
    ):
        actor_residency = "resident"
    if actor_residency == "unknown":
        if re.search(r"^비거주자의.*거주자에대한", compact):
            actor_residency = "nonresident"
        elif re.search(r"^거주자의.*비거주자에대한", compact):
            actor_residency = "resident"
        elif "해외" in compact and (
            bool(actions & {"acquire", "sell", "recover", "receive"})
            or direction == "outbound"
            or bool(domains & {"fdi", "branch", "real_estate"})
        ):
            # 국내 은행의 해외송금 사유에서 해외 자산 취득·설립·지급의 행위자는
            # 통상 국내 거주자다. 반대 사실이 제공되면 위 명시 사실이 우선한다.
            actor_residency = "resident"

    return TransactionProfile(
        source_text=source,
        primary_domain=_dominant_domain(
            title=f"{reason_name} {transaction_facts}",
            section="",
            chapter="",
            text=source,
        ),
        domains=frozenset(domains),
        parties=_extract_signals(source, PARTY_PATTERNS),
        objects=_extract_signals(source, OBJECT_PATTERNS),
        actions=frozenset(actions),
        procedures=_extract_signals(source, PROCEDURE_PATTERNS),
        direction=direction,
        actor_residency=actor_residency,
        transaction_class=transaction_class,
        requester_intent=requester_intent,
    )


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?다])\s+|[\n]+", text or "") if part.strip()]


def _lead_text(text: str) -> str:
    without_heading = re.sub(
        r"^\s*제\s*\d+(?:-\d+)?\s*조(?:의\s*\d+)?\s*\([^)]*\)\s*",
        "",
        text or "",
        count=1,
    )
    parts = _sentences(without_heading)
    return parts[0] if parts else without_heading[:300]


def _extract_relations(text: str) -> frozenset[str]:
    relations: set[str] = set()
    for sentence in _sentences(text):
        if not OBLIGATION_RE.search(sentence):
            continue
        customer = bool(CUSTOMER_ACTOR_RE.search(sentence))
        institution = bool(INSTITUTION_ACTOR_RE.search(sentence))
        bank_recipient = bool(BANK_RECIPIENT_RE.search(sentence))
        authority_recipient = bool(AUTHORITY_RECIPIENT_RE.search(sentence))
        if customer and bank_recipient:
            relations.add("customer_to_bank")
        if customer and authority_recipient:
            relations.add("customer_to_authority")
        if institution and authority_recipient:
            relations.add("institution_to_authority")
        if customer and not (bank_recipient or authority_recipient):
            relations.add("customer_obligation")
        if institution and not authority_recipient:
            relations.add("institution_obligation")
    return frozenset(relations)


def _dominant_domain(*, title: str, section: str, chapter: str, text: str) -> str:
    """조문의 주된 거래영역을 제목 우선, 본문 빈도 차순으로 찾는다."""

    if "지급등" in _compact(title):
        return "general_payment"
    for structural in (title, section):
        signals = _extract_signals(structural, DOMAIN_PATTERNS)
        specialized = sorted(signals - {"general_payment"})
        if specialized:
            return specialized[0]
        if "general_payment" in signals:
            return "general_payment"
    lead = _lead_text(text)
    lead_signals = sorted(_extract_signals(lead, DOMAIN_PATTERNS) - {"general_payment"})
    if len(lead_signals) == 1:
        return lead_signals[0]
    if len(lead_signals) > 1:
        compact_lead = _compact(lead)
        earliest: list[tuple[int, str]] = []
        for domain in lead_signals:
            positions = [
                compact_lead.find(_compact(pattern))
                for pattern in DOMAIN_PATTERNS[domain]
                if compact_lead.find(_compact(pattern)) >= 0
            ]
            if positions:
                earliest.append((min(positions), domain))
        if earliest:
            return min(earliest)[1]
    compact = _compact(text)
    scores: dict[str, int] = {}
    for domain, patterns in DOMAIN_PATTERNS.items():
        score = sum(min(6, compact.count(_compact(pattern))) for pattern in patterns)
        if score:
            scores[domain] = score
    if scores:
        return max(scores, key=lambda name: scores[name])
    chapter_signals = _extract_signals(chapter, DOMAIN_PATTERNS)
    return sorted(chapter_signals)[0] if chapter_signals else "unknown"


def build_article_profile(text: str, *, title: str = "", chapter: str = "", section: str = "") -> ArticleProfile:
    combined = " ".join(part for part in (title, section, chapter, text) if part)
    title_match = TITLE_RE.search(text or "")
    resolved_title = title or (title_match.group(1).strip() if title_match else "")
    lead = _lead_text(text)
    relations = _extract_relations(text)
    compact = _compact(text)
    has_documents = any(_compact(cue) in compact for cue in DOCUMENT_CUES)
    domains = set(_extract_signals(combined, DOMAIN_PATTERNS))
    if "지급등" in _compact(resolved_title):
        domains.add("general_payment")
    objects = _extract_signals(combined, OBJECT_PATTERNS)
    actions = _extract_signals(combined, ACTION_PATTERNS)
    procedures = _extract_signals(combined, PROCEDURE_PATTERNS)
    title_compact = _compact(resolved_title)
    lead_compact = _compact(f"{resolved_title} {lead}")
    if "비거주자" in title_compact or re.search(
        r"비거주자(?:가|는|의|또는|및)", lead_compact
    ):
        actor_residency = "nonresident"
    elif re.search(r"(?<!비)거주자(?:가|는|의)", lead_compact):
        actor_residency = "resident"
    else:
        actor_residency = "unknown"

    if "institution_to_authority" in relations and not relations.intersection(
        {"customer_to_bank", "customer_to_authority", "customer_obligation"}
    ):
        role = "bank_reporting"
    elif "general_payment" in domains:
        role = "general_payment"
    elif has_documents and relations.intersection(
        {"customer_to_bank", "customer_to_authority", "customer_obligation"}
    ):
        role = "customer_document"
    elif domains or objects or actions:
        role = "core_transaction"
    else:
        role = "supplemental"

    return ArticleProfile(
        title=resolved_title,
        primary_domain=_dominant_domain(
            title=resolved_title,
            section=section,
            chapter=chapter,
            text=text,
        ),
        primary_actions=(
            frozenset(
                _extract_signals(resolved_title, ACTION_PATTERNS) - {"report", "submit"}
            )
            or frozenset(_extract_signals(lead, ACTION_PATTERNS) - {"report", "submit"})
        ),
        actor_residency=actor_residency,
        domains=frozenset(domains),
        parties=_extract_signals(combined, PARTY_PATTERNS),
        objects=objects,
        actions=actions,
        procedures=procedures,
        relations=relations,
        has_document_evidence=has_documents,
        role=role,
    )


def _overlap(query: frozenset[str], article: frozenset[str]) -> tuple[float, list[str]]:
    if not query:
        return 0.0, []
    matched = sorted(query & article)
    return len(matched) / len(query), matched


def _action_score(
    query: frozenset[str],
    article: frozenset[str],
    primary_actions: frozenset[str],
) -> tuple[float, list[str], list[str]]:
    if not query:
        return 0.0, [], []
    matched = sorted(query & article)
    primary_matched = sorted(query & primary_actions)
    conflicts: set[str] = set()
    # 본문에는 예외ㆍ요건ㆍ참조거래가 함께 등장하므로, 본문 어딘가의 반대
    # 동사만으로 조문 전체를 충돌로 보지 않는다. 충돌은 제목/첫 의무문에서
    # 확인된 조문의 주된 행위에 대해서만 판정한다.
    conflict_source = primary_actions
    for action in query:
        conflicts.update(ACTION_CONFLICTS.get(action, frozenset()) & conflict_source)
    if primary_matched:
        score = len(primary_matched) / len(query)
    elif matched:
        score = (len(matched) / len(query)) * 0.45
    else:
        score = 0.0
    return score, matched, sorted(conflicts)


def _relation_score(profile: TransactionProfile, article: ArticleProfile) -> tuple[float, float]:
    if profile.requester_intent != "customer_documents":
        return 0.0, 0.0
    customer_relations = {"customer_to_bank", "customer_to_authority", "customer_obligation"}
    if article.relations & customer_relations:
        return 1.0, 0.0
    if "institution_to_authority" in article.relations:
        return 0.0, 1.0
    return 0.0, 0.0


def score_article(
    query: TransactionProfile,
    article: ArticleProfile,
    *,
    semantic_similarity: float,
    text: str,
) -> ScoreBreakdown:
    """항목별 검증 점수를 계산한다.

    빈 query 항목은 0점/0감점으로 둔다. 즉 확인되지 않은 사실을 임의로
    가정하지 않으며, 확인된 사실과 충돌할 때만 명시적으로 감점한다.
    """

    purpose_overlap, purpose_matches = _overlap(query.domains, article.domains)
    if not query.domains:
        purpose = 0.0
    elif (
        query.primary_domain != "unknown"
        and article.primary_domain == query.primary_domain
    ):
        purpose = 1.0
    elif article.primary_domain in query.domains:
        purpose = 0.65
    elif purpose_overlap:
        # 본문에서만 언급되는 영역은 보조근거이며 조문의 주된 적용영역과 같게
        # 취급하지 않는다.
        purpose = purpose_overlap * 0.55
    else:
        purpose = 0.0
    party, party_matches = _overlap(query.parties, article.parties)
    actor_mismatch = 0.0
    if query.actor_residency != "unknown" and article.actor_residency != "unknown":
        if query.actor_residency == article.actor_residency:
            party = max(party, 1.0)
            party_matches = sorted(set(party_matches) | {f"actor:{query.actor_residency}"})
        else:
            actor_mismatch = 0.26
    object_asset, object_matches = _overlap(query.objects, article.objects)
    action, action_matches, conflicts = _action_score(
        query.actions, article.actions, article.primary_actions
    )
    legal_procedure, procedure_matches = _overlap(query.procedures, article.procedures)
    actor_recipient, institution_only = _relation_score(query, article)
    document_evidence = 1.0 if article.has_document_evidence else 0.0

    title_signals = build_article_profile(article.title) if article.title else None
    title_hits = 0
    if title_signals:
        title_hits += len(query.domains & title_signals.domains)
        title_hits += len(query.objects & title_signals.objects)
        title_hits += len(query.actions & title_signals.actions)
    specificity = min(1.0, title_hits / 2.0)
    if article.role == "general_payment":
        directness = 1.0 if query.transaction_class in {"current", "other"} else 0.30
    elif article.primary_domain in query.domains:
        if query.transaction_class == "capital":
            directness = 0.85 if article.role == "core_transaction" else 0.80
        else:
            directness = 0.75 if article.role == "customer_document" else 0.25
    else:
        directness = 0.0

    # 일반 지급조문은 폭넓은 허용 근거로 남기되, 구체 거래영역이 확인된 경우
    # 그 거래를 직접 규정한 조문보다 앞서지 않도록 한다.
    generic_penalty = 0.0
    if article.role == "general_payment" and (query.domains - {"general_payment"}):
        generic_penalty = 0.08

    specialized_query = query.domains - {"general_payment"}
    domain_mismatch = (
        0.24
        if specialized_query
        and article.primary_domain not in {"unknown", "general_payment"}
        and article.primary_domain not in specialized_query
        else 0.0
    )
    # 예외ㆍ면제 조문은 실제 예외 조건(소액, 면제, 예외 등)이 입력에 확인된
    # 경우에만 기본 제출절차보다 앞선다.
    procedure_mismatch = (
        0.14
        if article.role == "general_payment"
        and "exemption" in article.procedures
        and "exemption" not in query.procedures
        else 0.0
    )
    conflict_penalty = min(
        0.56,
        len(conflicts) * 0.21
        + generic_penalty
        + domain_mismatch
        + actor_mismatch
        + procedure_mismatch,
    )
    institution_penalty = 0.34 * institution_only
    final = (
        max(0.0, min(1.0, semantic_similarity)) * 0.20
        + purpose * 0.16
        + party * 0.07
        + object_asset * 0.12
        + action * 0.12
        + legal_procedure * 0.03
        + actor_recipient * 0.05
        + document_evidence * 0.02
        + specificity * 0.07
        + directness * 0.22
        - conflict_penalty
        - institution_penalty
    )
    # 0~1은 확률이 아니라 순위 점수이지만 CSV 가독성을 위해 범위를 제한한다.
    final = max(0.0, min(1.0, final))
    return ScoreBreakdown(
        semantic=round(semantic_similarity, 6),
        purpose=round(purpose, 6),
        party=round(party, 6),
        object_asset=round(object_asset, 6),
        action=round(action, 6),
        legal_procedure=round(legal_procedure, 6),
        actor_recipient=round(actor_recipient, 6),
        document_evidence=round(document_evidence, 6),
        specificity=round(specificity, 6),
        directness=round(directness, 6),
        conflict_penalty=round(conflict_penalty, 6),
        institution_penalty=round(institution_penalty, 6),
        final_score=round(final, 6),
        matched={
            "purpose": purpose_matches,
            "party": party_matches,
            "object_asset": object_matches,
            "action": action_matches,
            "legal_procedure": procedure_matches,
        },
        conflicts=conflicts,
    )


def _candidate_value(candidate: Any, name: str, default: Any = "") -> Any:
    if isinstance(candidate, Mapping):
        return candidate.get(name, default)
    return getattr(candidate, name, default)


def rerank_candidates(
    query: TransactionProfile,
    candidates: Iterable[Any],
    *,
    top_k: int = 5,
) -> list[RankedArticle]:
    """벡터 후보와 구조 후보를 합쳐 구조화 점수로 재정렬한다."""

    deduped: dict[tuple[str, str], RankedArticle] = {}
    for candidate in candidates:
        source_role = str(_candidate_value(candidate, "source_role", "regulation_article") or "regulation_article")
        if source_role not in {"regulation_article", "sample"}:
            continue
        law_name = str(_candidate_value(candidate, "law_name", ""))
        article_number = str(_candidate_value(candidate, "article", "") or "")
        content = str(_candidate_value(candidate, "content", ""))
        if not content:
            continue
        semantic = float(
            _candidate_value(
                candidate,
                "semantic_similarity",
                _candidate_value(candidate, "similarity", _candidate_value(candidate, "score", 0.0)),
            )
            or 0.0
        )
        title = str(_candidate_value(candidate, "title", ""))
        chapter = str(_candidate_value(candidate, "chapter", ""))
        section = str(_candidate_value(candidate, "section", ""))
        article_profile = build_article_profile(content, title=title, chapter=chapter, section=section)
        breakdown = score_article(
            query,
            article_profile,
            semantic_similarity=semantic,
            text=content,
        )
        ranked = RankedArticle(
            law_name=law_name,
            article=article_number or None,
            content=content,
            file_name=str(_candidate_value(candidate, "file_name", "")),
            score=breakdown.final_score,
            source_role=source_role,
            source_url=str(_candidate_value(candidate, "source_url", "") or "") or None,
            parent_id=str(_candidate_value(candidate, "parent_id", "")),
            semantic_similarity=semantic,
            primary_domain=article_profile.primary_domain,
            role=article_profile.role,
            relations=tuple(sorted(article_profile.relations)),
            breakdown=breakdown,
        )
        key = (_compact(law_name), _compact(article_number) or _compact(content[:80]))
        previous = deduped.get(key)
        if previous is None or ranked.score > previous.score:
            deduped[key] = ranked

    ranked_all = sorted(
        deduped.values(),
        key=lambda item: (
            item.score,
            item.semantic_similarity,
            1 if item.role == "core_transaction" else 0,
        ),
        reverse=True,
    )
    return ranked_all[:top_k]


def parent_candidates(parents: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Retriever Parent 저장소를 selector 입력 형식으로 변환한다.

    원문은 수백 조 수준이므로 평가에서는 전체 Parent를 구조 후보로 사용한다.
    임베딩 Top-K 밖의 직접 조문도 이 단계에서 회수될 수 있다.
    """

    result: list[dict[str, Any]] = []
    for parent_id, parent in parents.items():
        role = str(parent.get("source_role") or "regulation_article")
        if role not in {"regulation_article", "sample"}:
            continue
        result.append(
            {
                "parent_id": parent_id,
                "law_name": parent.get("law_name") or "",
                "article": parent.get("article") or "",
                "content": parent.get("content") or "",
                "file_name": parent.get("file_name") or "",
                "source_role": role,
                "source_url": parent.get("source_url") or "",
                "chapter": parent.get("chapter") or "",
                "section": parent.get("section") or "",
                "semantic_similarity": 0.0,
            }
        )
    return result


def merge_vector_scores(
    parents: list[dict[str, Any]], vector_candidates: Iterable[Any]
) -> list[dict[str, Any]]:
    """Parent 전체 후보에 벡터 검색 유사도를 결합한다."""

    vector_scores: dict[str, float] = {}
    pair_scores: dict[tuple[str, str], float] = {}
    for candidate in vector_candidates:
        # Retriever.semantic_parent_candidates는 ``semantic_similarity``로 넘긴다
        # (예전 키 ``similarity``도 받는다). 키가 어긋나면 의미 유사도가 항상 0이 된다.
        score = float(
            _candidate_value(candidate, "semantic_similarity", None)
            or _candidate_value(candidate, "similarity", 0.0)
            or 0.0
        )
        parent_id = str(_candidate_value(candidate, "parent_id", ""))
        if parent_id:
            vector_scores[parent_id] = max(score, vector_scores.get(parent_id, 0.0))
        pair = (
            _compact(str(_candidate_value(candidate, "law_name", ""))),
            _compact(str(_candidate_value(candidate, "article", ""))),
        )
        pair_scores[pair] = max(score, pair_scores.get(pair, 0.0))
    merged: list[dict[str, Any]] = []
    for parent in parents:
        row = dict(parent)
        pair = (_compact(str(row.get("law_name") or "")), _compact(str(row.get("article") or "")))
        row["semantic_similarity"] = max(
            vector_scores.get(str(row.get("parent_id") or ""), 0.0),
            pair_scores.get(pair, 0.0),
        )
        merged.append(row)
    return merged

