"""사유코드 Embedding 기반 Vector Search (섹션 12~14).

임의의 숫자 가중치를 조합한 점수식을 사용하지 않는다. Embedding 코사인
유사도만으로 Top-K 후보를 뽑아 은행원에게 보여주고, 최종 채택은 은행원이
판단한다.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path

import chromadb
from sqlalchemy import select

from config.settings import get_settings
from database.connection import get_session
from database.models import ReasonCode as ReasonCodeORM
from rag.form_resolver import FormResolver
from rag.legal_scope import assess_scope, classify_article_scope, infer_query_scope
from schemas.analysis import RegulationMatch, RequiredDocumentItem, RequiredDocumentsResult
from schemas.reason_code import ReasonCode, ReasonCodeCandidate
from services.embedding_client import EmbeddingClient
from utils.logging import get_logger

logger = get_logger(__name__)


def _compact(text: str) -> str:
    """키워드 일치 비교용: 공백을 모두 지운다."""

    return re.sub(r"\s+", "", text)


def _index_text(rc: ReasonCodeORM) -> str:
    return f"{rc.name} {rc.description} {' '.join(rc.keywords)}"


def _index_signature(reason_codes: list[ReasonCodeORM]) -> str:
    """색인 대상(활성 사유코드의 코드와 색인 텍스트)이 바뀌었는지 비교하는 값."""

    rows = sorted(f"{rc.code}\t{_index_text(rc)}" for rc in reason_codes)
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()


def _load_active_reason_codes(session) -> list[ReasonCodeORM]:
    return list(
        session.execute(select(ReasonCodeORM).where(ReasonCodeORM.is_active.is_(True)))
        .scalars()
        .all()
    )

def _to_schema(rc: ReasonCodeORM) -> ReasonCode:
    return ReasonCode(
        code=rc.code,
        name=rc.name,
        category=rc.category,
        description=rc.description,
        keywords=rc.keywords,
        required_documents=rc.required_documents,
        regulation_tags=rc.regulation_tags,
        is_active=rc.is_active,
    )


class ReasonCodeMapper:
    """사유코드 Vector Search 인덱스 빌드/검색을 담당."""

    def __init__(self) -> None:
        settings = get_settings()
        self._embedder = EmbeddingClient()
        chroma_client = chromadb.PersistentClient(path=settings.chroma_persist_dir)
        self._collection = chroma_client.get_or_create_collection(
            name=f"reason_codes_{self._embedder.backend_name}",
            metadata={"hnsw:space": "cosine"},
        )
        # 인덱스를 만든 시점의 사유코드 목록 서명. 관리자 화면에서 사유코드를
        # 추가·수정·비활성화하거나 CSV를 다시 적재하면 서명이 달라지고, 다음
        # 검색 때 인덱스를 다시 만든다.
        self._signature_path = Path(settings.chroma_persist_dir) / (
            f"reason_codes_{self._embedder.backend_name}.signature"
        )

    @property
    def embedding_backend(self) -> str:
        """실제 사용 중인 임베딩 백엔드("ollama"/"hash").

        ``LLM_MODE=live`` 여도 Ollama 연결에 실패하면 ``EmbeddingClient``가
        조용히 경량 해시 임베딩으로 폴백한다(섹션 14 원칙). 화면에서 이
        값을 실제로 노출해, 사이드바의 "Live" 배지만 보고 검색 품질까지
        Live라고 오해하지 않도록 한다.
        """

        return self._embedder.backend_name

    def build_index(self, force: bool = False) -> int:
        """DB의 활성 사유코드를 임베딩하여 Vector DB에 색인한다."""

        if self._collection.count() > 0:
            if not force:
                logger.info("사유코드 인덱스가 이미 존재합니다 (force=True로 재생성 가능)")
                return self._collection.count()
            existing_ids = self._collection.get()["ids"]
            if existing_ids:
                self._collection.delete(ids=existing_ids)

        with get_session() as session:
            reason_codes = _load_active_reason_codes(session)
            if not reason_codes:
                logger.warning("색인할 사유코드가 없습니다. 먼저 database.seed를 실행하세요.")
                return 0

            texts = [_index_text(rc) for rc in reason_codes]
            ids = [rc.code for rc in reason_codes]
            metadatas = [{"code": rc.code} for rc in reason_codes]
            signature = _index_signature(reason_codes)
            embeddings = self._embedder.embed(texts)

        self._collection.add(ids=ids, embeddings=embeddings, documents=texts, metadatas=metadatas)
        self._write_signature(signature)
        logger.info(
            "사유코드 %d건 인덱싱 완료 (embedding backend=%s)", len(ids), self._embedder.backend_name
        )
        return len(ids)

    def _stored_signature(self) -> str:
        try:
            return self._signature_path.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _write_signature(self, signature: str) -> None:
        try:
            self._signature_path.parent.mkdir(parents=True, exist_ok=True)
            self._signature_path.write_text(signature, encoding="utf-8")
        except OSError:
            logger.warning("사유코드 인덱스 서명을 저장하지 못했습니다.", exc_info=True)

    def _refresh_if_stale(self) -> None:
        """DB의 활성 사유코드가 색인 당시와 다르면 인덱스를 다시 만든다."""

        with get_session() as session:
            signature = _index_signature(_load_active_reason_codes(session))
        if self._collection.count() == 0 or self._stored_signature() != signature:
            if self._collection.count() > 0:
                logger.info("사유코드 마스터가 바뀌어 사유코드 인덱스를 다시 만듭니다.")
            self.build_index(force=True)

    def search(self, query_text: str, top_k: int = 5) -> list[ReasonCodeCandidate]:
        """자연어 거래 문맥 텍스트로 사유코드 후보 Top-K를 검색한다."""

        self._refresh_if_stale()
        if self._collection.count() == 0:
            return []

        query_embedding = self._embedder.embed([query_text])[0]
        n_results = min(top_k, self._collection.count())
        result = self._collection.query(query_embeddings=[query_embedding], n_results=n_results)

        codes = result["ids"][0]
        distances = result["distances"][0]

        # "해외 법인 설립"과 키워드 "법인설립"처럼 띄어쓰기만 다른 경우도 일치로 본다.
        compact_query = _compact(query_text)
        candidates: list[ReasonCodeCandidate] = []
        with get_session() as session:
            for code, distance in zip(codes, distances):
                rc = session.execute(
                    select(ReasonCodeORM).where(
                        ReasonCodeORM.code == code, ReasonCodeORM.is_active.is_(True)
                    )
                ).scalar_one_or_none()
                if rc is None:
                    continue
                # cosine space 이므로 distance = 1 - cosine_similarity
                score = max(0.0, min(1.0, 1.0 - distance))
                matched_keywords = [kw for kw in rc.keywords if _compact(kw) and _compact(kw) in compact_query]
                candidates.append(
                    ReasonCodeCandidate(
                        reason_code=_to_schema(rc),
                        score=round(score, 4),
                        matched_keywords=matched_keywords,
                    )
                )
        return candidates


# ---------------------------------------------------------------------------
# 법령 RAG 원문 -> 필요서류 체크리스트
# ---------------------------------------------------------------------------

_DOCUMENT_NAME_CUES = (
    "신고서", "신청서", "계획서", "계약서", "확인서", "증명서", "허가서", "승인서",
    "보고서", "명세서", "내역서", "사본", "등본", "원본", "영수증", "증서", "재무제표",
    "정관", "회의록", "공증서", "번역문", "사업자등록증", "증빙서류", "입증서류", "서류",
)
_LIST_ITEM_RE = re.compile(r"^\s*(?:\d+\s*[.)]|[가-하]\s*[.)]|[①-⑳])\s*(.*)$")
_SUBMISSION_CUE_RE = re.compile(
    r"(?:다음\s*각\s*호(?:의\s*1)?의\s*(?:보고서\s*또는\s*)?서류|서류를\s*첨부|첨부하여\s*제출|"
    r"신고서.{0,100}제출|신청서.{0,100}제출|"
    r"별지\s*제[^\s]+\s*서식의.{0,120}?(?:작성|제출|신고)|"
    r"구비서류|증빙서류|입증서류|입증.{0,40}?서류|확인.{0,40}?서류)"
)
_PARTY_ACTOR_RE = re.compile(
    r"(?:거주자|비거주자|신고인|신청인|투자자|취득자|양수인|양도인|송금인|지급인|"
    r"해외여행자|해외유학생|해외체재자|수출자|수입자)"
    r"[은는이가]|(?:하고자\s*하는|하려는|신고하는|신청하는)\s*자[는가]"
)
_INSTITUTION_SUBJECT_RE = re.compile(
    r"(?:외국환은행(?:의\s*장)?|지정거래외국환은행(?:의\s*장)?|한국은행(?:총재)?|"
    r"한국수출입은행(?:의\s*장)?|기획재정부장관|재정경제부장관|금융위원회|"
    r"금융감독원장|국세청장|관세청장|은행장)[은는이가]"
)
_PARAGRAPH_BOUNDARY_RE = re.compile(r"[①-⑳]")
_FORM_REFERENCE_RE = re.compile(
    r"((?:별지|별표)\s*제\s*\d+(?:[-의]\d+)?\s*호(?:의\s*\d+)?(?:\s*서식)?)"
)


@dataclass(frozen=True)
class _ExtractedDocument:
    name: str
    is_conditional: bool = False
    form_reference: str | None = None
    source_article: str | None = None
    source_law_name: str | None = None
    attachment_of: str | None = None
    item_type: str = "document"


@dataclass(frozen=True)
class _Extraction:
    documents: list[_ExtractedDocument]
    article: str | None
    status: str
    evidence_level: str = "NONE"


_GENERIC_PAYMENT_EVIDENCE_RE = re.compile(
    r"지급등의\s*사유와\s*금액을\s*입증하는\s*서류"
)


# 줄 맨 앞에 오면 새 문단·항목이 시작되는 표시(조문 제목, 항·호·목 번호, 개정 이력 등).
_BLOCK_START_RE = re.compile(
    r"^(?:제\d+(?:-\d+)*조|제\d+(?:장|절|관)|[①-⑳]|\d+(?:-\d+)*\s*[.)]|[가-하]\s*[.)]|부\s*칙|별표|[\[【※])"
)
_JOIN_WITHOUT_SPACE_RE = re.compile(r"[가-힣0-9]")


def _unwrap_lines(value: str) -> str:
    """PDF 원문의 줄바꿈을 이어 붙인다.

    국가법령정보센터 PDF는 ``입증하는 서`` / ``류(이하 …``처럼 단어 중간에서도 줄을 바꾼다.
    그대로 두면 서류 이름("…입증하는 서류")을 찾지 못하므로, 새 항목·조문으로 시작하지 않는
    줄은 앞 줄에 붙인다. 한글·숫자끼리는 붙여 쓰고(단어 중간일 수 있음) 나머지는 띄운다.
    """

    out: list[str] = []
    for line in value.split("\n"):
        line = line.strip()
        if out and out[-1] and line and not _BLOCK_START_RE.match(line):
            prev = out[-1]
            glue = "" if _JOIN_WITHOUT_SPACE_RE.match(prev[-1]) and _JOIN_WITHOUT_SPACE_RE.match(line[0]) else " "
            out[-1] = prev + glue + line
        else:
            out.append(line)
    return "\n".join(out)


def _normalize_text(value: str) -> str:
    value = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    value = re.sub(r"[ \t]+", " ", value).strip()
    return _unwrap_lines(value)


def _looks_like_party_submission(text: str) -> bool:
    """기관 자체 보고의무가 아니라 거래 당사자의 제출 문맥인지 판단한다.

    법령 문체가 다양하므로 거래 당사자 주어를 반드시 요구하지는 않는다. 대신
    강한 제출서류 표현이 있고 기관이 주어인 문장만 있는 경우를 제외한다.
    ``외국환은행의 장에게 제출``처럼 기관이 목적어인 정상 문장은 제외되지 않는다.
    """

    compact = re.sub(r"\s+", " ", text or "")
    if not _SUBMISSION_CUE_RE.search(compact):
        return False

    party = bool(_PARTY_ACTOR_RE.search(compact))
    institution = bool(_INSTITUTION_SUBJECT_RE.search(compact))
    if institution and not party:
        return False
    return True


def _actor_before(value: str, position: int) -> str:
    """의무표현 앞에서 가장 가까운 주어가 당사자인지 기관인지 구분한다."""

    prefix = value[:position]
    party_positions = [match.start() for match in _PARTY_ACTOR_RE.finditer(prefix)]
    institution_positions = [match.start() for match in _INSTITUTION_SUBJECT_RE.finditer(prefix)]
    party = party_positions[-1] if party_positions else -1
    institution = institution_positions[-1] if institution_positions else -1
    if party < 0 and institution < 0:
        return "implicit"
    return "party" if party > institution else "institution"


def _paragraph_scope(value: str, position: int) -> str:
    """anchor가 속한 항(①...)만 잘라 다음 기관 보고 항과 섞이지 않게 한다."""

    boundaries = [match.start() for match in _PARAGRAPH_BOUNDARY_RE.finditer(value)]
    start = max((item for item in boundaries if item <= position), default=0)
    end = min((item for item in boundaries if item > position), default=len(value))
    return value[start:end].strip()


def _find_party_submission_scope(text: str) -> tuple[str | None, bool]:
    """거래 당사자 제출 anchor가 있는 항을 반환한다.

    두 번째 반환값은 제출 단서는 있으나 기관 주어밖에 없어 모호/부적합한
    후보가 있었는지를 나타낸다.
    """

    compact = _normalize_text(text)
    ambiguous = False
    for match in _SUBMISSION_CUE_RE.finditer(compact):
        scope = _paragraph_scope(compact, match.start())
        local_position = max(0, match.start() - compact.find(scope))
        actor = _actor_before(scope, local_position)
        if actor == "institution":
            ambiguous = True
            continue
        return scope, ambiguous
    return None, ambiguous


def _clean_document_name(value: str) -> str | None:
    text = _normalize_text(value)
    text = re.sub(r"^\s*(?:\d+\s*[.)]|[가-하]\s*[.)]|[①-⑳])\s*", "", text)
    # API가 삭제된 빈 호를 ``...사업계획서2. 3. 4. 다음서류``처럼 붙여
    # 반환한 경우 앞 문서명 끝에 남을 수 있는 빈 번호표시를 제거한다.
    text = re.sub(r"(?:\s*\d{1,2}\.)+\s*$", "", text)
    # 개정 이력/고시 주석은 문서명이 아니므로 잘라낸다.
    text = text.split("<", 1)[0].strip(" ·,:;.-")
    text = re.sub(r"\s+", " ", text).strip()
    if not text or text in {"삭제", "<삭제>", "해당없음"}:
        return None
    # "... 입증하는 서류. 다만, ..."처럼 문서명 뒤에 예외 설명이 길게
    # 이어지는 항목은 예외 문장 앞까지만 체크리스트 이름으로 사용한다.
    text = re.split(r"\.\s*다만[,，]?", text, maxsplit=1)[0].strip()
    if len(text) > 320:
        return None
    has_document_cue = any(cue in text for cue in _DOCUMENT_NAME_CUES)
    parenthesized_form = bool(
        re.search(r"(?:신고|신청)[^\s,.;]{0,30}서(?:\([^)]*\))?$", text)
    )
    if not has_document_cue and not parenthesized_form:
        return None

    # 목록 항목 뒤에 독립적인 법적 의무 문장이 붙은 경우 문서명 부분만 남긴다.
    # 괄호 안 설명(예: 자금조달 및 운용계획 포함)은 보존한다.
    for marker in ("하여야 한다", "해야 한다", "제출하여야", "신고하여야"):
        pos = text.find(marker)
        if pos > 0:
            text = text[:pos].rstrip(" ,.;")
    # PDF 줄바꿈을 이어 붙이면서 띄어쓰기가 사라진 "…입증하는서류"를 "…입증하는 서류"로 되돌린다.
    text = re.sub(r"(?<=[는은한할을])서류(?=$|\s|\()", " 서류", text)
    return text or None


def _extract_named_forms(text: str) -> list[str]:
    """제출문장 안에 직접 명시된 신고서/신청서 명칭을 추출한다."""

    results: list[str] = []
    compact = re.sub(r"\s+", " ", text or "")

    # "별지 제9-1호 서식의 해외직접투자신고서(보고서)에 ..." 및
    # "별지 제9-12호 서식의 부동산취득신고(수리)서를 ..." 형태를 처리한다.
    # 괄호가 '신고'와 '서' 사이에 들어가는 법령 서식명도 보존한다.
    for match in re.finditer(
        r"서식의\s+([^,.;]{2,100}?서(?:\([^)]*\))?)(?=[에를은는이가\s])",
        compact,
    ):
        name = _clean_document_name(match.group(1))
        if name:
            results.append(name)

    # 별지 표현이 없는 일반 "OO신고서/OO신청서"도 보완한다. 기관 보고서가
    # 잘못 들어가지 않도록 보고서는 위의 '서식의' 패턴에서만 허용한다.
    for match in re.finditer(
        r"([가-힣A-Za-z0-9·ㆍ()\-]{2,60}(?:신고서|신청서))",
        compact,
    ):
        name = _clean_document_name(match.group(1))
        if name and not any(existing.startswith(name) for existing in results):
            results.append(name)
    return results


def _extract_descriptive_documents(text: str) -> list[str]:
    """번호 목록이 아니어도 법령이 직접 요구하는 입증·확인서류를 추출한다."""

    compact = re.sub(r"\s+", " ", text or "")
    patterns = (
        r"지급등의\s*사유와\s*금액을\s*입증하는\s*서류",
        r"해외체재\s*또는\s*해외유학을\s*입증할\s*수\s*있는\s*서류",
        r"재학증명서\s*등\s*재학사실을\s*입증할\s*수\s*있는\s*서류",
        r"[가-힣·ㆍ\s]{2,60}?(?:사실|사유|금액|필요성)을\s*입증하는\s*서류",
    )
    results: list[str] = []
    for pattern in patterns:
        for match in re.finditer(pattern, compact):
            value = _clean_document_name(match.group(0))
            if value and value not in results:
                results.append(value)
    return results


def _load_form_resolver() -> FormResolver:
    """Retriever가 색인 시 저장한 공식 서식을 UI 변경 없이 재사용한다."""

    settings = get_settings()
    path = Path(settings.chroma_persist_dir) / f"rag_forms_v7_{settings.rag_mode}.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = []
    return FormResolver(payload if isinstance(payload, list) else [])


def _form_reference_for_name(scope: str, name: str) -> str | None:
    position = scope.find(name)
    if position >= 0:
        # "별지 제7-2호 서식의 금전의 대차계약신고서[증권발행의 경우에는 별지 제7-5호 …]"처럼 이름 뒤에
        # 다른 서식이 이어질 수 있어, 이름 바로 앞의 서식 번호를 먼저 본다.
        before = list(_FORM_REFERENCE_RE.finditer(scope[max(0, position - 100) : position]))
        if before:
            return before[-1].group(1)
        vicinity = scope[position : position + len(name) + 30]
    else:
        vicinity = scope
    matches = list(_FORM_REFERENCE_RE.finditer(vicinity))
    return matches[-1].group(1) if matches else None


def _extract_numbered_document_items(
    text: str,
    *,
    include_report_lists: bool = True,
) -> list[str]:
    """'다음 각 호의 서류/보고서' 뒤 번호 목록에서 문서명만 추출한다."""

    compact = re.sub(r"[ \t]+", " ", text or "")
    anchor_pattern = (
        r"다음\s*각\s*호(?:의\s*1)?의\s*(?:보고서\s*또는\s*)?서류"
        if include_report_lists
        else r"다음\s*각\s*호의\s*서류"
    )
    anchor = re.search(anchor_pattern, compact)
    if not anchor:
        # 강한 anchor가 없으면 번호 목록 전체를 문서목록으로 오인하기 쉬우므로
        # 여기서는 추출하지 않고 신고서/신청서 직접 명칭만 사용한다.
        return []

    tail = compact[anchor.end() :]
    lines = [line.strip() for line in tail.splitlines() if line.strip()]
    raw_items: list[str] = []
    current: list[str] = []

    def flush() -> None:
        nonlocal current
        if current:
            raw_items.append(" ".join(current).strip())
            current = []

    for line in lines:
        match = _LIST_ITEM_RE.match(line)
        if match:
            flush()
            current = [match.group(1).strip()]
        elif current:
            # 다음 조문 헤더가 나오면 현재 목록이 끝난 것으로 본다.
            if re.match(r"^제\s*\d+(?:-\d+)?\s*조|^[①-⑳]", line):
                flush()
                break
            if _INSTITUTION_SUBJECT_RE.search(line) and not _PARTY_ACTOR_RE.search(line):
                flush()
                break
            current.append(line)
    flush()

    results: list[str] = []
    for item in raw_items:
        cleaned = _clean_document_name(item)
        if cleaned:
            results.append(cleaned)
    return results


def _is_conditional_document(name: str) -> bool:
    compact = re.sub(r"\s+", "", name)
    return bool(
        ("기타" in compact or "추가" in compact)
        and ("필요하다고" in compact or "요구" in compact or "인정하는서류" in compact)
    )


# "○○하고자 하는 경우에는 △△에게 신고(보고)하여야 한다" - 서식 이름 없이 신고 의무만 정한 문장.
_REPORT_DUTY_RE = re.compile(
    r"(?P<clause>[^.。]{2,220}?)(?:하고자\s*하는|하려는)\s*경우(?P<mid>[^.。]{0,140}?)에는\s*"
    r"(?P<to>[^.。]{2,60}?)에게\s*(?P<verb>신고|보고)\s*하\s*여\s*야\s*한\s*다"
)
_DUTY_CLAUSE_START_RE = re.compile(r"(?:[①-⑳]|다만\s*,?|제외하고|불구하고|\.)\s*")
_DUTY_ACTOR_RE = re.compile(r"^(?P<actor>[^\s]{1,30}?)(?:이|가)\s+(?P<action>.+)$")
_INSTITUTION_ACTOR_RE = re.compile(r"외국환은행|외국환업무취급기관|청산은행|위탁기관|수탁기관|한국은행|금융기관(?!이\s*아닌)")


def _extract_report_duties(text: str, max_items: int = 3) -> list[str]:
    """서식 이름 없이 신고·보고 의무만 정한 문장에서 "무엇을, 누구에게" 신고하는지 그대로 뽑는다.

    예: "비금융기관이 해외지사를 설치하고자 하는 경우에는 지정거래외국환은행의 장에게 신고하여야 한다"
        → "해외지사 설치 신고 (지정거래외국환은행의 장에게)"
    원문의 행위와 기관 이름만 쓰고 서식 이름을 지어내지 않는다. 은행·기관 자신의 의무는 뺀다.
    """

    flat = re.sub(r"\s+", " ", _normalize_text(text))
    duties: list[str] = []
    for match in _REPORT_DUTY_RE.finditer(flat):
        clause = match.group("clause")
        starts = list(_DUTY_CLAUSE_START_RE.finditer(clause))
        if starts:
            clause = clause[starts[-1].end():]
        clause = re.sub(r"\([^)]*\)", "", clause).strip(" ,")
        actor_match = _DUTY_ACTOR_RE.match(clause)
        if not actor_match:
            continue
        actor, action = actor_match.group("actor"), actor_match.group("action")
        if _INSTITUTION_ACTOR_RE.search(actor) and not actor.startswith("비금융기관"):
            continue
        action = re.sub(r"^.*?(?:규정|조)에\s*(?:의하여|따라)\s*", "", action)
        action = re.sub(r"(?<=[가-힣])[을를](?=\s|$)", "", action)
        action = re.sub(r"\s+", " ", action).strip(" ,")
        recipient = re.sub(r"\s+", " ", match.group("to")).strip(" ,")
        recipient = re.sub(r"^.*?(?:정한\s*바에|규정에)\s*(?:따라|의하여)\s*", "", recipient)
        recipient = re.sub(r"^제\d+항의\s*", "", recipient)
        if not action or len(action) > 40 or len(recipient) > 40:
            continue
        name = f"{action} {match.group('verb')} ({recipient}에게)"
        if name not in duties:
            duties.append(name)
        if len(duties) >= max_items:
            break
    return duties


def _generic_evidence_document(matches: list[RegulationMatch] | None) -> _ExtractedDocument | None:
    for match in matches or []:
        if match.source_role not in {"regulation_article", "sample"}:
            continue
        for name in _extract_descriptive_documents(_normalize_text(match.content)):
            if _GENERIC_PAYMENT_EVIDENCE_RE.fullmatch(name):
                return _ExtractedDocument(name=name, source_article=match.article, source_law_name=match.law_name)
    return None


def _reason_text(reason_code: ReasonCode | None) -> str:
    if reason_code is None:
        return ""
    return _compact(
        " ".join(
            [
                reason_code.name,
                reason_code.category,
                reason_code.description,
                *(reason_code.keywords or []),
            ]
        )
    )


def _filter_inapplicable_form_alternatives(
    scope: str, reason_code: ReasonCode | None
) -> str:
    """대괄호 안의 조건부 대체서식이 현재 거래와 다르면 제거한다.

    예: ``금전의 대차계약신고서[증권발행의 경우에는 증권발행신고서]``에서
    일반 차입·대여 사유에는 앞 서식만 남기고, 실제 증권발행 사유에만 대괄호
    안 서식을 남긴다.
    """

    query = _reason_text(reason_code)
    if not query:
        return scope

    def replace(match: re.Match[str]) -> str:
        value = match.group(1)
        if not _FORM_REFERENCE_RE.search(value) or "경우" not in value:
            return match.group(0)
        condition = re.search(r"([가-힣A-Za-z0-9ㆍ·\s]{2,40}?)의\s*경우", value)
        if condition is None:
            return match.group(0)
        condition_text = _compact(condition.group(1))
        return match.group(0) if condition_text and condition_text in query else ""

    return re.sub(r"\[([^\]]{1,240})\]", replace, scope)


def _specific_scope_applies(
    scope: str, reason_code: ReasonCode | None
) -> bool:
    """한 조문 안의 특정 대상자용 제출문단이 현재 사유에도 적용되는지 본다."""

    if reason_code is None:
        return True
    compact_scope = _compact(scope)
    query = _reason_text(reason_code)
    # 제4-5조제2항은 일반 여행자 전체가 아니라 해외체재자·유학생에게만
    # 서류 제출을 요구한다. 일반 여행·카드·치료비 사유에 유학서류를 섞지 않는다.
    if "해외체재자및해외유학생" in compact_scope:
        target_cues = ("유학", "학생", "연수", "체재", "인턴십")
        if not any(cue in query for cue in target_cues):
            return False
    # 부동산 취득신고 목록은 같은 부동산 영역이라도 임대보증금·리모델링비·
    # 중개수수료에는 직접 적용되지 않는다. 취득 단계가 명시된 경우만 허용한다.
    if "부동산취득신고" in compact_scope and not any(
        cue in query for cue in ("취득", "구매", "매입", "계약금")
    ):
        return False
    # 해외지사의 일상 운영자금 지급을 지사 신규 설치 신고로 오인하지 않는다.
    if (
        any(
            cue in compact_scope
            for cue in (
                "해외지사설치", "해외지사를설치",
                "해외지점설치", "해외지점을설치",
                "사무소설치", "사무소를설치",
            )
        )
        and any(cue in query for cue in ("해외지사", "해외지점", "해외사무소"))
        and not any(cue in query for cue in ("지사설치", "지점설치", "사무소설치", "설치비", "신설", "개설"))
    ):
        return False
    post_cues = ("사후관리", "청산", "회수", "매각", "매도", "상환")
    if any(cue in query for cue in post_cues) and not any(
        cue in compact_scope for cue in post_cues
    ):
        return False
    return True


def _form_attachment_applies(name: str, reason_code: ReasonCode | None) -> bool:
    """공식 서식의 조건부 첨부서류가 현재 거래유형에 해당하는지 확인한다."""

    if reason_code is None:
        return True
    document = _compact(name)
    query = _reason_text(reason_code)
    if "합작인경우" in document and not any(cue in query for cue in ("합작", "JV")):
        return False
    if any(cue in document for cue in ("금전의대여", "금전대차계약서")) and not any(
        cue in query for cue in ("금전대여", "대여금", "대출", "차입")
    ):
        return False
    return True


def _filter_multistage_numbered_documents(
    documents: list[str],
    scope: str,
    reason_code: ReasonCode | None,
) -> list[str]:
    """한 조문에 여러 거래 단계의 보고서가 섞여 있으면 현재 단계만 남긴다.

    예를 들어 제9-9조에는 투자 직후 보고, 연간 보고, 청산 보고가 한 목록에
    같이 있다. 청산대금 회수 질문에 이 전부를 필요서류라고 표시하면 과잉
    추출이므로, 사유코드의 행위·법적 절차와 일치하는 보고서만 선택한다.
    특정 단계가 없는 단순 '사후관리비용'은 이 목록의 어느 보고서에도 직접
    대응하지 않으므로 빈 목록으로 돌려 공통 지급증빙으로 폴백한다.
    """

    if not documents or reason_code is None:
        return documents
    compact_scope = _compact(scope)
    multistage_markers = ("취득보고서", "송금(투자)보고서", "연간사업실적보고서", "청산보고서")
    if sum(marker in compact_scope for marker in multistage_markers) < 3:
        return documents

    query = _reason_text(reason_code)
    stages: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
        (("청산", "청산대금"), ("청산",)),
        (("원리금회수", "회수"), ("회수", "원리금", "청산")),
        (("상환",), ("상환", "원리금", "회수")),
        (("송금보고", "투자금송금", "송금"), ("송금(투자)보고서",)),
        (("연간사업실적", "사업실적", "연간보고"), ("연간사업실적보고서",)),
        (("법인설립", "개인기업설립", "투자금납입"), ("취득보고서", "설립보고서")),
    ]
    for query_cues, document_cues in stages:
        if any(cue in query for cue in query_cues):
            matched = [
                item
                for item in documents
                if any(cue in _compact(item) for cue in document_cues)
            ]
            return matched

    if "사후관리" in query:
        return []
    return documents


def _mapped_form_score(label: str, reason_code: ReasonCode | None) -> int:
    """자본거래 공통 신고서 매핑 목록에서 현재 거래에 해당하는 행을 찾는다."""

    query = _reason_text(reason_code)
    compact_label = _compact(label)
    if not query:
        return 0

    closing = any(cue in query for cue in ("상환", "회수", "매각", "매도", "처분", "청산", "이행"))
    if "증권취득" in compact_label and any(
        cue in query for cue in ("파생상품", "선물", "옵션", "스왑", "증거금")
    ):
        return 0
    rules: tuple[tuple[tuple[str, ...], tuple[str, ...], bool], ...] = (
        (("파생상품",), ("파생상품", "선물", "옵션", "스왑", "증거금"), False),
        (("증권취득",), ("증권", "주식", "채권", "펀드", "ETF", "공모주", "청약"), True),
        (("증권의발행", "증권발행"), ("증권발행", "채권발행", "주식발행"), False),
        (("금전의대차", "금전대차"), ("금전대차", "차입", "대여", "대출", "신디케이트론"), True),
        (("채무의보증", "보증계약"), ("채무보증", "보증계약", "보증"), True),
        (("담보계약",), ("담보제공", "담보계약", "담보"), True),
        (("임대차계약",), ("임대차", "임차", "임대"), False),
        (("증권대차",), ("증권대차",), False),
        (("예금", "신탁계약"), ("해외예금", "예금", "신탁"), False),
    )
    for label_cues, query_cues, reject_closing in rules:
        if any(cue in compact_label for cue in label_cues) and any(
            cue in query for cue in query_cues
        ):
            if reject_closing and closing:
                return 0
            direct = sum(1 for cue in query_cues if cue in compact_label and cue in query)
            return 10 + direct
    return 0


def _mapped_form_extraction(
    match: RegulationMatch,
    text: str,
    reason_code: ReasonCode | None,
    form_resolver: FormResolver,
    max_documents: int,
) -> _Extraction | None:
    """제7-4조처럼 거래유형별 별지서식을 매핑한 목록에서 해당 서류를 찾는다."""

    choices: list[tuple[int, str, str]] = []
    for line in text.splitlines():
        item = _LIST_ITEM_RE.match(line)
        reference = _FORM_REFERENCE_RE.search(line)
        if item is None or reference is None:
            continue
        label = item.group(1)[: reference.start()].strip(" ：:·")
        score = _mapped_form_score(label, reason_code)
        if score:
            choices.append((score, label, reference.group(1)))
    if not choices:
        return None

    _, label, reference = max(choices, key=lambda value: value[0])
    resolved = form_resolver.resolve(reference, law_name=match.law_name)
    if not resolved:
        return None

    form = resolved[0]
    title = form.title.strip() or f"{label} 신고서"
    documents = [
        _ExtractedDocument(
            name=title,
            form_reference=reference,
            source_article=match.article,
            source_law_name=match.law_name,
        )
    ]
    for name in form.attachment_documents:
        if len(documents) >= max_documents:
            break
        documents.append(
            _ExtractedDocument(
                name=name,
                is_conditional=_is_conditional_document(name),
                form_reference=reference,
                source_article=match.article,
                source_law_name=match.law_name,
                attachment_of=title,
            )
        )
    return _Extraction(
        documents=documents,
        article=match.article,
        status="COMPLETE" if form.attachment_documents else "PARTIAL",
        evidence_level="SPECIFIC_LIST" if form.attachment_documents else "SPECIFIC_DESCRIPTION",
    )


def _report_duty_extraction(
    match: RegulationMatch,
    text: str,
    reason_code: ReasonCode | None,
    *,
    strict_transaction_scope: bool = True,
) -> _Extraction | None:
    duties = _extract_report_duties(text)
    if not duties:
        return None
    if strict_transaction_scope and not _specific_scope_applies(text, reason_code):
        return None
    if reason_code is not None:
        query_scope = infer_query_scope(
            regulation_tags=reason_code.regulation_tags,
            query_text=" ".join([reason_code.name, reason_code.description, *(reason_code.keywords or [])]),
            focus_terms=[reason_code.name, *(reason_code.keywords or [])],
        )
        if not assess_scope(query_scope, classify_article_scope(text=text)).accepted:
            return None
    return _Extraction(
        documents=[
            _ExtractedDocument(
                name=name, source_article=match.article, source_law_name=match.law_name, item_type="report_duty"
            )
            for name in duties
        ],
        article=match.article,
        status="PARTIAL",
        evidence_level="REPORT_DUTY",
    )


def _link_form_attachments(
    documents: list[_ExtractedDocument], attachment_reference: dict[str, str]
) -> list[_ExtractedDocument]:
    """서식 첨부서류에 그 서식으로 내는 신고서 이름을 적어 둔다(첨부서류는 신고서를 따른다)."""

    attachments = set(attachment_reference)
    linked: list[_ExtractedDocument] = []
    for document in documents:
        reference = attachment_reference.get(document.name)
        if reference is None:
            linked.append(document)
            continue
        parent = next(
            (
                other.name for other in documents
                if other.name not in attachments and other.form_reference == reference
            ),
            reference,
        )
        linked.append(replace(document, attachment_of=parent, form_reference=reference))
    return linked


def _dedupe_extracted(
    names: list[str], scope: str, max_documents: int,
    source_article: str | None = None, source_law_name: str | None = None,
) -> list[_ExtractedDocument]:
    documents: list[_ExtractedDocument] = []
    seen: set[str] = set()
    for name in names:
        conditional = _is_conditional_document(name)
        label = f"{name} (요구 시)" if conditional and "요구 시" not in name else name
        key = re.sub(r"\s+", "", label).replace("운영계획", "운용계획")
        if not key or key in seen:
            continue
        # 괄호가 붙은 정식 서식명이 이미 있으면 그 부분명칭은 중복 추가하지 않는다.
        if any(
            existing.name.startswith(name)
            or re.sub(r"\s+", "", existing.name).replace("운영계획", "운용계획") in key
            or key in re.sub(r"\s+", "", existing.name).replace("운영계획", "운용계획")
            for existing in documents
        ):
            continue
        seen.add(key)
        documents.append(
            _ExtractedDocument(
                name=label,
                is_conditional=conditional,
                form_reference=_form_reference_for_name(scope, name),
                source_article=source_article,
                source_law_name=source_law_name,
            )
        )
        if len(documents) >= max_documents:
            break
    return documents


def _extract_from_matches(
    regulation_matches: list[RegulationMatch] | None,
    *,
    max_documents: int = 15,
    reason_code: ReasonCode | None = None,
    strict_transaction_scope: bool = True,
    include_report_lists: bool = True,
) -> _Extraction:
    saw_ambiguous = False
    form_resolver = _load_form_resolver()
    candidates: list[tuple[int, int, _Extraction]] = []
    for rank, match in enumerate(regulation_matches or []):
        if match.source_role not in {"regulation_article", "sample"}:
            continue
        text = _normalize_text(match.content)
        if not text:
            continue
        scope, ambiguous = _find_party_submission_scope(text)
        saw_ambiguous = saw_ambiguous or ambiguous
        if not scope:
            if strict_transaction_scope:
                mapped_form = _mapped_form_extraction(
                    match,
                    text,
                    reason_code,
                    form_resolver,
                    max_documents,
                )
                if mapped_form is not None:
                    candidates.append((3, -rank, mapped_form))
                    continue
            # 제출서류 문장은 없지만 "…에게 신고하여야 한다"만 정한 조문은 신고 의무를 항목으로 남긴다.
            duty = _report_duty_extraction(
                match,
                text,
                reason_code,
                strict_transaction_scope=strict_transaction_scope,
            )
            if duty is not None:
                candidates.append((2, -rank, duty))
            continue

        if strict_transaction_scope:
            scope = _filter_inapplicable_form_alternatives(scope, reason_code)
            if not _specific_scope_applies(scope, reason_code):
                continue

        if reason_code is not None:
            query_scope = infer_query_scope(
                regulation_tags=reason_code.regulation_tags,
                query_text=" ".join(
                    [reason_code.name, reason_code.description, *(reason_code.keywords or [])]
                ),
                focus_terms=[reason_code.name, *(reason_code.keywords or [])],
            )
            scope_decision = assess_scope(
                query_scope,
                classify_article_scope(text=scope),
            )
            if not scope_decision.accepted:
                continue

        named = _extract_named_forms(scope)
        numbered = _extract_numbered_document_items(
            scope,
            include_report_lists=include_report_lists,
        )
        if strict_transaction_scope:
            numbered = _filter_multistage_numbered_documents(
                numbered,
                scope,
                reason_code,
            )
        descriptive = _extract_descriptive_documents(scope)
        documents = _dedupe_extracted(
            named + numbered + descriptive, scope, max_documents, match.article, match.law_name
        )

        form_documents: list[str] = []
        attachment_reference: dict[str, str] = {}
        has_anchor = bool(numbered)
        # 조문 자체에 완전한 번호 목록이 있으면 그 목록이 우선이다. 신고서의
        # 뒷부분까지 다시 읽어 사후보고 서식을 초기 신고서류로 섞지 않는다.
        # 다만 현재 제출문장에 직접 연결된 신고서의 공식 첨부목록은 함께 본다.
        if has_anchor and numbered:
            references = {
                reference
                for name in named
                if (reference := _form_reference_for_name(scope, name))
            }
        else:
            references = {
                reference_match.group(1)
                for reference_match in _FORM_REFERENCE_RE.finditer(scope)
            }
        for reference in references:
            for form in form_resolver.resolve(reference, law_name=match.law_name):
                applicable_attachments = [
                    attachment
                    for attachment in form.attachment_documents
                    if _form_attachment_applies(attachment, reason_code)
                ]
                form_documents.extend(applicable_attachments)
                for attachment in applicable_attachments:
                    attachment_reference.setdefault(attachment, reference)
        if form_documents:
            documents = _dedupe_extracted(
                [item.name for item in documents] + form_documents,
                scope,
                max_documents,
                match.article,
                match.law_name,
            )
            documents = _link_form_attachments(documents, attachment_reference)
        if not documents:
            continue

        # 목록 anchor와 적어도 한 개의 번호 항목이 함께 있어야 완전 추출로 본다.
        # 신고서만 찾고 첨부목록이 잘린 결과는 PARTIAL로 숨기지 않는다.
        is_generic_only = all(
            _GENERIC_PAYMENT_EVIDENCE_RE.fullmatch(
                re.sub(r"\s+", " ", item.name).strip()
            )
            for item in documents
        )
        if (has_anchor and numbered) or form_documents:
            priority, status, evidence_level = 3, "COMPLETE", "SPECIFIC_LIST"
        elif not is_generic_only:
            priority, status, evidence_level = 2, "COMPLETE", "SPECIFIC_DESCRIPTION"
        else:
            # 제4-2조의 공통 증빙문구는 유효한 법적 근거지만 거래별 필요서류의
            # 구체 명칭은 아니다. 모든 검색 후보를 본 뒤 구체 근거가 없을 때만 쓴다.
            priority, status, evidence_level = 1, "PARTIAL", "GENERIC"
        candidates.append(
            (
                priority,
                -rank,
                _Extraction(
                    documents=documents,
                    article=match.article,
                    status=status,
                    evidence_level=evidence_level,
                ),
            )
        )

    if candidates:
        return max(candidates, key=lambda candidate: (candidate[0], candidate[1]))[2]

    return _Extraction(
        documents=[],
        article=None,
        status="AMBIGUOUS" if saw_ambiguous else "FAILED",
        evidence_level="NONE",
    )


def extract_required_documents_from_regulations(
    regulation_matches: list[RegulationMatch] | None,
    *,
    max_documents: int = 15,
) -> tuple[list[str], list[str]]:
    """RAG가 고른 핵심 법령 원문에서 거래 당사자 제출서류 후보를 추출한다.

    특정 사유코드/조문 번호를 하드코딩하지 않는다. Retriever가 사유코드별로
    관련 조문을 고르고 같은 Parent의 인접 Child를 확장한 뒤, 여기서는 법령의
    제출 문장과 번호 목록을 체크리스트용 이름으로 변환한다.

    서로 다른 조문의 서류를 합치면 초기 신고서와 사후관리 보고서가 한 체크리스트에
    섞일 수 있으므로, RAG 순위상 가장 먼저 발견되는 '거래 당사자 제출' 핵심 조문
    하나에서만 목록을 만든다. 결과는 외국환거래규정 원문에서 확인된 항목으로만
    구성하며 사유코드의 예시 필요서류는 사용하지 않는다.
    """

    extraction = _extract_from_matches(regulation_matches, max_documents=max_documents)
    articles = [extraction.article] if extraction.article else []
    return [item.name for item in extraction.documents], articles


def build_required_documents_result(
    reason_code: ReasonCode,
    regulation_matches: list[RegulationMatch] | None = None,
    *,
    strict_transaction_scope: bool = True,
    include_report_lists: bool = True,
) -> RequiredDocumentsResult:
    """필요서류 체크리스트를 만든다.

    1) 관련 법령 RAG 원문에서 거래 당사자가 제출해야 하는 서류를 추출한다.
    2) ``reason_codes.csv``의 테스트용 목록은 최종 결과에 사용하지 않는다.

    함수 시그니처는 기존 호출과 호환되도록 ``regulation_matches``를 선택 인자로
    두었다. UI 구성/체크박스 동작은 변경하지 않는다.
    """

    extraction = _extract_from_matches(
        regulation_matches,
        reason_code=reason_code,
        strict_transaction_scope=strict_transaction_scope,
        include_report_lists=include_report_lists,
    )
    if extraction.evidence_level == "REPORT_DUTY":
        # 신고 의무와 함께 지급 자체의 증빙(제4-2조제1항)도 필요하다. 검색된 제4-2조 원문에 있을 때만 붙인다.
        generic = _generic_evidence_document(regulation_matches)
        if generic is not None:
            extraction = replace(extraction, documents=[*extraction.documents, generic])
    elif not extraction.documents:
        # 거래별 근거를 찾지 못했더라도 제4-2조와 같은 공통 지급증빙이 실제
        # 후보에 포함되어 있으면 빈 결과 대신 포괄 근거를 반환한다.
        generic = _generic_evidence_document(regulation_matches)
        if generic is not None:
            extraction = _Extraction(
                documents=[generic],
                article=generic.source_article,
                status="PARTIAL",
                evidence_level="GENERIC",
            )
    if extraction.documents:
        article_note = f" ({extraction.article})" if extraction.article else ""
        status_note = (
            "목록 anchor와 번호 항목 또는 공식 서식의 첨부목록을 함께 확인했습니다."
            if extraction.evidence_level == "SPECIFIC_LIST"
            else (
                "법령에서 해당 거래에 특화된 서류 설명을 확인했습니다."
                if extraction.evidence_level == "SPECIFIC_DESCRIPTION"
                else (
                "법령이 서식 이름 없이 신고·보고 의무만 정하고 있어, 무엇을 누구에게 신고하는지를 원문대로 표시했습니다. "
                "신고 방법과 신고서 양식은 지정거래외국환은행에 확인하세요."
                if extraction.evidence_level == "REPORT_DUTY"
                else
                "법령에는 거래별 서류명이 아닌 공통 증빙 범위만 명시되어 있습니다. "
                "구체 서류명을 임의 생성하지 않았으므로 거래 증빙의 종류를 원문과 함께 확인해야 합니다."
                if extraction.evidence_level == "GENERIC"
                else "서식명은 확인했지만 첨부목록이 완전히 이어졌는지는 추가 확인이 필요합니다."
                )
            )
        )
        return RequiredDocumentsResult(
            items=[
                RequiredDocumentItem(
                    name=item.name,
                    checked=False,
                    is_conditional=item.is_conditional,
                    source_article=item.source_article or extraction.article,
                    source_law_name=item.source_law_name,
                    form_reference=item.form_reference,
                    attachment_of=item.attachment_of,
                    item_type=item.item_type,
                )
                # '(요구 시)' 조건부 서류는 선택 사항이라 필수 서류 뒤로 보낸다(sorted는 안정 정렬).
                for item in sorted(extraction.documents, key=lambda doc: doc.is_conditional)
            ],
            is_sample=bool(regulation_matches) and all(m.is_sample for m in regulation_matches or []),
            extraction_status=extraction.status,
            source_note=(
                f"RAG 법령 원문에서 추출한 거래 당사자 제출서류 후보{article_note}. "
                f"{status_note} 실제 제출 필요 여부는 은행원이 원문과 함께 재확인하세요."
            ),
        )

    return RequiredDocumentsResult(
        items=[],
        is_sample=False,
        extraction_status=extraction.status,
        source_note=(
            f"외국환거래규정 검색 결과에서 {reason_code.code} ({reason_code.name})의 "
            "필요서류 근거를 추출하지 못했습니다. 예시 데이터는 반환하지 않습니다."
        ),
    )


def merge_required_documents_results(
    specific: RequiredDocumentsResult,
    general: RequiredDocumentsResult,
) -> RequiredDocumentsResult:
    """거래별 서류와 공통 지급증빙을 우선순위를 보존해 합친다.

    ``specific``은 해당 거래를 직접 규율하는 조문에서 추출한 결과이고,
    ``general``은 지급등의 절차처럼 여러 거래에 공통으로 적용되는 조문에서
    추출한 결과다. 거래별 서류가 있으면 먼저 표시하고 공통 증빙을 보충하며,
    거래별 서류가 없을 때에는 공통 증빙만 반환한다.

    공통 조문만으로는 거래별 체크리스트가 완성됐다고 볼 수 없으므로 상태는
    ``PARTIAL``로 유지한다. 같은 이름의 서류는 거래별 근거를 우선해 한 번만
    표시한다.
    """

    items: list[RequiredDocumentItem] = []
    seen: set[str] = set()
    for item in [*specific.items, *general.items]:
        key = re.sub(r"\s+", "", item.name)
        if not key or key in seen:
            continue
        seen.add(key)
        items.append(item)

    if specific.items:
        status = specific.extraction_status
        source_note = specific.source_note or ""
        if general.items:
            source_note = (
                f"{source_note} 공통 지급·수령 절차에서 요구하는 증빙도 "
                "별도 보충 항목으로 함께 표시했습니다."
            ).strip()
    elif general.items:
        status = "PARTIAL"
        source_note = (
            "거래별로 명시된 구체 서류는 확인되지 않아 공통 지급·수령 절차의 "
            "증빙 근거를 표시했습니다. 실제 서류명은 거래은행 지침과 원문을 "
            "함께 확인하세요."
        )
    else:
        status = (
            specific.extraction_status
            if specific.extraction_status != "FAILED"
            else general.extraction_status
        )
        source_note = specific.source_note or general.source_note

    excluded: list[RequiredDocumentItem] = []
    excluded_seen: set[str] = set()
    for item in [*specific.excluded_items, *general.excluded_items]:
        key = re.sub(r"\s+", "", item.name)
        if not key or key in excluded_seen:
            continue
        excluded_seen.add(key)
        excluded.append(item)

    return RequiredDocumentsResult(
        items=items,
        is_sample=specific.is_sample and general.is_sample,
        extraction_status=status,
        source_note=source_note,
        excluded_items=excluded,
        judged_by=specific.judged_by or general.judged_by,
        judge_notice=specific.judge_notice or general.judge_notice,
    )
